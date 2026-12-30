// Who may pass. proxy.ts asks before anything is served, and the API route asks again by itself.

const MOST_QUERY = 8192;
export const MOST_BODY = 131_072;

// The only calls that exist for a browser, spelled exactly like this.
const ROUTES: Record<string, RegExp> = {
  GET: /^\/api\/(categories|products|sizes|reports|(projects|runs|reports)\/[A-Za-z0-9_-]{1,128})$/,
  POST: /^\/api\/(projects|runs|decide)$/,
};

// Which start it is. The page makes one with crypto.randomUUID() for each that the person asks for.
const START_KEY = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

type Settings = { api: string; apiToken: string; origin: string };

export class Refused extends Error {
  status: number;
  constructor(status: number, detail: string) {
    super(detail);
    this.status = status;
  }
}

type Admitted = { settings: Settings; path: string; startKey?: string };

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
  const settings = admit(request);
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
  return { settings, path: pathname + search, startKey };
}

/** Refuses everything while a setting is missing, and what another site's page asks for by itself. */
export function admit(request: Request): Settings {
  const settings = readSettings();
  // A browser that does not say where a call is from is taken to be ours.
  const from = request.headers.get("sec-fetch-site") ?? "";
  // A form that another site sends looks like a page that is opened, but only reading one is.
  const isOpened = request.headers.get("sec-fetch-dest") === "document" && ["GET", "HEAD"].includes(request.method);
  if (["cross-site", "same-site"].includes(from) && !isOpened) throw new Refused(403, "Not allowed from here");
  return settings;
}

export function refusal(error: unknown): Response {
  const { status, message } = error instanceof Refused ? error : new Refused(500, "Something went wrong");
  return Response.json({ detail: message }, { status, headers: { "cache-control": "no-store" } });
}

/** The same refusal as a small page, for a person who opened the site. It has no script and loads nothing. */
export function refusalPage(error: unknown): Response {
  const { status, headers } = refusal(error);
  headers.set("content-type", "text/html; charset=utf-8");
  headers.set("content-security-policy", "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'");
  return new Response(
    `<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Stack Finder</title><style>:root{color-scheme:light dark;font:14px/1.5 system-ui,sans-serif}
body{display:grid;place-content:center;min-height:90vh;margin:0;padding:16px;text-align:center;background:#fafafa;color:#141416}
h1{margin:8px 0;font-size:24px;line-height:1.25}p{margin:0}
@media (prefers-color-scheme:dark){body{background:#18181b;color:#f4f4f5}}</style>
<main><p><strong>Stack Finder</strong></p><h1>Stack Finder is not available right now</h1></main></html>`,
    { status, headers },
  );
}

// Read each time. Anything missing or odd closes the whole site.
function readSettings(): Settings {
  const env = process.env;
  try {
    const { API_TOKEN: apiToken } = env;
    if (!apiToken || apiToken === env.API_INTERNAL_TOKEN) throw new Error();
    return { api: exactOrigin(env.API_URL), origin: exactOrigin(env.APP_ORIGIN), apiToken };
  } catch {
    throw new Refused(503, "Stack Finder is not set up"); // without the reason, which could hold a secret
  }
}

function exactOrigin(value = ""): string {
  const { origin, protocol, hostname } = new URL(value);
  const local = protocol === "http:" && ["localhost", "127.0.0.1"].includes(hostname);
  if (origin !== value || (protocol !== "https:" && !local)) throw new Error();
  return origin;
}
