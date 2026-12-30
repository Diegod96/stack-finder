// Decides which calls may go on. Everything here happens before a container can wake.

const AUDIENCE = "stack-finder";
const SESSION = "cl_B7d4PD111AAA"; // Clerk puts this category in the header of session tokens only
const MOST_QUERY = 8192; // bytes, without the "?"
const MOST_BODY = 131_072; // bytes
const MOST_TOKEN = 4096;

// The whole list. /api/health, /api/unfinished-runs and /api/run-preflight are only for this Worker's
// own calls.
const ROUTES = {
  __proto__: null,
  GET: /^\/api\/(session|sizes|categories|products|(runs|reports)\/[A-Za-z0-9_-]{1,128})$/,
  POST: /^\/api\/(projects|runs|decide)$/,
};

// What the page makes with crypto.randomUUID(), once for each start that a person means. Two that came
// together arrive as one text with a comma, which this refuses too.
const START_KEY = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

export class Refusal extends Error {
  constructor(status, detail, headers) {
    super(detail);
    this.status = status;
    this.headers = headers;
  }
}

/** Nothing runs that could answer. Only this tells the page to stop asking: the API's own 503, and one
 *  for a call that broke, can pass. With `retry-after`, and only then, a start is under way for them. */
export const noCapacity = (detail, headers) => new Refusal(503, detail, { "x-no-capacity": "1", ...headers });

// Turns whatever goes wrong into JSON that says nothing private. The log gets no error text,
// because one can hold an address or a secret.
export async function answer(work) {
  try {
    return await work();
  } catch (error) {
    if (!(error instanceof Refusal)) console.error("a call failed before the API answered");
    const { status, message, headers } =
      error instanceof Refusal
        ? error
        : { status: 503, message: "The service could not start. Try again." };
    return Response.json(
      { detail: message },
      { status, headers: { ...headers, "cache-control": "no-store" } },
    );
  }
}

// Without all of these nothing opens: no call, alarm, job or start.
export function configured(env) {
  const tokens = [env.API_TOKEN, env.API_INTERNAL_TOKEN, env.READER_TOKEN];
  return (
    tokens.every((token) => /^\S+$/.test(token ?? "")) &&
    new Set(tokens).size === tokens.length &&
    env.CLERK_AUDIENCE === AUDIENCE &&
    URL.canParse(env.APP_ORIGIN) &&
    new URL(env.APP_ORIGIN).origin === env.APP_ORIGIN &&
    isJsonObject(env.DELETION_LEDGER_JSON) && // the API reads what is in it (suppression.py)
    [
      env.DATABASE_URL,
      env.CLERK_ISSUER,
      env.CLERK_JWT_KEY,
      env.CLERK_SECRET_KEY,
      env.STACK_FINDER_BUILD_ID,
    ].every(Boolean)
  );
}

function isJsonObject(text) {
  try {
    const value = JSON.parse(text);
    return typeof value === "object" && value !== null && !Array.isArray(value);
  } catch {
    return false;
  }
}

// Checks one call and gives back only what the next hop may see. `token` is what this hop asks for.
export async function admit(request, env, token) {
  if (!same(request, token)) throw new Refusal(401, "Not allowed");
  const { pathname, search } = new URL(request.url);
  if (!ROUTES[request.method]?.test(pathname)) throw new Refusal(404, "No such address");
  if (search.length > MOST_QUERY + 1) throw new Refusal(413, "The address is too long");
  try {
    decodeURIComponent(search);
  } catch {
    throw new Refusal(400, "The address is not valid");
  }
  const person = request.headers.get("x-stack-user-token") ?? "";
  const subject = await subjectOf(person, env);
  if (!subject) throw new Refusal(401, "Sign in first");
  if (request.headers.has("content-encoding")) throw new Refusal(415, "Send plain JSON");

  const headers = { "x-stack-user-token": person };
  let body;
  if (request.method === "POST") {
    if (request.headers.get("origin") !== env.APP_ORIGIN) throw new Refusal(403, "Not allowed from here");
    const type = request.headers.get("content-type") ?? "";
    if (!/^application\/json(;\s*charset=utf-8)?$/i.test(type)) throw new Refusal(415, "Send plain JSON");
    if (pathname === "/api/runs") {
      const key = request.headers.get("idempotency-key") ?? "";
      if (!START_KEY.test(key)) throw new Refusal(400, "This start has no valid key");
      headers["idempotency-key"] = key;
    }
    body = await readJson(request);
    headers.origin = env.APP_ORIGIN;
    headers["content-type"] = "application/json";
  }
  return { path: pathname + search, method: request.method, headers, body, subject };
}

// The bytes as they came. Counted while they arrive, because a length can be missing or wrong.
async function readJson(request) {
  const tooLong = new Refusal(413, "That is too much to send at once");
  if (Number(request.headers.get("content-length")) > MOST_BODY) throw tooLong;
  try {
    const parts = [];
    let size = 0;
    for await (const part of request.body) {
      size += part.byteLength;
      if (size > MOST_BODY) throw tooLong;
      parts.push(part);
    }
    const bytes = await new Blob(parts).arrayBuffer();
    parse(bytes);
    return bytes;
  } catch (error) {
    throw error === tooLong ? error : new Refusal(422, "That is not valid JSON");
  }
}

// Whose Clerk session token this is, signed with the one key we know, or false. Whether the session
// is still active and the person is a member is for the API to say.
async function subjectOf(token, env) {
  const key = await crypto.subtle.importKey(
    "spki",
    bytesOf(env.CLERK_JWT_KEY.replace(/-----(BEGIN|END) PUBLIC KEY-----|\s/g, "")),
    { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" },
    false,
    ["verify"],
  );
  if (token.length > MOST_TOKEN || !/^[\w-]+\.[\w-]+\.[\w-]+$/.test(token)) return false;
  try {
    const [head, body, signature] = token.split(".");
    const header = parse(bytesOf(head));
    if (header.alg !== "RS256" || header.typ !== "JWT" || header.cat !== SESSION) return false;
    if ("crit" in header) return false;
    const signed = new TextEncoder().encode(`${head}.${body}`);
    if (!(await crypto.subtle.verify(key.algorithm.name, key, bytesOf(signature), signed))) return false;

    const claims = parse(bytesOf(body));
    const now = Date.now() / 1000;
    const isGood =
      claims.v === 2 &&
      !("act" in claims) && // someone else signed in as them
      claims.iss === env.CLERK_ISSUER &&
      claims.aud === AUDIENCE &&
      claims.azp === env.APP_ORIGIN &&
      isId(claims.sub, "user_") &&
      isId(claims.sid, "sess_") &&
      [claims.iat, claims.nbf, claims.exp].every(Number.isFinite) &&
      claims.iat <= now &&
      claims.nbf <= now &&
      claims.exp > now &&
      // Clerk signs other kinds of token with the same key. These say so.
      ["typ", "type", "token_type", "token_use"].every((name) =>
        [undefined, "session", "session_token"].includes(claims[name]),
      ) &&
      [undefined, "active"].includes(claims.sts);
    return isGood && claims.sub;
  } catch {
    return false;
  }
}

function isId(value, prefix) {
  return typeof value === "string" && value.startsWith(prefix) && /^\w+$/.test(value.slice(prefix.length));
}

function parse(bytes) {
  return JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(bytes));
}

function bytesOf(base64) {
  const text = atob(base64.replaceAll("-", "+").replaceAll("_", "/"));
  return Uint8Array.from(text, (letter) => letter.charCodeAt(0));
}

export function same(request, token) {
  const encoder = new TextEncoder();
  const given = encoder.encode(request.headers.get("authorization") ?? "");
  const wanted = encoder.encode(`Bearer ${token}`);
  if (!token || given.byteLength !== wanted.byteLength) return false;
  return crypto.subtle.timingSafeEqual(given, wanted);
}
