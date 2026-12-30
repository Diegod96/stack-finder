// Runs offline. The "API" is a server in this process.
import assert from "node:assert/strict";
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

const APP = "http://localhost:40000";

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
};
beforeEach(() => {
  seen = [];
  answer = ok;
  delete process.env.API_INTERNAL_TOKEN;
  Object.assign(process.env, settings);
});

const KEY = "0b0e7a52-6f0f-4c55-9d53-2f6a8f1f7a11"; // for a start, as crypto.randomUUID() makes them
type Init = RequestInit & { duplex?: "half" };
function ask(path: string, { headers, ...init }: Init = {}) {
  const post: HeadersInit = init.method === "POST" ? { origin: APP, "content-type": "application/json" } : {};
  const start = path === "/api/runs" && { "idempotency-key": KEY };
  return new Request(APP + path, { ...init, headers: { ...post, ...start, ...(headers as object) } });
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
  "/api/reports", "/api/projects/p1",
  "/api/categories", "/api/products?category=database", "/api/sizes", "/api/sizes?project_id=p1&category=database",
  "/api/runs/0f3a", "/api/reports/demo", "/api/reports/sample", "/api/reports/a_B-9",
];
const POSTS = ["/api/projects", "/api/runs", "/api/decide"];

test("every listed call goes on with our own credentials and none of the caller's", async () => {
  const forged = {
    authorization: "Bearer mine", cookie: "__session=mine", "x-stack-user-token": "mine", "x-stack-owner": "mine",
    "x-forwarded-host": "evil.test", "x-other": "mine", "accept-encoding": "br",
  };
  for (const path of [...GETS, ...POSTS]) {
    seen = [];
    const method = POSTS.includes(path) ? "POST" : "GET";
    const body = method === "POST" ? '{"é":1}' : undefined;
    const make = () => ask(path, { method, body, headers: forged });
    assert.equal(proxy(make()).headers.get("x-middleware-next"), "1", path);
    const response = await call(make());
    assert.equal(response.status, 200, path);
    assert.deepEqual(Object.fromEntries(response.headers), {
      "cache-control": "no-store",
      "content-type": "application/json",
    });
    assert.deepEqual(await response.json(), { ok: 1 });
    assert.equal(seen.length, 1);
    const [{ headers, ...rest }] = seen;
    assert.deepEqual(rest, { method, url: path, body: body ?? "" });
    assert.equal(headers.authorization, "Bearer service-canary");
    assert.equal(headers["x-stack-user-token"], undefined);
    assert.equal(headers.origin, method === "POST" ? APP : undefined);
    assert.equal(headers["content-type"], method === "POST" ? "application/json" : undefined);
    assert.equal(headers.cookie, undefined);
    assert.doesNotMatch(JSON.stringify(headers), /mine|evil/);
  }
});

test("what another site's page asks for by itself is refused. A page that is opened from there is not", async () => {
  const from = (site: string, dest: string, more: Init = {}) => (path: string) => () =>
    ask(path, { ...more, headers: { "sec-fetch-site": site, "sec-fetch-dest": dest } });
  const post = { method: "POST", body: "{}" };
  for (const site of ["cross-site", "same-site"]) {
    for (const dest of ["image", "empty", "iframe", "script"]) {
      await bothRefuse(from(site, dest)("/api/reports/demo"), 403, `${site} ${dest}`);
      await refused(proxy(from(site, dest)("/")()), 403, `${site} ${dest}`);
    }
    for (const path of POSTS) for (const dest of ["document", "empty"]) await bothRefuse(from(site, dest, post)(path), 403, path);
    await refused(proxy(from(site, "document", { method: "POST" })("/")()), 403);
    assert.equal(proxy(from(site, "document")("/?run=a")()).headers.get("x-middleware-next"), "1");
  }
  for (const [site, dest] of [["same-origin", "empty"], ["none", "document"]] as const) {
    assert.equal(proxy(from(site, dest)("/")()).headers.get("x-middleware-next"), "1");
    assert.equal((await call(from(site, dest)("/api/reports/demo")())).status, 200);
  }
  assert.equal((await call(from("same-origin", "empty", post)("/api/runs")())).status, 200);
});

test("when to try again is passed on, if it is a number of seconds", async () => {
  for (const [said, passed] of [["30", "30"], ["soon", null], ["Wed, 21 Oct 2026 07:28:00 GMT", null], ["1".repeat(7), null]]) {
    answer = (r) => r.writeHead(503, { "content-type": "application/json", "retry-after": said! }).end("{}");
    assert.equal((await call(ask("/api/categories"))).headers.get("retry-after"), passed);
  }
});

test("that there is no capacity is passed on, and only that word", async () => {
  for (const [said, passed] of [[{ "x-no-capacity": "canary" }, "1"], [{ "x-other": "1" }, null]] as const) {
    answer = (r) => r.writeHead(503, { "content-type": "application/json", ...said }).end('{"detail":"No"}');
    const response = await call(ask("/api/categories"));
    assert.deepEqual([response.headers.get("x-no-capacity"), response.headers.get("x-other")], [passed, null]);
  }
});

test("any other method or address does not exist", async () => {
  const paths = [...GETS, ...POSTS].map((p) => p.split("?")[0]);
  for (const path of new Set(paths))
    for (const method of ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]) {
      const listed = GETS.some((p) => p.split("?")[0] === path) ? "GET" : "POST";
      const both = path === "/api/runs" ? "POST" : listed;
      if (method !== both) await bothRefuse(() => ask(path, { method }), 404, `${method} ${path}`);
    }
  for (const path of [
    "/api", "/api/", "/api/session", "/api/health", "/api/run-preflight", "/api/unfinished-runs", "/api/openapi.json", "/api/runs/", "/api/runs/a/",
    "/api/runs/a/b", "/api//runs/a", "/api/runs/a/progress-grant", "/api/runs/%61", "/api/runs/a%2Fb",
    "/api/runs/%2e%2e%2fhealth", "/api/runs/a.b", "/api/runs/a;b", "/api/runs/a%00", "/api/runs/%zz",
    "/api/reports/é", "/api/reports/" + "a".repeat(129), "/api/Sizes",
  ]) {
    await bothRefuse(() => ask(path), 404, path);
  }
  await refused(await call(ask("/%61pi/health")), 404);
});

test("nothing opens while a setting is missing or wrong", async () => {
  const wrong: Record<string, string[]> = {
    API_URL: ["", "api", "http://api.test", settings.API_URL + "/", "https://u:p@api.test"],
    API_TOKEN: [""],
    APP_ORIGIN: ["", "*", "http://app.test", APP + "/"],
    API_INTERNAL_TOKEN: [settings.API_TOKEN],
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
  assert.equal(seen.length, 0);

  assert.equal((await call(start([KEY])())).status, 200);
  assert.equal(seen[0].headers["idempotency-key"], KEY);
  for (const path of ["/api/projects", "/api/decide", "/api/runs/a", "/api/categories"]) {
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

test("a page opens for whoever asks, and all but the page's own files and icon goes through the gate", () => {
  const covered = (url: string) => matches({ config, nextConfig: {}, url });
  for (const path of ["/", "/?run=a", "/no/such/page", "/api/sizes", "/logos/neon.png", "/_next/image", "/_next/data/x.json",
    "/_next/staticx", "/favicon.icox", "/x/favicon.ico", "/x/_next/static/a.js"])
    assert.equal(covered(path), true, path);
  for (const path of ["/_next/static/chunks/a.js", "/favicon.ico"]) assert.equal(covered(path), false, path);
  const page = proxy(ask("/?run=a"));
  assert.equal(page.headers.get("x-middleware-next"), "1");
  assert.equal(page.headers.get("cache-control"), "no-store");
  assert.equal(page.headers.get("content-security-policy"), "frame-ancestors 'none'");
  assert.equal(page.headers.get("x-content-type-options"), "nosniff");
  assert.equal(page.headers.get("referrer-policy"), "same-origin");
  assert.equal(page.headers.get("set-cookie"), null);
  process.env.API_TOKEN = "";
  const refused = proxy(ask("/", { headers: { accept: "text/html" } }));
  assert.match(refused.headers.get("content-security-policy")!, /frame-ancestors 'none'/);
});

test("nothing is written to the log", async (t) => {
  const spies = (["log", "warn", "error", "info", "debug"] as const).map((name) => t.mock.method(console, name, () => {}));
  answer = (r) => void r.destroy();
  await call(ask("/api/runs/a"));
  process.env.API_URL = "nonsense";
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

  async function raw(target: string, chunks?: string[], more = "") {
    seen = [];
    const socket = connect(port, "127.0.0.1");
    const post = `origin: ${APP}\r\ncontent-type: application/json\r\ntransfer-encoding: chunked\r\n`;
    socket.write(`${chunks ? "POST" : "GET"} ${target} HTTP/1.1\r\nhost: localhost\r\nconnection: close\r\n`);
    socket.write(`${chunks ? post : ""}${more}\r\n`);
    for (const chunk of chunks ?? []) socket.write(`${chunk.length.toString(16)}\r\n${chunk}\r\n`);
    if (chunks) socket.write("0\r\n\r\n");
    const [head] = Buffer.concat(await socket.toArray()).toString().split("\r\n\r\n");
    const sent = seen.map((s) => `${s.method} ${s.url}`);
    return { status: Number(head.split(" ")[1]), to: /^location: (.*)$/im.exec(head)?.[1], sent };
  }

  const query = (start: string, size: number, fill = "b") => "/api/sizes?" + start + fill.repeat(size - start.length);
  for (const start of ["a=", "a=%41", "a=%41%42%43"]) {
    const good = await raw(query(start, 8192));
    assert.deepEqual([good.status, good.sent.length], [200, 1], start);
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
      assert.deepEqual(await raw(target), { status, to: undefined, sent: [] }, target.slice(0, 60));

  // Next works these out by itself. What is left must be listed and is all that is sent.
  for (const target of ["/api/x/../runs/a", "/api/x/%2e%2E/runs/a", "/api/./runs/a", "/../../api/runs/a",
    "/_next/static/../../api/runs/a", "/_next/static/%2e%2e/%2e%2e/api/runs/a"]) {
    assert.deepEqual(await raw(target), { status: 200, to: undefined, sent: ["GET /api/runs/a"] }, target);
  }
  // It answers these with a redirect before proxy.ts runs. Nothing is sent on, and the new address is checked.
  for (const [target, to, status] of [
    ["//api/runs/a", "/api/runs/a", 200], ["/api//runs/a", "/api/runs/a", 200], ["/api\\runs\\a", "/api/runs/a", 200],
    ["/api/x/..//runs/a", "/api/runs/a", 200], ["//api//health", "/api/health", 404], ["//evil.test/a", "/evil.test/a", 404],
  ] as const) {
    assert.deepEqual(await raw(target), { status: 308, to, sent: [] }, target);
    assert.deepEqual(await raw(to), { status, to: undefined, sent: status === 200 ? [`GET ${to}`] : [] }, to);
  }

  // Next keeps only the start of a large body. Cut anywhere, this one is still JSON, so it must not be let through.
  for (const step of [1000, 65_536, 1_000_000])
    for (const size of [MOST_BODY, MOST_BODY + 1, 262_144, 262_145, 1_000_000]) {
      const body = "{}".padEnd(size);
      const chunks = Array.from({ length: Math.ceil(size / step) }, (_, i) => body.slice(i * step, (i + 1) * step));
      const { status, sent } = await raw("/api/decide?canary", chunks);
      const fits = size === MOST_BODY;
      assert.deepEqual([status, sent.length], fits ? [200, 1] : [413, 0], `${size} by ${step}`);
      if (fits) assert.equal(seen[0].body, body);
    }
  for (const [keys, status] of [[[], 400], [[KEY, KEY], 400], [[KEY.toUpperCase()], 400], [[KEY], 200]] as const) {
    const more = keys.map((key) => `idempotency-key: ${key}\r\n`).join("");
    const { sent, ...said } = await raw("/api/runs", ["{}"], more);
    assert.deepEqual([said.status, sent.length], [status, status === 200 ? 1 : 0], more);
  }
  assert.deepEqual(await raw("/"), { status: 200, to: undefined, sent: [] }); // the page, with nothing asked for
  assert.ok(!log.includes(KEY));
  assert.match(log, /A request body was too large/);
  assert.doesNotMatch(log, /canary/);
});

test("a person who opens the site is told in words, with the very same status and headers", async () => {
  const frame = { "sec-fetch-site": "cross-site", "sec-fetch-dest": "iframe" };
  for (const [status, headers, broken] of [[503, {}, { API_URL: "" }], [403, frame, {}]] as const) {
    Object.assign(process.env, settings, broken);
    const data = proxy(ask("/", { headers }));
    const page = proxy(ask("/?demo=1", { headers: { ...headers, accept: "text/html,*/*" } }));
    assert.deepEqual([page.status, data.status], [status, status]);
    const { "content-type": type, "content-security-policy": policy, ...rest } = Object.fromEntries(page.headers);
    const { "content-type": json, ...same } = Object.fromEntries(data.headers);
    assert.deepEqual(rest, same);
    assert.deepEqual([type, json, policy], [
      "text/html; charset=utf-8", "application/json", "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'",
    ]);
    const html = await page.text();
    assert.match(html, /<h1>Stack Finder is not available right now<\/h1>/);
    assert.doesNotMatch(html, /<script|<link|src=|href=|http-equiv|<button/);
    for (const path of ["/api", "/api/nothing", "/api/sizes"]) {
      const called = proxy(ask(path, { headers: { ...headers, accept: "text/html" } }));
      assert.equal(called.headers.get("content-type"), "application/json", path);
    }
  }
  assert.equal(seen.length, 0);
});
