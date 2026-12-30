// Who may pass. proxy.ts asks before anything is served, and the API route asks again by itself.
import { createHmac, createPublicKey, verify, type KeyObject } from "node:crypto";
import { kept } from "./signin.ts";

const MOST_QUERY = 8192;
export const MOST_BODY = 131_072;
const MOST_TOKEN = 4096;
export const MARK = "x-session-mark";
export const OVER = "x-session-over";

// The only calls that exist for a browser, spelled exactly like this.
const ROUTES: Record<string, RegExp> = {
  GET: /^\/api\/(categories|products|sizes|session|(runs|reports)\/[A-Za-z0-9_-]{1,128})$/,
  POST: /^\/api\/(projects|runs|decide)$/,
};

// Which start it is. The page makes one with crypto.randomUUID() for each that the person asks for.
const START_KEY = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

type Settings = {
  api: string;
  apiToken: string;
  origin: string;
  issuer: string;
  audience: string;
  key: KeyObject;
};

export class Refused extends Error {
  status: number;
  /** Whose token it was, when only its time is over. The browser may just not have the next one yet. */
  over?: string;
  /** Another site's page called us by itself, so it may not empty this browser's storage. */
  elsewhere?: boolean;
  constructor(status: number, detail: string, over?: string, elsewhere?: boolean) {
    super(detail);
    this.status = status;
    this.over = over;
    this.elsewhere = elsewhere;
  }
}

type Admitted = { token: string; settings: Settings; path: string; mark: string; startKey?: string };

/** Refuses an API call, or gives what is needed to pass it on. The body is not read here. */
export function admitCall(request: Request): Admitted {
  // Next has already worked out any "..", and sent any "//" back as a redirect, before we are asked.
  // So this is the address that is passed on, whatever was typed.
  const { pathname, search } = new URL(request.url);
  if (!ROUTES[request.method]?.test(pathname)) throw new Refused(404, "Not found");
  if (search.length - 1 > MOST_QUERY) throw new Refused(413, "The address is too long");
  try {
    if (request.url.includes("#")) throw new Error(); // no browser sends one, not even an empty one
    decodeURIComponent(search);
  } catch {
    throw new Refused(400, "The address is not valid");
  }
  const { token, settings } = admit(request);
  const mark = markOf(token, settings);
  // The page says which sign-in it was opened with. That can only refuse a call, never allow one.
  if ((request.headers.get(MARK) ?? mark) !== mark) throw new Refused(412, "Your sign-in changed");
  let startKey: string | undefined;
  if (request.method === "POST") {
    if (request.headers.get("origin") !== settings.origin) throw new Refused(403, "Not allowed from here");
    if ((request.headers.get("content-encoding") ?? "identity") !== "identity")
      throw new Refused(415, "Send it uncompressed");
    if (!/^application\/json(; ?charset=utf-8)?$/i.test(request.headers.get("content-type") ?? ""))
      throw new Refused(415, "Send JSON");
    if (Number(request.headers.get("content-length")) > MOST_BODY) throw new Refused(413, "That is too much text");
    if (pathname === "/api/runs") {
      startKey = request.headers.get("idempotency-key") ?? ""; // one that was sent twice has a comma
      if (!START_KEY.test(startKey)) throw new Refused(400, "This start has no valid key");
    }
  }
  return { token, settings, path: pathname + search, mark, startKey };
}

/** The same for each token of one sign-in, and another for any other, also of the same person. It is
 *  how the page notices a change. Nobody can work out from it who they are, or make one up. */
function markOf(token: string, { apiToken }: Settings): string {
  const { iss, sub, sid } = json(token.split(".")[1]);
  const about = JSON.stringify(["session mark", iss, sub, sid]);
  return createHmac("sha256", apiToken).update(about).digest("base64url").slice(0, 22);
}

/** Refuses anyone without a valid sign-in. Whether they are a member is for the API to say. */
export function admit(request: Request): { token: string; settings: Settings } {
  const settings = readSettings();
  const token = sessionCookie(request.headers.get("cookie") ?? "");
  const good = token && valid(token, settings);
  // A browser that does not say where a call is from is taken to be ours.
  const from = request.headers.get("sec-fetch-site") ?? "";
  // A form that another site sends looks like a page that is opened, but never brings the cookie.
  const isOpened = request.headers.get("sec-fetch-dest") === "document" && ["GET", "HEAD"].includes(request.method);
  const elsewhere = ["cross-site", "same-site"].includes(from) && !isOpened;
  if (!good) throw new Refused(401, "Sign in first", undefined, elsewhere);
  if (good === "over") throw new Refused(401, "Sign in first", markOf(token, settings));
  return { token, settings };
}

export function refusal(error: unknown): Response {
  const { status, message, over, elsewhere } = error instanceof Refused ? error : new Refused(500, "Something went wrong");
  const headers = new Headers({ "cache-control": "no-store" });
  // Nobody is signed in, so what the last person kept in this browser goes, also when no script runs.
  if (over) headers.set(OVER, over);
  else if (status === 401 && !elsewhere) headers.set("clear-site-data", '"storage"');
  return Response.json({ detail: message }, { status, headers });
}

/** The same refusal as a small page, for a person who opened the site. Nothing in it is about them,
 *  and it has no script and loads nothing. Without a sign-in it goes on to the sign-in page. */
export function refusalPage(error: unknown, search = ""): Response {
  const said = refusal(error);
  const headers = new Headers(said.headers);
  headers.set("content-type", "text/html; charset=utf-8");
  headers.set("content-security-policy", "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'");
  const signIn = `/sign-in${kept(search)}`; // nothing in it needs escaping
  const [heading, text, onward] =
    said.status === 401
      ? [
          "Sign in to use Stack Finder",
          `<p>This is a private tool.</p><p><a href="${signIn}">Sign in</a></p>`,
          `<meta http-equiv="refresh" content="0;url=${signIn}">`,
        ]
      : ["Stack Finder is not available right now", "", ""];
  return new Response(
    `<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">${onward}
<title>Stack Finder</title><style>:root{color-scheme:light dark;font:14px/1.5 system-ui,sans-serif}
body{display:grid;place-content:center;min-height:90vh;margin:0;padding:16px;text-align:center;background:#fafafa;color:#141416}
h1{margin:8px 0;font-size:24px;line-height:1.25}p{margin:0}
@media (prefers-color-scheme:dark){body{background:#18181b;color:#f4f4f5}}</style>
<main><p><strong>Stack Finder</strong></p><h1>${heading}</h1>${text}</main></html>`,
    { status: said.status, headers },
  );
}

// Read each time. Anything missing or odd closes the whole site.
function readSettings(): Settings {
  const env = process.env;
  try {
    const { API_TOKEN: apiToken, CLERK_ISSUER: issuer, CLERK_AUDIENCE: audience } = env;
    const pem = env.CLERK_JWT_KEY?.trim();
    if (!apiToken || !issuer || audience !== "stack-finder" || apiToken === env.API_INTERNAL_TOKEN) throw new Error();
    if (!pem?.startsWith("-----BEGIN PUBLIC KEY-----")) throw new Error(); // never a private one
    const key = createPublicKey(pem);
    if (key.asymmetricKeyType !== "rsa" || key.asymmetricKeyDetails!.modulusLength! < 2048) throw new Error();
    return { api: exactOrigin(env.API_URL), origin: exactOrigin(env.APP_ORIGIN), apiToken, issuer, audience, key };
  } catch {
    throw new Refused(503, "Sign-in is not set up"); // without the reason, which could hold a secret
  }
}

function exactOrigin(value = ""): string {
  const { origin, protocol, hostname } = new URL(value);
  const local = protocol === "http:" && ["localhost", "127.0.0.1"].includes(hostname);
  if (origin !== value || (protocol !== "https:" && !local)) throw new Error();
  return origin;
}

function sessionCookie(cookies: string): string | undefined {
  const name = "__session=";
  const found = cookies.split(";").map((c) => c.trim()).filter((c) => c.startsWith(name));
  return found.length === 1 ? found[0].slice(name.length) : undefined; // two could be read two ways
}

function valid(token: string, { key, issuer, audience, origin }: Settings): boolean | "over" {
  if (token.length > MOST_TOKEN || !/^[\w-]+\.[\w-]+\.[\w-]+$/.test(token)) return false;
  const [head, body, signature] = token.split(".");
  try {
    const { alg, typ, cat, crit } = json(head);
    // `cat` is Clerk's mark for a session. The same key also signs its other tokens.
    if (alg !== "RS256" || typ !== "JWT" || cat !== "cl_B7d4PD111AAA" || crit !== undefined) return false;
    if (!verify("RSA-SHA256", Buffer.from(`${head}.${body}`), key, Buffer.from(signature, "base64url")))
      return false;
    const claims = json(body);
    const { iss, aud, azp, sub, sid, sts, exp, nbf, iat } = claims;
    const now = Date.now() / 1000;
    const ours =
      claims.v === 2 &&
      !("act" in claims) && // someone else signed in as them
      iss === issuer &&
      aud === audience &&
      azp === origin &&
      typeof sub === "string" && /^user_\w+$/.test(sub) &&
      typeof sid === "string" && /^sess_\w+$/.test(sid) &&
      (sts === undefined || sts === "active") &&
      [claims.typ, claims.type, claims.token_type, claims.token_use].every((kind) =>
        [undefined, "session", "session_token"].includes(kind as string),
      ) &&
      [exp, nbf, iat].every(Number.isFinite) &&
      Number(nbf) <= now &&
      Number(iat) <= now;
    return ours && (Number(exp) > now || "over");
  } catch {
    return false;
  }
}

function json(part: string): Record<string, unknown> {
  return JSON.parse(Buffer.from(part, "base64url").toString());
}
