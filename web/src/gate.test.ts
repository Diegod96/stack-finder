// Runs offline. Keys and sign-ins are made here, and the "API" is a server in this process.
import assert from "node:assert/strict";
import { createHmac, generateKeyPairSync, sign, type KeyObject } from "node:crypto";
import { spawn, spawnSync } from "node:child_process";
import { createServer, type IncomingHttpHeaders, type ServerResponse } from "node:http";
import { connect, type AddressInfo } from "node:net";
import { Readable } from "node:stream";
import { after, beforeEach, test } from "node:test";
import "next/dist/server/node-environment-baseline.js"; // first: the rest of Next needs what it sets
import { getCloneableBody } from "next/dist/server/body-streams.js";
import { unstable_doesMiddlewareMatch as matches } from "next/experimental/testing/server.js";
import * as route from "./app/api/[...path]/route.ts";
import { MOST_BODY } from "./gate.ts";
import { register } from "./instrumentation.ts";
import { config, proxy } from "./proxy.ts";

const pair = () => generateKeyPairSync("rsa", { modulusLength: 2048 });
const ours = pair();
const APP = "http://localhost:40000";
const pem = ours.publicKey.export({ type: "spki", format: "pem" }).toString();

type Seen = { method?: string; url?: string; headers: IncomingHttpHeaders; body: string };
let seen: Seen[] = [];
const ok = (response: ServerResponse): unknown =>
  response.writeHead(200, { "content-type": "application/json", "set-cookie": "x=1", "x-inner": "1" }).end('{"ok":1}');
let answer = ok;
const upstream = createServer(async (request, response) => {
  let body = "";
  for await (const part of request) body += part;
  seen.push({ method: request.method, url: request.url, headers: request.headers, body });
  answer(response);
});
await new Promise<void>((done) => upstream.listen(0, "127.0.0.1", done));
after(() => upstream.close());

const settings = {
  API_URL: `http://127.0.0.1:${(upstream.address() as AddressInfo).port}`,
  API_TOKEN: "service-canary",
  APP_ORIGIN: APP,
  CLERK_ISSUER: "https://clerk.test.invalid",
  CLERK_AUDIENCE: "stack-finder",
  CLERK_JWT_KEY: pem,
};
beforeEach(() => {
  seen = [];
  answer = ok;
  delete process.env.API_INTERNAL_TOKEN;
  Object.assign(process.env, settings);
});

const b64 = (value: unknown) => Buffer.from(JSON.stringify(value)).toString("base64url");
function token(claims: object = {}, head: object = {}, key: KeyObject = ours.privateKey) {
  const now = Math.floor(Date.now() / 1000);
  const text = [
    b64({ alg: "RS256", typ: "JWT", cat: "cl_B7d4PD111AAA", kid: "test", ...head }),
    b64({
      v: 2, iss: settings.CLERK_ISSUER, aud: "stack-finder", azp: APP, sub: "user_a", sid: "sess_a",
      iat: now, nbf: now, exp: now + 60, ...claims,
    }),
  ].join(".");
  return `${text}.${sign("RSA-SHA256", Buffer.from(text), key).toString("base64url")}`;
}

const KEY = "0b0e7a52-6f0f-4c55-9d53-2f6a8f1f7a11"; // for a start, as crypto.randomUUID() makes them
type Init = RequestInit & { duplex?: "half" };
function ask(path: string, { headers, ...init }: Init = {}, cookie = `__session=${token()}`) {
  const post: HeadersInit = init.method === "POST" ? { origin: APP, "content-type": "application/json" } : {};
  const start = path === "/api/runs" && { "idempotency-key": KEY };
  return new Request(APP + path, { ...init, headers: { cookie, ...post, ...start, ...(headers as object) } });
}
/** What the route answers, with or without proxy.ts in front of it. */
const call = (request: Request) => route[request.method as "GET"](request);

async function refused(response: Response | undefined, status: number, why?: string) {
  assert.equal(response?.status, status, why);
  assert.equal(response!.headers.get("cache-control"), "no-store", why);
  assert.deepEqual(Object.keys(await response!.json()), ["detail"], why);
}
/** Both layers refuse it by themselves, and nothing is sent on. */
async function bothRefuse(make: () => Request, status: number, why?: string) {
  await refused(proxy(make()), status, why);
  await refused(await call(make()), status, why);
  assert.equal(seen.length, 0, why);
}

const GETS = [
  "/api/categories", "/api/products?category=database", "/api/sizes", "/api/sizes?project_id=p1&category=database",
  "/api/session", "/api/runs/0f3a", "/api/reports/demo", "/api/reports/sample", "/api/reports/a_B-9",
];
const POSTS = ["/api/projects", "/api/runs", "/api/decide"];

test("every listed call goes on with our own credentials and none of the caller's", async () => {
  const forged = {
    authorization: "Bearer mine", "x-stack-user-token": "mine", "x-stack-owner": "mine",
    "x-forwarded-host": "evil.test", "x-other": "mine", "accept-encoding": "br",
  };
  for (const path of [...GETS, ...POSTS]) {
    seen = [];
    const session = token();
    const method = POSTS.includes(path) ? "POST" : "GET";
    const body = method === "POST" ? '{"é":1}' : undefined;
    const make = () => ask(path, { method, body, headers: forged }, `other=1; __session=${session}; __session_x=2`);
    assert.equal(proxy(make()).headers.get("x-middleware-next"), "1", path);
    const response = await call(make());
    assert.equal(response.status, 200, path);
    assert.deepEqual(Object.fromEntries(response.headers), {
      "cache-control": "no-store",
      "content-type": "application/json",
      "x-session-mark": response.headers.get("x-session-mark"),
    });
    assert.deepEqual(await response.json(), { ok: 1 });
    assert.equal(seen.length, 1);
    const [{ headers, ...rest }] = seen;
    assert.deepEqual(rest, { method, url: path, body: body ?? "" });
    assert.equal(headers.authorization, "Bearer service-canary");
    assert.equal(headers["x-stack-user-token"], session);
    assert.equal(headers.origin, method === "POST" ? APP : undefined);
    assert.equal(headers["content-type"], method === "POST" ? "application/json" : undefined);
    assert.equal(headers.cookie, undefined);
    assert.doesNotMatch(JSON.stringify(headers), /mine|evil/);
  }
});

test("a page can tell that the sign-in changed, but not who anyone is", async () => {
  const markOf = async (claims: object) => (await call(ask("/api/session", {}, `__session=${token(claims)}`))).headers.get("x-session-mark")!;
  const mine = await markOf({});
  assert.match(mine, /^[\w-]{22}$/);
  assert.equal(await markOf({ iat: 1, exp: 9_999_999_999 }), mine); // a renewed token
  const others = [await markOf({ sid: "sess_a2" }), await markOf({ sub: "user_b" }), await markOf({ sub: "user_b", sid: "sess_b" })];
  assert.equal(new Set([mine, ...others]).size, 4);
  process.env.API_TOKEN = "another"; // so nobody can work it out from ids that they know
  assert.notEqual(await markOf({}), mine);
  process.env.API_TOKEN = settings.API_TOKEN;

  // Sent back it can only refuse, before anything is passed on. It is not passed on either.
  for (const path of ["/api/runs/a", ...POSTS]) {
    const post = POSTS.includes(path) && { method: "POST", body: "{}" };
    const withMark = (mark: string, cookie?: string) => () => ask(path, { ...post, headers: { "x-session-mark": mark } }, cookie);
    seen = [];
    for (const wrong of [others[0], "", "x", `${mine}, ${mine}`]) await bothRefuse(withMark(wrong), 412);
    await bothRefuse(withMark(mine, "x=1"), 401);
    assert.equal((await call(withMark(mine)())).status, 200);
    assert.equal(seen.length, 1);
    assert.equal(seen[0].headers["x-session-mark"], undefined);
  }
});

test("without a sign-in the browser is told to drop what this site kept", async () => {
  for (const response of [proxy(ask("/?run=a", {}, "")), proxy(ask("/api/session", {}, "")), await call(ask("/api/session", {}, ""))])
    assert.equal(response.headers.get("clear-site-data"), '"storage"');
  // Nor by a call that another site's page makes by itself. A page the person opened still does.
  for (const [site, dest, clear] of [
    ["cross-site", "image", null],
    ["same-site", "empty", null],
    ["cross-site", "document", '"storage"'],
    ["same-origin", "empty", '"storage"'],
    ["none", "document", '"storage"'],
  ] as const) {
    const from = { headers: { "sec-fetch-site": site, "sec-fetch-dest": dest } };
    for (const response of [proxy(ask("/api/session", from, ""))!, await call(ask("/api/session", from, ""))])
      assert.deepEqual([response.status, response.headers.get("clear-site-data")], [401, clear], `${site} ${dest}`);
  }
  const form = { method: "POST", headers: { "sec-fetch-site": "cross-site", "sec-fetch-dest": "document" } };
  assert.deepEqual([proxy(ask("/", form, ""))!].map((r) => [r.status, r.headers.get("clear-site-data")]), [[401, null]]);
  // Not by another refusal, as then someone else's things may be there.
  const other = await call(ask("/api/session", { headers: { "x-session-mark": "x" } }));
  assert.deepEqual([other.status, other.headers.get("clear-site-data")], [412, null]);

  // Nor when a good token only ran out. Then it says whose that was, so the page can tell.
  const mark = (await call(ask("/api/session"))).headers.get("x-session-mark");
  const now = Math.floor(Date.now() / 1000);
  for (const [claims, over, clear] of [
    [{ exp: now - 1 }, mark, null],
    [{ exp: now - 1, azp: "https://evil.test" }, null, '"storage"'],
  ] as const) {
    seen = [];
    const cookie = `__session=${token(claims)}`;
    for (const response of [proxy(ask("/?run=a", {}, cookie)), await call(ask("/api/session", {}, cookie))])
      assert.deepEqual([response.status, response.headers.get("x-session-over"), response.headers.get("clear-site-data")], [401, over, clear]);
    assert.equal(seen.length, 0);
  }
});

test("when to try again is passed on, if it is a number of seconds", async () => {
  for (const [said, passed] of [["30", "30"], ["soon", null], ["Wed, 21 Oct 2026 07:28:00 GMT", null], ["1".repeat(7), null]]) {
    answer = (r) => r.writeHead(503, { "content-type": "application/json", "retry-after": said! }).end("{}");
    assert.equal((await call(ask("/api/session"))).headers.get("retry-after"), passed);
  }
});

test("that there is no capacity is passed on, and only that word", async () => {
  for (const [said, passed] of [[{ "x-no-capacity": "canary" }, "1"], [{ "x-other": "1" }, null]] as const) {
    answer = (r) => r.writeHead(503, { "content-type": "application/json", ...said }).end('{"detail":"No"}');
    const response = await call(ask("/api/session"));
    assert.deepEqual([response.headers.get("x-no-capacity"), response.headers.get("x-other")], [passed, null]);
  }
});

test("any other method or address does not exist, signed in or not", async () => {
  const paths = [...GETS, ...POSTS].map((p) => p.split("?")[0]);
  for (const path of new Set(paths))
    for (const method of ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]) {
      const listed = GETS.some((p) => p.split("?")[0] === path) ? "GET" : "POST";
      const both = path === "/api/runs" ? "POST" : listed;
      if (method !== both) await bothRefuse(() => ask(path, { method }), 404, `${method} ${path}`);
    }
  for (const path of [
    "/api", "/api/", "/api/health", "/api/unfinished-runs", "/api/openapi.json", "/api/runs/", "/api/runs/a/",
    "/api/runs/a/b", "/api//runs/a", "/api/runs/a/progress-grant", "/api/runs/%61", "/api/runs/a%2Fb",
    "/api/runs/%2e%2e%2fhealth", "/api/runs/a.b", "/api/runs/a;b", "/api/runs/a%00", "/api/runs/%zz",
    "/api/reports/é", "/api/reports/" + "a".repeat(129), "/api/Sizes",
  ]) {
    await bothRefuse(() => ask(path), 404, path);
    await bothRefuse(() => ask(path, {}, ""), 404, path);
  }
  await refused(await call(ask("/%61pi/health")), 404);
});

test("only a session that we can prove gets in", async () => {
  const now = Math.floor(Date.now() / 1000);
  const [head, body] = token().split(".");
  const session = { typ: "JWT", cat: "cl_B7d4PD111AAA" };
  const hmac = `${b64({ alg: "HS256", ...session })}.${body}`;
  const bad: Record<string, string> = {
    none: "", empty: "__session=", words: "__session=a.b.c", quoted: `__session="${token()}"`,
    twice: `__session=${token()}; __session=${token()}`, "other name": `__session_x=${token()}`,
    "no signature": `__session=${head}.${body}.`, "alg none": `__session=${b64({ alg: "none", ...session })}.${body}.AA`,
    "our key as a password": `__session=${hmac}.${createHmac("sha256", pem).update(hmac).digest("base64url")}`,
    "changed after signing": `__session=${head}.${b64({ sub: "user_b" })}.${token().split(".")[2]}`,
  };
  const heads: Record<string, unknown[]> = {
    alg: ["RS512"], typ: [undefined, "at+jwt"], crit: [["x"]],
    cat: [undefined, "", "cl_B7d4PD222AAA", "cl_B7d4PD333AAA", "cl_B7d4PD444AAA", ["cl_B7d4PD111AAA"]],
  };
  for (const [name, values] of Object.entries(heads))
    for (const value of values) bad[`${name} ${JSON.stringify(value)}`] = `__session=${token({}, { [name]: value })}`;
  bad["another key"] = `__session=${token({}, {}, pair().privateKey)}`;
  const claims: Record<string, unknown[]> = {
    iss: [undefined, "https://other.invalid"], aud: [undefined, "other", [], ["stack-finder"]],
    azp: [undefined, "https://localhost:40000", "http://localhost:40001", APP + "/"],
    sub: [undefined, "", "mch_a", "user_", "user_é", "user_a\n", ["user_a"]],
    sid: [undefined, "", "oat_a", "sess_", "sess_é", "sess_a\n", ["sess_a"]],
    sts: ["pending", null], typ: ["access"], type: ["m2m_token"], token_type: ["oauth_token"],
    v: [undefined, 1, "2"], token_use: ["access"], act: [{ sub: "user_b" }, "", false, null],
    exp: [undefined, now - 1, now, String(now + 60)], nbf: [undefined, now + 30], iat: [undefined, now + 3],
  };
  for (const [name, values] of Object.entries(claims))
    for (const value of values) bad[`${name} ${JSON.stringify(value)}`] = `__session=${token({ [name]: value })}`;

  for (const [why, cookie] of Object.entries(bad)) {
    await bothRefuse(() => ask("/api/runs/a", {}, cookie), 401, why);
    await bothRefuse(() => ask("/api/runs", { method: "POST", body: "{}" }, cookie), 401, why);
    await refused(proxy(ask("/?run=a", {}, cookie)), 401, why);
  }
  for (const claims of [{ sts: "active" }, { typ: "session" }, { token_type: "session_token" }])
    assert.equal((await call(ask("/api/session", {}, `__session=${token(claims)}`))).status, 200);
});

test("nothing opens while a setting is missing or wrong", async () => {
  const wrong: Record<string, string[]> = {
    API_URL: ["", "api", "http://api.test", settings.API_URL + "/", "https://u:p@api.test"],
    API_TOKEN: [""], CLERK_ISSUER: [""], CLERK_AUDIENCE: ["", "other"],
    APP_ORIGIN: ["", "*", "http://app.test", APP + "/"],
    API_INTERNAL_TOKEN: [settings.API_TOKEN],
    CLERK_JWT_KEY: [
      "", "nonsense", ours.privateKey.export({ type: "pkcs8", format: "pem" }).toString(),
      generateKeyPairSync("ec", { namedCurve: "P-256" }).publicKey.export({ type: "spki", format: "pem" }).toString(),
      generateKeyPairSync("rsa", { modulusLength: 1024 }).publicKey.export({ type: "spki", format: "pem" }).toString(),
    ],
  };
  for (const [name, values] of Object.entries(wrong))
    for (const value of values) {
      Object.assign(process.env, { ...settings, [name]: value });
      await bothRefuse(() => ask("/api/sizes"), 503, `${name}=${value}`);
      await refused(proxy(ask("/")), 503, `${name}=${value}`);
      delete process.env[name];
    }
});

test("a write must come from our own page, as plain JSON", async () => {
  const post = (headers: Record<string, string>) => () => ask("/api/decide", { method: "POST", body: "{}", headers });
  for (const origin of ["", "null", "https://evil.test", "https://localhost:40000", "http://localhost:40001", APP + "/"])
    await bothRefuse(post({ origin }), 403, origin);
  await bothRefuse(() => {
    const request = ask("/api/decide", { method: "POST", body: "{}" });
    request.headers.delete("origin");
    return request;
  }, 403);
  for (const encoding of ["gzip", "br", "identity, gzip"]) await bothRefuse(post({ "content-encoding": encoding }), 415);
  for (const type of ["", "text/plain", "application/json, text/plain", "application/jsonp", "application/json; charset=utf-16"])
    await bothRefuse(post({ "content-type": type }), 415, type);
  assert.equal((await call(post({ "content-type": "application/json; charset=utf-8" })())).status, 200);
});

test("a start needs one key of the right kind, and no other call passes one on", async () => {
  const start = (keys: string[]) => () => {
    const request = ask("/api/runs", { method: "POST", body: "{}" });
    request.headers.delete("idempotency-key");
    for (const key of keys) request.headers.append("idempotency-key", key);
    return request;
  };
  for (const keys of [
    [], [""], [KEY, KEY], [KEY, "x"], [`${KEY},`], [KEY.toUpperCase()], [KEY.replaceAll("-", "")], [`{${KEY}}`], [KEY + "0"],
    [KEY.slice(1)], [KEY.replace("-4", "-1")], [KEY.replace("-4", "-7")], [KEY.replace("-9d", "-7d")], [KEY.replace("-9d", "-cd")],
    [KEY.replace("a", "g")], [`urn:uuid:${KEY}`], ["00000000-0000-0000-0000-000000000000"],
  ])
    await bothRefuse(start(keys), 400, keys.join());
  await refused(await call(ask("/api/runs", { method: "POST", body: "{}", headers: { "idempotency-key": "x" } }, "")), 401);
  assert.equal(seen.length, 0);

  assert.equal((await call(start([KEY])())).status, 200);
  assert.equal(seen[0].headers["idempotency-key"], KEY);
  for (const path of ["/api/projects", "/api/decide", "/api/runs/a", "/api/session"]) {
    seen = [];
    const post = POSTS.includes(path) && { method: "POST", body: "{}" };
    const response = await call(ask(path, { ...post, headers: { "idempotency-key": KEY } }));
    assert.deepEqual([response.status, seen[0].headers["idempotency-key"]], [200, undefined], path);
  }
});

test("a body or address is cut off exactly at its limit, whatever it says about its size", async () => {
  const json = (size: number) => JSON.stringify("a".repeat(size - 2));
  const chunked = (text: string, step = 1000) => {
    let at = 0;
    return new ReadableStream({
      pull(control) {
        if (at >= text.length) return control.close();
        control.enqueue(new TextEncoder().encode(text.slice(at, (at += step))));
      },
    });
  };
  for (const path of POSTS) {
    const post = (body: BodyInit, headers = {}) => call(ask(path, { method: "POST", body, headers, duplex: "half" }));
    for (const body of [json(MOST_BODY), chunked(json(MOST_BODY))]) assert.equal((await post(body)).status, 200);
    assert.deepEqual(seen.map((s) => s.body.length), [MOST_BODY, MOST_BODY]);
    seen = [];
    await refused(await post(json(MOST_BODY + 1)), 413);
    await refused(await post(chunked(json(MOST_BODY + 1))), 413);
    await refused(await post(chunked(json(MOST_BODY + 1)), { "content-length": "2" }), 413);
    await bothRefuse(() => ask(path, { method: "POST", body: "{}", headers: { "content-length": String(MOST_BODY + 1) } }), 413);
    for (const body of ["", "{", "{}{}", new Uint8Array([0x22, 0xff, 0x22])]) await refused(await post(body), 422);
    assert.equal(seen.length, 0);
  }
  let pulled = 0;
  const endless = new ReadableStream({ pull: (c) => c.enqueue(new Uint8Array(++pulled && 65_536)) });
  await refused(await call(ask("/api/runs", { method: "POST", body: endless, duplex: "half" })), 413);
  assert.ok(pulled < 10, `read ${pulled} parts of an endless body`);

  const long = (size: number) => "/api/sizes?a=" + "b".repeat(size - 2);
  assert.equal((await call(ask(long(8192)))).status, 200);
  seen = [];
  await bothRefuse(() => ask(long(8193)), 413);
  for (const query of ["?a=%zz", "?a=%ff"]) await bothRefuse(() => ask("/api/sizes" + query), 400);
});

test("only a plain JSON answer comes back, and no redirect is followed", async () => {
  const says = (status: number, headers: Record<string, string>, text = "canary") => (r: ServerResponse) =>
    void r.writeHead(status, headers).end(text);
  const type = { "content-type": "application/json" };
  for (const status of [401, 403, 404, 422, 429, 503]) {
    answer = says(status, type, '{"detail":"No"}');
    await refused(await call(ask("/api/runs/a")), status);
  }
  const bad = [
    says(307, { ...type, location: settings.API_URL + "/api/health" }), says(302, { location: "/" }),
    says(500, { "content-type": "text/plain" }), says(200, { "content-type": "text/html" }), says(200, {}),
    (r: ServerResponse) => void r.destroy(),
  ];
  for (const reply of bad) {
    seen = [];
    answer = reply;
    const response = await call(ask("/api/runs", { method: "POST", body: "{}" }));
    assert.doesNotMatch(await response.clone().text(), /canary/);
    await refused(response, 502);
    assert.equal(seen.length, 1); // no second try, and nothing followed
  }
});

test("pages need a sign-in too. Only the page's own files and icon do not", () => {
  const covered = (url: string) => matches({ config, nextConfig: {}, url });
  for (const path of ["/", "/?run=a", "/no/such/page", "/api/sizes", "/logos/neon.png", "/_next/image", "/_next/data/x.json",
    "/_next/staticx", "/favicon.icox", "/x/favicon.ico", "/x/_next/static/a.js"])
    assert.equal(covered(path), true, path);
  for (const path of ["/_next/static/chunks/a.js", "/favicon.ico"]) assert.equal(covered(path), false, path);
  const page = proxy(ask("/?run=a"));
  assert.equal(page.headers.get("x-middleware-next"), "1");
  assert.equal(page.headers.get("cache-control"), "no-store");
  for (const response of [page, proxy(ask("/sign-in", {}, ""))!]) {
    assert.equal(response.headers.get("content-security-policy"), "frame-ancestors 'none'");
    assert.equal(response.headers.get("x-content-type-options"), "nosniff");
    assert.equal(response.headers.get("referrer-policy"), "same-origin");
  }
  const refused = proxy(ask("/", { headers: { accept: "text/html" } }, ""))!;
  assert.match(refused.headers.get("content-security-policy")!, /frame-ancestors 'none'/);
});

test("nothing is written to the log", async (t) => {
  const spies = (["log", "warn", "error", "info", "debug"] as const).map((name) => t.mock.method(console, name, () => {}));
  answer = (r) => void r.destroy();
  await call(ask("/api/runs/a"));
  await call(ask("/api/runs/a", {}, "__session=a.b.c"));
  process.env.CLERK_JWT_KEY = "nonsense";
  proxy(ask("/"));
  assert.equal(spies.reduce((sum, spy) => sum + spy.mock.callCount(), 0), 0);
});

test("Next's own warning about a large body leaves out the address", async (t) => {
  const warn = t.mock.method(console, "warn", () => {});
  register();
  const large = Object.assign(Readable.from([Buffer.alloc(9)]), { url: "/api/runs?canary" });
  await getCloneableBody(large as never, 8).cloneBodyStream().resume().toArray();
  console.warn("something else", 1);
  const odd = { toString: () => assert.fail("read as text") };
  console.warn(odd);
  assert.deepEqual(warn.mock.calls.map((c) => c.arguments), [["A request body was too large"], ["something else", 1], [odd]]);
});

// Next changes an address before our code sees it, so these are sent byte for byte to a real server.
// NEXT_MODE=dev tries the dev server instead, which cannot run next to `make web`.
test("through Next itself, a refused address reaches nobody and a tidied one gains nothing", async (t) => {
  const mode = process.env.NEXT_MODE ?? "start";
  const next = "node_modules/.bin/next";
  const { PATH, HOME, TMPDIR } = process.env;
  const env = { PATH, HOME, TMPDIR, NEXT_TELEMETRY_DISABLED: "1", ...settings } as unknown as NodeJS.ProcessEnv;
  const cwd = new URL("..", import.meta.url);
  if (mode === "start") assert.equal(spawnSync(next, ["build"], { cwd, env }).status, 0, "next build");
  const server = spawn(next, [mode, "-H", "127.0.0.1", "--port", "0"], { cwd, env });
  t.after(() => server.kill());
  let log = "";
  await new Promise<unknown>((ready) => {
    server.on("exit", ready);
    server.stdout.on("data", (text) => /Ready in/.test((log += text)) && ready(0));
    server.stderr.on("data", (text) => (log += text));
  });
  const port = Number(/Local: +http:\/\/127\.0\.0\.1:(\d+)/.exec(log)?.[1]);

  async function raw(target: string, cookie = "", chunks?: string[], more = "") {
    seen = [];
    const socket = connect(port, "127.0.0.1");
    const post = `origin: ${APP}\r\ncontent-type: application/json\r\ntransfer-encoding: chunked\r\n`;
    socket.write(`${chunks ? "POST" : "GET"} ${target} HTTP/1.1\r\nhost: localhost\r\nconnection: close\r\n`);
    socket.write(`cookie: ${cookie}\r\n${chunks ? post : ""}${more}\r\n`);
    for (const chunk of chunks ?? []) socket.write(`${chunk.length.toString(16)}\r\n${chunk}\r\n`);
    if (chunks) socket.write("0\r\n\r\n");
    const [head] = Buffer.concat(await socket.toArray()).toString().split("\r\n\r\n");
    const sent = seen.map((s) => `${s.method} ${s.url}`);
    return { status: Number(head.split(" ")[1]), to: /^location: (.*)$/im.exec(head)?.[1], sent };
  }
  const signed = (target: string) => raw(target, `__session=${token()}`);

  const query = (start: string, size: number, fill = "b") => "/api/sizes?" + start + fill.repeat(size - start.length);
  for (const start of ["a=", "a=%41", "a=%41%42%43"]) {
    const good = await signed(query(start, 8192));
    assert.deepEqual([good.status, good.sent.length], [200, 1], start);
    assert.deepEqual(await raw(query(start, 8192)), { status: 401, to: undefined, sent: [] }, start);
  }
  const refusals: [number, string[]][] = [
    [413, [query("a=", 8193), query("a=%41", 8193), query("", 8193, "&"), query("_rsc=", 8193), query("nxtPa=", 8193),
      "/api/sizes?a=" + "%41".repeat(2731)]],
    [400, ["/api/sizes?a=%zz", "/api/sizes?a=%", "/api/sizes?a=%ff", "/api/sizes?%c3=1", "/api/runs/a#b", "/api/runs/a#", "/api/sizes?#", "/api/sizes?a=1#",
      "/api/sizes?a=1#" + "b".repeat(9000)]],
    [404, ["/api/x/../health", "/api/runs/%2e%2e/health", "/_next/static/../../api/health", "/api/runs/a/.",
      "/api/runs/a/b/..", "/api/runs/%61", "/api/runs/..%2fhealth", "/api/runs/a%23"]],
  ];
  for (const [status, targets] of refusals)
    for (const target of targets)
      for (const ask of [signed, raw])
        assert.deepEqual(await ask(target), { status, to: undefined, sent: [] }, target.slice(0, 60));

  // Next works these out by itself. What is left must be listed, needs a sign-in and is all that is sent.
  for (const target of ["/api/x/../runs/a", "/api/x/%2e%2E/runs/a", "/api/./runs/a", "/../../api/runs/a",
    "/_next/static/../../api/runs/a", "/_next/static/%2e%2e/%2e%2e/api/runs/a"]) {
    assert.deepEqual(await signed(target), { status: 200, to: undefined, sent: ["GET /api/runs/a"] }, target);
    assert.deepEqual(await raw(target), { status: 401, to: undefined, sent: [] }, target);
  }
  // It answers these with a redirect before proxy.ts runs. Nothing is sent on, and the new address is checked.
  for (const [target, to, status] of [
    ["//api/runs/a", "/api/runs/a", 401], ["/api//runs/a", "/api/runs/a", 401], ["/api\\runs\\a", "/api/runs/a", 401],
    ["/api/x/..//runs/a", "/api/runs/a", 401], ["//api//health", "/api/health", 404], ["//evil.test/a", "/evil.test/a", 401],
  ] as const) {
    for (const ask of [signed, raw]) assert.deepEqual(await ask(target), { status: 308, to, sent: [] }, target);
    assert.deepEqual(await raw(to), { status, to: undefined, sent: [] }, to);
  }

  // Next keeps only the start of a large body. Cut anywhere, this one is still JSON, so it must not be let through.
  const session = `__session=${token()}`;
  for (const step of [1000, 65_536, 1_000_000])
    for (const size of [MOST_BODY, MOST_BODY + 1, 262_144, 262_145, 1_000_000]) {
      const body = "{}".padEnd(size);
      const chunks = Array.from({ length: Math.ceil(size / step) }, (_, i) => body.slice(i * step, (i + 1) * step));
      const { status, sent } = await raw("/api/decide?canary", session, chunks);
      const fits = size === MOST_BODY;
      assert.deepEqual([status, sent.length], fits ? [200, 1] : [413, 0], `${size} by ${step}`);
      if (fits) assert.equal(seen[0].body, body);
    }
  for (const [keys, status] of [[[], 400], [[KEY, KEY], 400], [[KEY.toUpperCase()], 400], [[KEY], 200]] as const) {
    const more = keys.map((key) => `idempotency-key: ${key}\r\n`).join("");
    const { sent, ...said } = await raw("/api/runs", session, ["{}"], more);
    assert.deepEqual([said.status, sent.length], [status, status === 200 ? 1 : 0], more);
  }
  assert.ok(!log.includes(KEY));
  assert.match(log, /A request body was too large/);
  assert.doesNotMatch(log, /canary/);
});

test("a person who opens the site is told in words, with the very same status and headers", async () => {
  const good = token();
  const refusals: [string, string, object?][] = [
    ["no cookie", ""],
    ["two cookies", `__session=${good}; __session=${good}`],
    ["a bad signature", `__session=${token({}, {}, pair().privateKey)}`],
    ["over", `__session=${token({ exp: 1 })}`],
    ["not set up", `__session=${good}`, { CLERK_JWT_KEY: "" }],
  ];
  for (const [why, cookie, broken] of refusals) {
    Object.assign(process.env, settings, broken);
    const data = proxy(ask("/", {}, cookie))!;
    const page = proxy(ask("/?demo=1", { headers: { accept: "text/html,*/*" } }, cookie))!;
    assert.equal(page.status, data.status, why);
    const { "content-type": type, "content-security-policy": policy, ...rest } = Object.fromEntries(page.headers);
    const { "content-type": json, ...same } = Object.fromEntries(data.headers);
    assert.deepEqual(rest, same, why);
    assert.deepEqual([type, json, policy], [
      "text/html; charset=utf-8", "application/json", "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'",
    ], why);
    const html = await page.text();
    assert.match(html, data.status === 401 ? /<h1>Sign in to use Stack Finder<\/h1><p>This is a private tool\.<\/p>/ : /<h1>Stack Finder is not available right now<\/h1>/, why);
    // The one way on, and only where signing in helps.
    const onward = ['<meta http-equiv="refresh" content="0;url=/sign-in?demo=1">', '<p><a href="/sign-in?demo=1">Sign in</a></p>'];
    assert.deepEqual(onward.map((part) => html.includes(part)), onward.map(() => data.status === 401), why);
    const others = onward.reduce((left, part) => left.replace(part, ""), html);
    assert.doesNotMatch(others, /<script|<link|src=|href=|http-equiv|sign-in|<button|user_a|sess_a/, why);
    for (const path of ["/api", "/api/session", "/api/nothing"]) {
      const called = proxy(ask(path, { headers: { accept: "text/html" } }, cookie))!;
      assert.equal(called.headers.get("content-type"), "application/json", `${why} ${path}`);
    }
  }
  assert.equal(seen.length, 0);
});

test("only the sign-in page opens without a sign-in, and only to be read", async () => {
  for (const method of ["GET", "HEAD"])
    for (const path of ["/sign-in", "/sign-in?run=a", "/sign-in?__clerk_db_jwt=x"]) {
      const response = proxy(ask(path, { method }, ""));
      assert.equal(response.headers.get("x-middleware-next"), "1", path);
      assert.equal(response.headers.get("cache-control"), "no-store", path);
    }
  for (const path of [
    "/sign-in/", "/sign-in/x", "/sign-inx", "/sign-in.rsc", "//sign-in", "/x/sign-in", "/Sign-in",
    "/sign%2din", "/%73ign-in", "/sign-in%2F", "/sign-in%3F", "/api/sign-in", "/",
  ])
    assert.notEqual(proxy(ask(path, {}, "")).headers.get("x-middleware-next"), "1", path);
  for (const method of ["POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
    assert.equal(proxy(ask("/sign-in", { method }, ""))!.status, 401, method);
});

test("the way to the sign-in page keeps a run or the demo, and nothing else", async () => {
  const onward = async (path: string) => {
    const html = await proxy(ask(path, { headers: { accept: "text/html" } }, ""))!.text();
    return [html.match(/url=([^"]*)"/)![1], html.match(/href="([^"]*)"/)![1]];
  };
  for (const [from, to] of [
    ["/", "/sign-in"], ["/?run=a_B-9", "/sign-in?run=a_B-9"], ["/?demo=1&x=2", "/sign-in?demo=1"],
    ["/?run=%22%3E%3Cscript%3E", "/sign-in"], ["/?demo=2&next=https://evil.test", "/sign-in"],
  ])
    assert.deepEqual(await onward(from), [to, to], from);
});
