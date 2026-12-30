// node --test cloud/test/worker.test.mjs
import assert from "node:assert/strict";
import { createHash, generateKeyPairSync } from "node:crypto";
import { chmodSync, existsSync, mkdtempSync, readFileSync, rmSync, statSync } from "node:fs";
import { spawnSync } from "node:child_process";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { register } from "node:module";
import { request as httpRequest } from "node:http";
import { beforeEach, mock, test } from "node:test";
import { create } from "../src/worker.js";
import { approvals, DurableObject, listen, offline, settings, token, WorkerEntrypoint } from "./harness.mjs";

const RUN = "0f8fad5bd9cb469fa16570867728950e";
const KEY = "3b241101-e2bb-4255-8caf-4136c566a962";
const GETS = [
  "/api/session",
  "/api/sizes",
  "/api/sizes?project_id=p1&category=databases",
  "/api/categories",
  "/api/products?category=email",
  `/api/runs/${RUN}`,
  `/api/reports/${RUN}`,
  "/api/reports/demo",
  "/api/reports/sample",
];
const POSTS = ["/api/projects", "/api/runs", "/api/decide"];
const START = Date.parse("2026-12-28T12:00:00Z");
const said = mock.method(console, "error", () => {});
const logged = mock.method(console, "log", () => {});

beforeEach(() => {
  mock.timers.reset();
  mock.timers.enable({ apis: ["Date"], now: START });
  globalThis.scheduler = { wait: async () => {} };
  said.mock.resetCalls();
  logged.mock.resetCalls();
});

function call(path, { method = "GET", headers = {}, body, ...rest } = {}) {
  const all = { authorization: "Bearer from-next", "x-stack-user-token": token() };
  if (method === "POST") {
    Object.assign(all, { origin: settings.APP_ORIGIN, "content-type": "application/json" });
    body ??= "{}";
    if (path === "/api/runs") all["idempotency-key"] = crypto.randomUUID();
  }
  for (const [name, value] of Object.entries({ ...all, ...headers })) {
    if (value === undefined) delete all[name];
    else all[name] = value;
  }
  return new Request(`https://worker.test${path}`, { method, headers: all, body, ...rest });
}
const post = (path, options) => call(path, { method: "POST", ...options });

async function refused(response, status) {
  assert.equal(response.status, status);
  assert.equal(response.headers.get("cache-control"), "no-store");
  assert.deepEqual(Object.keys(await response.json()), ["detail"]);
}
// The page stops asking after this one. After any other 503 it may ask again.
async function noCapacity(response) {
  assert.equal(response.headers.get("x-no-capacity"), "1");
  await refused(response, 503);
}
// Not one thing was asked of either container, and no alarm or counter was left behind.
function asleep(world) {
  for (const place of [world.api, world.reader]) {
    assert.deepEqual([place.events, place.sent, place.alarmAt], [[], [], null]);
    assert.equal(place.inspections, 0);
    assert.equal(place.data.size, 0);
  }
}
async function warm(options) {
  const world = offline(options);
  await world.prepare();
  return world;
}
const MINUTE = 60_000;
const lease = (world, name = "api") => world.api.data.get("capacity")?.leases[name];
// When the next look at the runs is due. The one alarm must be for that, or for a container that must
// stop, whichever is first.
function lookAt(world) {
  const at = world.api.data.get("looking")?.at ?? null;
  const stops = ["api", "reader"].map((name) => lease(world, name)).filter((one) => one?.open);
  const times = [...(at === null ? [] : [at]), ...stops.map(({ until }) => until - MINUTE)];
  assert.equal(world.api.alarmAt, times.length ? Math.min(...times) : null);
  return at;
}
const atWork = (place) => place.sent.map((r) => new URL(r.url).pathname).filter((p) => !p.endsWith("/health"));

// --- What gets in, and what goes on to the API

for (const [method, paths] of [["GET", GETS], ["POST", POSTS]]) {
  for (const path of paths) {
    test(`${method} ${path} goes on with only our own proof and the person's`, async () => {
      const world = await warm();
      const dirty = {
        cookie: "__session=canary",
        "x-stack-owner": "canary",
        "x-forwarded-for": "canary",
        "x-stack-reservation": `new:${"c".repeat(32)}:${"c".repeat(64)}`,
        "accept-encoding": "canary",
      };
      const body = method === "POST" ? '{ "a": "é" }' : undefined;
      const person = token();
      const response = await world.fetch(
        call(path, { method, body, headers: { ...dirty, "x-stack-user-token": person, "idempotency-key": KEY } }),
      );
      assert.equal(response.status, path === "/api/runs" ? 202 : 200);
      assert.equal(response.headers.get("cache-control"), "no-store");
      const [health, ...others] = world.api.sent;
      const sent = others.at(-1);
      const starts = path === "/api/runs";
      assert.equal(others.length, starts ? 2 : 1);
      const key = starts && { "idempotency-key": KEY };
      assert.deepEqual(Object.fromEntries(health.headers), { authorization: "Bearer from-worker" });
      assert.equal(sent.method, method);
      assert.equal(sent.url, `http://api${path}`);
      const expected = {
        authorization: "Bearer from-worker",
        "x-stack-user-token": person,
        ...(method === "POST" && { origin: settings.APP_ORIGIN, "content-type": "application/json" }),
        ...key,
      };
      const digest = createHash("sha256").update(body ?? "").digest("hex");
      const reservation = starts && { "x-stack-reservation": `new:${world.owner}:${digest}` };
      assert.deepEqual(Object.fromEntries(sent.headers), { ...expected, ...reservation });
      assert.equal(await sent.text(), body ?? "");
      if (starts) {
        const [asked] = others;
        assert.deepEqual([asked.method, asked.url], ["POST", "http://api/api/run-preflight"]);
        assert.deepEqual(Object.fromEntries(asked.headers), expected);
        assert.equal(await asked.text(), body);
      }
      assert.equal(world.api.starts.length, 1);
      assert.equal(world.reader.starts.length, 0);
    });
  }
}

test("every other method and address is 404 and wakes nothing", async () => {
  const world = offline();
  const wrong = [
    ...GETS.flatMap((path) => ["POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"].map((m) => [m, path])),
    ...POSTS.flatMap((path) => ["GET", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"].map((m) => [m, path])),
    ...[
      "/",
      "/api",
      "/api/",
      "/api/health",
      "/api/unfinished-runs",
      "/api/run-preflight",
      "/api/prices",
      "/api/runs/",
      `/api/runs/${RUN}/`,
      `/api/runs/${RUN}/progress-grant`,
      "/api/runs/a%2Fb",
      "/api/runs/a%00",
      "/api/runs/..%2fhealth",
      "/api/runs/a.b",
      `/api/runs/${"a".repeat(129)}`,
      "/api/reports/x/../../health",
      "/api//sizes",
      "/API/sizes",
      "/api/sizes%0a",
      "/v2/scrape",
      "/docs",
      "/openapi.json",
    ].map((path) => ["GET", path]),
    ["constructor", "/api/sizes"],
    ["POST", "/api/health"],
    ["POST", "/api/run-preflight"],
    ["POST", "/api/run-preflight/"],
    ["POST", "/api/runs/run-preflight"],
    ["POST", "/api/session"],
  ];
  for (const [method, path] of wrong) {
    // HEAD has no body to look at.
    const response = await world.fetch(call(path, { method, body: undefined }));
    assert.equal(response.status, 404, `${method} ${path}`);
    assert.equal(response.headers.get("cache-control"), "no-store");
  }
  asleep(world);
});

test("without this service's own proof it is 401, whoever asks", async () => {
  const world = offline();
  for (const authorization of [
    undefined,
    "",
    "from-next",
    "Bearer ",
    "Bearer from-nexT",
    "Bearer from-worker", // the next hop's
    "Bearer from-next, Bearer from-next",
  ]) {
    for (const path of ["/api/sizes", "/api/health", "/nothing"]) {
      await refused(await world.fetch(call(path, { headers: { authorization } })), 401);
    }
  }
  asleep(world);
});

test("a token that is forged, spoiled, old or of another kind is 401 and wakes nothing", async () => {
  const world = offline();
  const other = generateKeyPairSync("rsa", { modulusLength: 2048 }).privateKey;
  const now = START / 1000;
  const good = token();
  const [head, body, signature] = good.split(".");
  const none = Buffer.from('{"alg":"none","typ":"JWT"}').toString("base64url");
  const bad = {
    missing: undefined,
    empty: "",
    garbage: "a.b.c",
    "two at once": `${good}, ${good}`,
    "too long": `${good}${"a".repeat(8192)}`,
    "no signature": `${head}.${body}.`,
    "alg none": `${none}.${body}.${signature}`,
    HS256: token({}, { alg: "HS256" }),
    "another key": token({}, {}, other),
    "changed claims": `${head}.${token({ sub: "user_b" }).split(".")[1]}.${signature}`,
    "no typ": token({}, { typ: undefined }),
    "an access token": token({}, { typ: "at+jwt" }),
    "no cat": token({}, { cat: undefined }),
    "another cat": token({}, { cat: "cl_B7d4PD222AAA" }),
    "cat in other letters": token({}, { cat: "cl_b7d4pd111aaa" }),
    "cat as a list": token({}, { cat: ["cl_B7d4PD111AAA"] }),
    "cat as a claim": token({ cat: "cl_B7d4PD111AAA" }, { cat: undefined }),
    "cat added after signing": [head, ...token({}, { cat: undefined }).split(".").slice(1)].join("."),
    "an older version": token({ v: 1 }),
    "no version": token({ v: undefined }),
    "a header to obey": token({}, { crit: ["exp"] }),
    issuer: token({ iss: "https://other.test.invalid" }),
    audience: token({ aud: "other" }),
    "no audience": token({ aud: undefined }),
    "a list of one audience": token({ aud: ["stack-finder"] }),
    "several audiences": token({ aud: ["stack-finder", "other"] }),
    azp: token({ azp: "http://localhost:44434" }),
    "no azp": token({ azp: undefined }),
    "no sub": token({ sub: undefined }),
    "a machine": token({ sub: "mch_a" }),
    "a list for a sub": token({ sub: ["user_a"] }),
    "only the start of a sub": token({ sub: "user_" }),
    "a sub beyond ASCII": token({ sub: "user_é" }),
    "a sid beyond ASCII": token({ sid: "sess_é" }),
    "a sid of another kind": token({ sid: "user_a" }),
    "no sid": token({ sid: undefined }),
    "empty sid": token({ sid: "" }),
    "another kind": token({ token_type: "access_token" }),
    "another use": token({ token_use: "m2m" }),
    pending: token({ sts: "pending" }),
    "sts null": token({ sts: null }),
    expired: token({ exp: now }),
    "no exp": token({ exp: undefined }),
    "exp as text": token({ exp: String(now + 60) }),
    "not yet": token({ nbf: now + 1 }),
    "no nbf": token({ nbf: undefined }),
    "from the future": token({ iat: now + 1 }),
    "no iat": token({ iat: undefined }),
  };
  for (const [why, person] of Object.entries(bad)) {
    const response = await world.fetch(call("/api/sizes", { headers: { "x-stack-user-token": person } }));
    assert.equal(response.status, 401, why);
    await refused(response, 401);
  }
  const cookieOnly = { "x-stack-user-token": undefined, cookie: `__session=${good}` };
  await refused(await world.fetch(call("/api/sizes", { headers: cookieOnly })), 401);
  asleep(world);

  await world.prepare();
  const active = { "x-stack-user-token": token({ sts: "active" }) };
  assert.equal((await world.fetch(call("/api/sizes", { headers: active }))).status, 200);
  mock.timers.setTime(START + 59_999);
  assert.equal((await world.fetch(call("/api/sizes", { headers: { "x-stack-user-token": good } }))).status, 200);
  mock.timers.setTime(START + 60_000);
  await refused(await world.fetch(call("/api/sizes", { headers: { "x-stack-user-token": good } })), 401);
});

test("a write from any other origin is 403", async () => {
  const world = offline();
  for (const origin of [
    undefined,
    "null",
    "http://localhost",
    "https://localhost:44433",
    "http://localhost:44434",
    "http://localhost:44433/",
    "http://127.0.0.1:44433",
    "http://localhost:44433.evil.test",
  ]) {
    for (const path of POSTS) await refused(await world.fetch(post(path, { headers: { origin } })), 403);
  }
  asleep(world);
});

test("compressed, mistyped or broken input is refused before anything wakes", async () => {
  const world = offline();
  for (const encoding of ["gzip", "br", "identity"]) {
    await refused(await world.fetch(post("/api/decide", { headers: { "content-encoding": encoding } })), 415);
  }
  for (const type of [undefined, "text/plain", "application/x-www-form-urlencoded", "application/json; charset=utf-16"]) {
    const bytes = new TextEncoder().encode("{}"); // text would get a type of its own
    const response = await world.fetch(post("/api/decide", { body: bytes, headers: { "content-type": type } }));
    await refused(response, 415);
  }
  for (const body of ["", "{", '{"a":1}{', "a=1", new Uint8Array([0x22, 0xff, 0x22])]) {
    await refused(await world.fetch(post("/api/decide", { body })), 422);
  }
  await refused(await world.fetch(call("/api/sizes?category=%ff")), 400);
  asleep(world);
});

test("the limits on a body and a query are exact, with or without a length", async () => {
  const world = offline();
  const text = (size) => `"${"a".repeat(size - 2)}"`;
  const stream = (size) => {
    const bytes = new TextEncoder().encode(text(size));
    let at = 0;
    return {
      duplex: "half",
      body: new ReadableStream({
        pull(to) {
          if (at >= size) return to.close();
          to.enqueue(bytes.subarray(at, (at += 1000)));
        },
      }),
    };
  };
  for (const path of POSTS) {
    await refused(await world.fetch(post(path, { body: text(131_073) })), 413);
    await refused(await world.fetch(post(path, stream(131_073))), 413);
    // A length that lies does not help.
    await refused(await world.fetch(post(path, { ...stream(131_073), headers: { "content-length": "2" } })), 413);
  }
  await refused(await world.fetch(call(`/api/sizes?${"a".repeat(8193)}`)), 413);
  asleep(world);

  let pulled = 0;
  const endless = new ReadableStream({
    pull(to) {
      pulled += 1;
      to.enqueue(new Uint8Array(65_536));
    },
  });
  await refused(await world.fetch(post("/api/runs", { duplex: "half", body: endless })), 413);
  assert.ok(pulled < 6, "it stops reading");
  asleep(world);

  await world.prepare();
  assert.equal((await world.fetch(post("/api/projects", { body: text(131_072) }))).status, 200);
  assert.equal((await world.fetch(post("/api/projects", stream(131_072)))).status, 200);
  assert.equal((await world.api.sent.at(-1).arrayBuffer()).byteLength, 131_072);
  assert.equal((await world.fetch(call(`/api/sizes?${"a".repeat(8192)}`))).status, 200);
});

test("the object checks a call again, so an older Worker cannot wake it", async () => {
  const world = offline();
  const direct = world.env.API.getByName("one");
  await refused(await direct.fetch(call("/api/sizes")), 401); // as the last version sent it
  const ours = { authorization: "Bearer from-worker" };
  await refused(await direct.fetch(call("/api/sizes", { headers: { ...ours, "x-stack-user-token": "" } })), 401);
  await refused(await direct.fetch(call("/api/unfinished-runs", { headers: ours })), 404);
  await refused(await direct.fetch(post("/api/run-preflight", { headers: ours })), 404);
  await refused(await direct.fetch(post("/api/runs", { headers: { ...ours, "idempotency-key": undefined } })), 400);
  await refused(await direct.fetch(post("/api/runs", { headers: { ...ours, origin: "null" } })), 403);
  asleep(world);
});

test("only JSON comes back, and a redirect is never followed", async () => {
  const world = await warm();
  const canary = { "set-cookie": "canary=1", location: "http://canary.test/", server: "canary" };
  world.reply = () => Response.json({ detail: "No such run" }, { status: 404, headers: canary });
  const missing = await world.fetch(call(`/api/runs/${RUN}`));
  assert.deepEqual(Object.fromEntries(missing.headers), {
    "cache-control": "no-store",
    "content-type": "application/json",
  });
  await refused(missing, 404);
  world.reply = () => Response.json({ detail: "Your sign-in could not be checked" }, { status: 503, headers: { ...canary, "x-no-capacity": "1" } });
  const unsure = await world.fetch(call(`/api/runs/${RUN}`));
  assert.equal(unsure.headers.get("x-no-capacity"), null); // only the Worker can say that
  assert.doesNotMatch(JSON.stringify([...unsure.headers]), /canary/);
  await refused(unsure, 503);
  for (const reply of [
    () => new Response(null, { status: 307, headers: canary }),
    () => new Response("canary", { status: 500 }),
    () => Response.json({ detail: "canary" }, { status: 500 }),
    () => new Response("<p>canary", { headers: { "content-type": "text/html" } }),
  ]) {
    world.reply = reply;
    const response = await world.fetch(call("/api/sizes"));
    assert.doesNotMatch(await response.clone().text(), /canary/);
    await refused(response, 502);
  }
  assert.ok(world.api.sent.every((request) => request.redirect === "manual"));
});

test("over real HTTP, a body sent in pieces has the same limit", async () => {
  const world = offline();
  const server = await listen(world);
  const send = (pieces) =>
    new Promise((done, fail) => {
      const { headers } = post("/api/decide");
      const outgoing = httpRequest(`${server.url}/api/decide`, {
        method: "POST",
        agent: false,
        headers: { ...Object.fromEntries(headers), "transfer-encoding": "chunked" },
      });
      outgoing.on("response", (response) => done(response.resume().statusCode)).on("error", fail);
      for (const piece of pieces) outgoing.write(piece);
      outgoing.end();
    });
  try {
    assert.equal(await send(['"', ..."a".repeat(140).split("").map((a) => a.repeat(1000)), '"']), 413);
    asleep(world);
    assert.equal(await send(["{", "}"]), 503);
    asleep(world);
    await world.prepare();
    assert.equal(await send(["{", "}"]), 200);
  } finally {
    server.close();
  }
});

// --- Shut

const shut = {
  "index.js, which is what Cloudflare runs": async () => {
    const source = `export const DurableObject = globalThis.standIns.DurableObject;
      export const WorkerEntrypoint = globalThis.standIns.WorkerEntrypoint;`;
    globalThis.standIns = { DurableObject, WorkerEntrypoint };
    const hook = `export const resolve = (name, context, next) => name === "cloudflare:workers"
      ? { url: ${JSON.stringify(`data:text/javascript,${encodeURIComponent(source)}`)}, shortCircuit: true }
      : next(name, context);`;
    register(`data:text/javascript,${encodeURIComponent(hook)}`);
    const real = await import("../src/index.js");
    assert.deepEqual(Object.keys(real).sort(), ["Api", "Reader", "ReaderGateway", "default"]);
    const world = offline();
    world.api.Class = real.Api;
    world.reader.Class = real.Reader;
    world.fetch = (request) => real.default.fetch(request, world.env);
    world.scheduled = () => real.default.scheduled({}, world.env);
    world.gateway = (request) => new real.ReaderGateway({}, world.env).fetch(request);
    return world;
  },
  "a gate that is not open": async () => offline({ open: false }),
  "a gate opened with anything but true": async () => offline({ open: "true" }),
};
for (const [name, value] of [
  ...Object.keys(settings)
    .filter((name) => name !== "ANTHROPIC_API_KEY")
    .map((name) => [name, undefined]),
  ["API_TOKEN", " "],
  ["API_INTERNAL_TOKEN", settings.API_TOKEN],
  ["READER_TOKEN", settings.API_INTERNAL_TOKEN],
  ["CLERK_AUDIENCE", "other"],
  ["APP_ORIGIN", `${settings.APP_ORIGIN}/`],
  ["APP_ORIGIN", "*"],
  ...["", "{", "[]", "null", '"{}"', "1"].map((value) => ["DELETION_LEDGER_JSON", value]),
]) {
  shut[`${name} set to ${JSON.stringify(value)}`] = async () => offline({ env: { [name]: value } });
}

const scrape = (headers) =>
  new Request("http://reader.internal/v2/scrape", {
    method: "POST",
    body: "{}",
    headers: { authorization: "Bearer for-reader", ...headers },
  });

const OWED = { build: "build-1", at: START - 1, asked: START - 1, owed: START - 1, failures: 0 };
for (const [name, make] of Object.entries(shut)) {
  test(`the gateway calls no reader, not even an older one that checks nothing, with ${name}`, async () => {
    const world = await make();
    let calls = 0;
    const fetch = async () => (calls += 1) && Response.json({ markdown: "a page" });
    world.env.READER = { getByName: () => ({ fetch }) };
    assert.equal((await world.gateway(scrape())).status, 403);
    assert.equal(calls, 0);
  });

  test(`nothing wakes with ${name}`, async () => {
    const world = await make();
    // A run that an older version was watching, with both containers still up.
    for (const running of [false, true]) {
      for (const place of [world.api, world.reader]) {
        place.container.running = running;
        place.lose();
        place.data.set("looking", OWED);
        // Even the right build is left alone.
        place.info = { image: world.images[place.name.toLowerCase()], labels: { build: "build-1" } };
      }
      world.api.alarmAt = START - 1;
      for (const path of GETS) await noCapacity(await world.fetch(call(path)));
      for (const path of POSTS) await noCapacity(await world.fetch(post(path)));
      await refused(await world.fetch(call("/api/health", { headers: { authorization: "" } })), 503);
      const ours = { authorization: "Bearer from-worker" };
      await refused(await world.env.API.getByName("one").fetch(call("/api/sizes", { headers: ours })), 503);
      await world.scheduled();
      await assert.rejects(world.prepare());
      await assert.rejects(world.env.API.getByName("one").updatePrices());
      for (const use of ["price", "other"]) {
        assert.deepEqual(await world.env.API.getByName("one").lend(use), { status: 403 });
      }
      assert.equal((await world.gateway(scrape())).status, 403);
      assert.equal((await world.env.READER.getByName("one").fetch(scrape())).status, 403);
      assert.equal(await world.api.ring(), true); // the old alarm
      world.api.lose();
      await world.api.ring({ late: true }); // and its repeat, on a new object
      for (const place of [world.api, world.reader]) {
        assert.deepEqual([place.events, place.sent, place.execs, place.alarmAt], [[], [], [], null]);
        assert.deepEqual([...place.data], [["looking", OWED]]);
        assert.equal(place.inspections, 0);
      }
    }
  });
}

// --- Who is asking, and what they may cause

// As the contract has it: A owns p1, RUN and its report, C was removed, a stranger never joined.
const PEOPLE = { A: "user_a", B: "user_b", disabled: "user_c", stranger: "user_stranger" };
const as = (sub) => ({ "x-stack-user-token": token({ sub, sid: sub.replace("user", "sess") }) });
const ASKS = [
  ...GETS.map((path) => () => ["GET", path]),
  () => ["POST", "/api/projects", { text: "a" }],
  () => ["POST", "/api/runs", { project_id: "p1" }],
  () => ["POST", "/api/decide", { report_id: RUN }],
].map((ask) => ask());
const ask = (world, sub, [method, path, body]) =>
  world.fetch(call(path, { method, headers: as(sub), body: body && JSON.stringify(body) }));

// A stand-in with the API's rules, to see what its answers cause here. The real API gets the same
// calls in the cross-layer tests.
async function rules(request) {
  const { pathname, searchParams } = new URL(request.url);
  const claims = request.headers.get("x-stack-user-token").split(".")[1];
  const { sub } = JSON.parse(Buffer.from(claims, "base64url"));
  if (!["user_a", "user_b"].includes(sub)) return Response.json({ detail: "You are not a member" }, { status: 403 });
  const sent = request.method === "POST" ? await request.json() : {};
  const ids = [searchParams.get("project_id"), sent.project_id, sent.report_id, pathname.split("/")[3]];
  if (sub !== "user_a" && ids.some((id) => ["p1", RUN].includes(id))) {
    return Response.json({ detail: "No such thing" }, { status: 404 });
  }
  return pathname === "/api/runs" ? Response.json({ id: RUN }, { status: 202 }) : Response.json({ ok: true });
}

const cold = {
  "was never started": async () => offline(),
  "went to sleep": async () => {
    const world = await warm();
    world.api.container.running = false;
    return world;
  },
  "runs, but has not proved itself to this object": async () => {
    const world = await warm();
    world.api.lose();
    return world;
  },
  "runs an old build": async () => {
    const world = await warm();
    world.api.info.image = "old@sha256:0";
    world.api.lose();
    return world;
  },
};
const state = ({ api, reader }) =>
  structuredClone(
    [api, reader].map((p) => [p.events, p.sent.length, p.inspections, p.alarmAt, p.execs.length, [...p.data]]),
  );
for (const [why, make] of Object.entries(cold)) {
  test(`nobody's call wakes, asks, counts, plans or extends anything when the API ${why}`, async () => {
    const world = await make();
    const before = state(world);
    const calls = Object.values(PEOPLE).flatMap((sub) => ASKS.map((one) => ask(world, sub, one)));
    for (const response of await Promise.all(calls)) await noCapacity(response);
    assert.deepEqual(state(world), before);
  });
}

test("a call during a start is refused, and one whose API stops while it is counted sends nothing", async () => {
  const world = offline();
  const { API } = world;
  const early = [];
  world.API = async function (request, place) {
    early.push(await ask(world, PEOPLE.A, ["POST", "/api/runs", { project_id: "p1" }]));
    if (early.length < 3) throw new Error("not listening yet");
    return API.call(this, request, place);
  };
  await world.prepare();
  world.API = API;
  assert.equal(early.length, 3);
  for (const response of early) await noCapacity(response);
  assert.equal(world.api.data.has("today"), false);
  assert.deepEqual(atWork(world.api), []);

  const { put } = world.api.storage.kv;
  const alarmAt = world.api.alarmAt;
  mock.timers.setTime(START + 1000);
  world.api.storage.kv.put = (key, value) => {
    put(key, value);
    if (key === "today") world.api.container.running = false;
  };
  await noCapacity(await world.fetch(post("/api/runs")));
  assert.deepEqual(atWork(world.api), ["/api/run-preflight"]);
  assert.deepEqual([world.api.starts.length, world.api.alarmAt], [1, alarmAt]);
});

test("a warm API's refusals wake no reader and plan nothing", async () => {
  const world = await warm();
  world.reply = rules;
  const { preflight } = world;
  world.preflight = async function (request) {
    const answer = await rules(request.clone());
    return answer.ok ? preflight.call(this, request) : answer;
  };
  mock.timers.setTime(START + 30_000);
  await world.api.ring(); // the look that follows our own start
  const events = structuredClone(world.api.events);
  const { until } = lease(world);
  for (const one of ASKS) {
    for (const sub of [PEOPLE.stranger, PEOPLE.disabled]) await refused(await ask(world, sub, one), 403);
    const foreign = JSON.stringify(one).match(new RegExp(`p1|${RUN}`));
    const response = await ask(world, PEOPLE.B, one);
    if (foreign) await refused(response, 404);
    else assert.equal(response.status, 200);
  }
  assert.deepEqual(world.api.events, events);
  assert.equal(lookAt(world), null);
  assert.equal(world.api.data.has("looking"), false);
  assert.deepEqual([lease(world).until, world.api.data.has("today")], [until, false]);
  asleep({ api: world.reader, reader: world.reader });

  assert.equal((await ask(world, PEOPLE.A, ["POST", "/api/runs", { project_id: "p1" }])).status, 202);
  assert.equal(lookAt(world), START + 60_000);
});

// What a person can get instead of a 202 or a 4xx, without having been let in.
const unclear = {
  "the API fails before it knows the member": () => Response.json({ detail: "" }, { status: 503 }),
  "the API crashes": () => new Response("crashed", { status: 500 }),
  "the API says something else": () => Response.json({}),
  "the run works but may not go on after a restart": () => Response.json({ id: RUN, status: "running" }, { status: 200 }),
  "no answer comes": () => {
    throw new Error("the connection broke");
  },
};
// Warm, with nothing planned: the look that follows our own start is over.
async function quiet() {
  mock.timers.setTime(START);
  const world = await warm();
  mock.timers.setTime(START + 30_000);
  await world.api.ring();
  assert.equal(lookAt(world), null);
  return world;
}
const nextLook = async (world) => {
  mock.timers.setTime(lookAt(world));
  await world.api.ring();
};

for (const [why, reply] of Object.entries(unclear)) {
  const start = (world) => ask(world, PEOPLE.stranger, ["POST", "/api/runs", { project_id: "p1" }]);

  test(`when ${why}, a look follows only while the API still runs`, async () => {
    for (const lost of [false, true]) {
      const world = await quiet();
      world.reply = reply;
      await start(world);
      assert.equal(lookAt(world), START + 60_000);
      world.api.container.running = false;
      if (lost) world.api.lose();
      const before = structuredClone(world.api.events);
      await nextLook(world);
      await world.api.ring({ late: true });
      assert.deepEqual(world.api.events, before);
      assert.deepEqual([world.api.alarmAt, world.api.data.has("looking")], [null, false]);
    }
  });

  test(`when ${why}, a run that did begin is found, and from then on it may wake the API`, async () => {
    const world = await quiet();
    world.reply = reply;
    await start(world);
    world.api.lose();
    world.unfinished = [RUN];
    await nextLook(world);
    world.api.container.running = false;
    world.api.lose();
    await nextLook(world);
    assert.equal(world.api.starts.length, 2);
  });

  test(`when ${why}, a list that is not all run ids wakes nothing later`, async () => {
    for (const list of [
      [null],
      [""],
      [1],
      [{}],
      [[RUN]],
      [RUN, null],
      ["", RUN],
      ["run"],
      [` ${RUN}`],
      [`${RUN}\n`],
      [RUN.slice(1)],
      [RUN.toUpperCase()],
      ["0f8fad5b-d9cb-469f-a165-70867728950e"],
      ["0".repeat(32)], // the right length, but no uuid4
      { 0: RUN, length: 1 },
      RUN,
      null,
    ]) {
      const world = await quiet();
      world.reply = reply;
      await start(world);
      world.unfinished = list;
      await nextLook(world);
      world.api.container.running = false;
      const before = structuredClone(world.api.events);
      await nextLook(world);
      assert.deepEqual(world.api.events, before, JSON.stringify(list));
      assert.deepEqual([world.api.starts.length, world.api.alarmAt], [1, null]);
    }
  });

  test(`when ${why}, what was known about other runs does not change`, async () => {
    const world = await quiet();
    await world.fetch(post("/api/runs"));
    const known = { ...world.api.data.get("looking"), failures: 7 };
    world.api.data.set("looking", known);
    world.reply = reply;
    mock.timers.tick(10_000);
    await start(world);
    assert.deepEqual(world.api.data.get("looking"), { ...known, asked: known.asked + 10_000 });
    assert.equal(lookAt(world), known.at, "the look is not put off");

    // None are left. The look for the unclear one goes on, but no longer starts the API.
    await nextLook(world);
    assert.equal(lookAt(world), known.at + 30_000);
    world.api.container.running = false;
    await nextLook(world);
    assert.equal(world.api.starts.length, 1);
    assert.equal(world.api.alarmAt, null);
  });
}

// --- Starting, and proving which build runs

// --- The one person whose call may start the API, as PILOT_SUBJECT names them

const pilot = (env = {}) => offline({ env: { PILOT_SUBJECT: "user_a", ...env } });
/** The API does not answer until what this gives is called, and then its start goes on. */
function slowStart(world) {
  const { API } = world;
  const waits = [];
  let isUp = false;
  globalThis.scheduler = { wait: () => new Promise((done) => waits.push(done)) };
  world.API = async function (request) {
    return isUp ? API.call(this, request) : new Response("", { status: 500 });
  };
  return async () => {
    isUp = true;
    globalThis.scheduler = { wait: async () => {} };
    for (const done of waits.splice(0)) done();
    await settled();
  };
}
// The answer of a start that is under way. Anyone else gets the one without `retry-after`.
async function starting(response) {
  assert.equal(response.headers.get("retry-after"), "5");
  await noCapacity(response);
}
async function usual(response) {
  assert.equal(response.headers.get("retry-after"), null);
  await noCapacity(response);
}

test("the pilot member's call starts the API, and does not wait for it", async () => {
  for (const [method, path] of [["GET", "/api/session"], ["POST", "/api/runs"]]) {
    const world = pilot();
    const answer = slowStart(world);
    await starting(await world.fetch(call(path, { method, body: method === "POST" ? "{}" : undefined })));
    await settled();
    assert.equal(world.api.starts.length, 1);
    assert.deepEqual([atWork(world.api), spent(world), lease(world).epoch], [[], [8, 0], 1]);
    assert.ok(lookAt(world) > Date.now()); // which asks for its unfinished runs
    await starting(await world.fetch(call("/api/sizes")));
    await refused(await world.fetch(call("/api/sizes", { headers: { "x-stack-user-token": token({ sub: "user_b" }) } })), 403);
    await answer();
    assert.equal((await world.fetch(call("/api/sizes"))).status, 200);
    assert.deepEqual([world.api.starts.length, spent(world), world.reader.starts.length], [1, [8, 0], 0]);
  }
});

test("only a call that admit let in, with exactly the pilot's id, starts it", async () => {
  const asked = (claims, headers) => call("/api/sizes", { headers: { "x-stack-user-token": token(claims), ...headers } });
  const world = pilot();
  const now = START / 1000;
  await refused(await world.fetch(asked({ iss: "https://other.test.invalid" })), 401);
  await refused(await world.fetch(asked({ aud: "other" })), 401);
  await refused(await world.fetch(asked({ exp: now })), 401);
  await refused(await world.fetch(asked({}, { authorization: "Bearer from-worker" })), 401);
  await refused(await world.fetch(post("/api/runs", { headers: { origin: "null" } })), 403);
  for (const sub of ["user_b", "user_A", "user_a2", "user_"]) {
    const response = await world.fetch(asked({ sub }));
    await refused(response, sub === "user_" ? 401 : 403);
  }
  asleep(world);

  for (const setting of [undefined, "", "user_", "a", "sess_a", "user_a ", "user_a,user_b", "*"]) {
    const none = pilot({ PILOT_SUBJECT: setting });
    if (setting) await refused(await none.fetch(call("/api/sizes")), 403);
    else await usual(await none.fetch(call("/api/sizes")));
    await settled();
    asleep(none);
  }
});

test("while there is a pilot, nobody else reaches the API, awake or not", async () => {
  const stranger = () => call("/api/sizes", { headers: { "x-stack-user-token": token({ sub: "user_b" }) } });
  const world = pilot();
  await world.prepare();
  const before = [world.api.sent.length, spent(world)];
  for (const request of [stranger(), post("/api/runs", { headers: { "x-stack-user-token": token({ sub: "user_b" }) } })]) {
    const response = await world.fetch(request);
    await refused(response.clone(), 403);
    assert.deepEqual(await response.json(), { detail: "You are not a member" });
  }
  assert.deepEqual([world.api.sent.length, spent(world), world.api.data.get("today")], [...before, undefined]);
  assert.equal((await world.fetch(call("/api/sizes"))).status, 200);
  // Without the setting the API judges, as before.
  const open = await warm();
  assert.equal((await open.fetch(stranger())).status, 200);
});

test("behind a closed gate the pilot's call starts nothing", async () => {
  for (const open of [false, "true"]) {
    const world = offline({ open, env: { PILOT_SUBJECT: "user_a" } });
    await usual(await world.fetch(call("/api/sizes")));
    await settled();
    asleep(world);
  }
});

test("without time for a start the pilot gets the usual answer", async () => {
  for (const periods of [() => [], bigger(NOTHING_LEFT)]) {
    const world = pilot();
    world.periods = periods;
    await usual(await world.fetch(call("/api/sizes")));
    await settled();
    assert.deepEqual([world.api.starts.length, spent(world), world.api.alarmAt], [0, spent(world).map(() => 0), null]);
  }
});

test("ten calls at once make one start and one lease", async () => {
  const world = pilot();
  const answer = slowStart(world);
  const all = await Promise.all(Array.from({ length: 10 }, () => world.fetch(call("/api/sizes"))));
  for (const response of all) await starting(response);
  await answer();
  assert.deepEqual([events(world.api), world.api.starts.length], [["start"], 1]);
  assert.deepEqual([spent(world), lease(world).epoch, lease(world, "reader")], [[8, 0], 1, undefined]);
  assert.equal((await world.fetch(call("/api/sizes"))).status, 200);
});

test("a start of the pilot's that keeps failing adds no lease, and a new object finds the container", async () => {
  const world = pilot();
  const { API } = world;
  let answers = false;
  world.API = async function (request) {
    return answers ? API.call(this, request) : new Response("", { status: 500 });
  };
  for (let minute = 0; minute < 7; minute++) {
    at(minute);
    for (let i = 0; i < 3; i++) await starting(await world.fetch(call("/api/sizes")));
    await settled();
    world.api.lose();
  }
  assert.deepEqual([world.api.starts.length, spent(world), lease(world).epoch], [1, [8, 0], 1]);
  assert.ok(said.mock.calls.some((c) => c.arguments[0] === "could not start the API"));
  answers = true;
  await starting(await world.fetch(call("/api/sizes"))); // this object has no proof yet
  await settled();
  assert.equal((await world.fetch(call("/api/sizes"))).status, 200);
  assert.deepEqual([world.api.starts.length, events(world.api)], [1, ["start"]]);

  // One that will not start at all. Nothing is added while its time is set aside, and once that is
  // over the next try takes new time.
  at(0);
  const dead = pilot();
  const container = (await dead.api.object()).ctx.container;
  container.start = () => {
    throw new Error("no room for it");
  };
  for (let minute = 0; minute < 8; minute++) {
    at(minute);
    for (let i = 0; i < 3; i++) await starting(await dead.fetch(call("/api/sizes")));
    await settled();
    assert.deepEqual(spent(dead), [minute < 7 ? 8 : 15, 0]);
  }
});

test("a build that was refused is not started for the pilot either", async () => {
  const world = pilot();
  world.build = "build-0";
  await starting(await world.fetch(call("/api/sizes")));
  await settled();
  assert.equal(world.api.data.get("refused"), "build-1");
  await usual(await world.fetch(call("/api/sizes")));
  await settled();
  assert.equal(world.api.starts.length, 1);
});

test("our own starts that come together share one, and a lost object does not start another", async () => {
  const world = offline();
  await Promise.all(Array.from({ length: 10 }, () => world.prepare()));
  assert.deepEqual(world.api.events, ["start", "stay 120000", "stay 120000"]);
  world.api.lose();
  await world.prepare();
  assert.equal(world.api.starts.length, 1);
  // The new object asked for the proof again.
  assert.equal(world.api.sent.filter((r) => r.url === "http://api/api/health").length, 2);
});

test("the API gets what it needs, does not migrate, and is never told its own build", async () => {
  const world = await warm();
  const [{ env, entrypoint, image, labels, instance }] = world.api.starts;
  assert.deepEqual(Object.keys(env).sort(), [
    "ANTHROPIC_API_KEY",
    "API_INTERNAL_TOKEN",
    "APP_ORIGIN",
    "CLERK_AUDIENCE",
    "CLERK_ISSUER",
    "CLERK_JWT_KEY",
    "CLERK_SECRET_KEY",
    "DATABASE_URL",
    "DELETION_LEDGER",
    "DELETION_LEDGER_JSON",
    "FIRECRAWL_LOCAL_TOKEN",
    "FIRECRAWL_LOCAL_URL",
  ]);
  assert.doesNotMatch(entrypoint.join(" "), /migrate/);
  assert.ok(entrypoint.includes("--no-access-log"));
  assert.deepEqual([image, labels, instance.memoryMib], ["api@sha256:1", { build: "build-1" }, 1024]);
  assert.deepEqual(world.api.outbound, { host: "reader.internal", to: "ReaderGateway" });
});

const leftovers = {
  "another image": (place) => (place.info.image = "old@sha256:0"),
  "another label": (place) => (place.info.labels = { build: "build-0" }),
  "no label": (place) => (place.info.labels = {}),
};
for (const [why, spoil] of Object.entries(leftovers)) {
  test(`a running API with ${why} gets no request at all and is replaced once`, async () => {
    const world = await warm();
    spoil(world.api);
    world.api.lose();
    world.api.sent.length = 0;
    await Promise.all([1, 2, 3].map(() => world.prepare()));
    assert.equal((await world.fetch(call("/api/categories"))).status, 200);
    assert.deepEqual(world.api.events.filter((e) => !e.startsWith("stay")), ["start", "destroy", "start"]);
    assert.equal(world.api.sent.filter((r) => r.url.endsWith("/health")).length, 1);
  });

  test(`a running reader with ${why} gets no page and is replaced once`, async () => {
    const world = await warm();
    assert.equal((await world.gateway(scrape())).status, 200);
    spoil(world.reader);
    world.reader.lose();
    world.reader.sent.length = 0;
    assert.equal((await world.gateway(scrape())).status, 200);
    assert.deepEqual(world.reader.events.filter((e) => !e.startsWith("stay") && e !== "exec"), [
      "start",
      "destroy",
      "start",
    ]);
    assert.deepEqual(atWork(world.reader), ["/v2/scrape"]);
  });
}

const wrong = {
  "says another build": (world) => (world.build = "build-0"),
  "says no build": (world) => (world.build = undefined),
  "follows no ownership rules": (world) => (world.ownership = undefined),
  "follows other ownership rules": (world) => (world.ownership = 2),
  "has another password": (world) => (world.API = async () => Response.json({}, { status: 401 })),
  "answers the old way": (world) => (world.API = async () => new Response("ok")),
};
for (const [why, spoil] of Object.entries(wrong)) {
  test(`a new API that ${why} gets no work, and is not started again until the next release`, async () => {
    const world = offline();
    spoil(world);
    await assert.rejects(world.prepare());
    assert.equal(world.api.container.running, false);
    for (let i = 0; i < 3; i++) {
      world.api.lose();
      await refused(await world.fetch(post("/api/decide")), 503);
      await world.api.ring({ late: true });
      await assert.rejects(world.scheduled());
      await assert.rejects(world.prepare());
    }
    assert.equal(world.api.starts.length, 1);
    assert.deepEqual(atWork(world.api), []);
    assert.equal(world.api.execs.length, 0);

    const next = offline({ env: { STACK_FINDER_BUILD_ID: "build-2" } });
    next.build = "build-2";
    next.api.data = world.api.data;
    await next.prepare();
    assert.equal((await next.fetch(call("/api/sizes"))).status, 200);
  });
}

test("a start that never answers gets no work, and trying again does not start a second", async () => {
  const world = offline();
  const { API } = world;
  world.API = async () => {
    throw new Error("connection refused");
  };
  await assert.rejects(world.prepare());
  await assert.rejects(world.prepare());
  await refused(await world.fetch(call("/api/sizes")), 503);
  world.API = API;
  await world.prepare();
  assert.equal((await world.fetch(call("/api/sizes"))).status, 200);
  assert.equal(world.api.starts.length, 1);
});

test("an old API that cannot be stopped gets no work", async () => {
  const world = await warm();
  world.api.info.image = "old@sha256:0";
  world.api.lose();
  world.api.sent.length = 0;
  world.destroyFails = true;
  await assert.rejects(world.prepare());
  await refused(await world.fetch(call("/api/sizes")), 503);
  assert.deepEqual([world.api.sent.length, world.api.starts.length], [0, 1]);
});

// --- Runs and their alarm

test("only 20 runs start in a day, and the count outlives the object", async () => {
  const world = offline();
  for (let i = 0; i < 20; i++) {
    world.owner = String(i >> 1).padStart(32, "0"); // two for each member
    world.api.lose();
    await refused(await world.fetch(post("/api/runs")), 503); // not counted
    await world.prepare();
    assert.equal((await world.fetch(post("/api/runs"))).status, 202);
  }
  mock.timers.setTime(START + 30_000);
  await world.api.ring();
  world.owner = "f".repeat(32);
  await refused(await world.fetch(post("/api/runs")), 429);
  assert.equal(lookAt(world), null, "a refused run plans nothing");
  // The container's time ends first. A new day has new runs, but none may wake it.
  while (world.api.alarmAt !== null) {
    mock.timers.setTime(world.api.alarmAt);
    await world.api.ring();
  }
  mock.timers.setTime(Date.parse("2026-12-29T00:00:00Z"));
  await noCapacity(await world.fetch(post("/api/runs")));
  await world.prepare();
  assert.equal((await world.fetch(post("/api/runs"))).status, 202);
});

test("a run is watched until it ends, also when the object and the container were lost", async () => {
  const world = await warm();
  await world.fetch(post("/api/runs"));
  world.unfinished = [RUN];
  assert.equal(world.api.alarmAt, START + 30_000);
  assert.equal(await world.api.ring(), false, "not before its time");
  mock.timers.setTime(START + 30_000);
  world.api.lose();
  assert.equal(await world.api.ring(), true);
  world.api.container.running = false;
  mock.timers.setTime(START + 60_000);
  await world.api.ring();
  assert.equal(world.api.starts.length, 2);
  const look = world.api.sent.at(-1);
  assert.equal(look.url, "http://api/api/unfinished-runs");
  assert.deepEqual(Object.fromEntries(look.headers), { authorization: "Bearer from-worker" });

  world.unfinished = [];
  mock.timers.setTime(START + 90_000);
  await world.api.ring();
  assert.equal(lookAt(world), null);
});

test("an alarm that is late, repeated or from another release wakes nothing", async () => {
  const world = await warm();
  await world.fetch(post("/api/runs"));
  mock.timers.setTime(START + 30_000);
  await world.api.ring();
  world.api.container.running = false;
  const before = world.api.events.length;
  await world.api.ring({ late: true });
  world.api.lose();
  await world.api.ring({ late: true });

  // Set by the release before this one, or by one that only said its name.
  for (const old of [{ ...OWED, build: "build-0" }, "build-1"]) {
    world.api.data.set("looking", old);
    world.api.alarmAt = START;
    await world.api.ring();
  }
  assert.equal(world.api.events.length, before);
  assert.equal(world.api.alarmAt, null);
});

test("an old alarm does not use a newer plan early, also on a new object", async () => {
  const world = await quiet();
  mock.timers.tick(1000);
  await world.fetch(post("/api/runs"));
  const alarmAt = lookAt(world);
  world.api.container.running = false;
  const before = structuredClone(world.api.events);
  for (const wait of [0, 29_999]) {
    mock.timers.tick(wait);
    world.api.lose();
    world.api.alarmAt = null; // or was it the new one, a little early?
    await world.api.ring({ late: true });
    assert.deepEqual(world.api.events, before);
    assert.equal(world.api.alarmAt, alarmAt, "the new one still comes");
  }
  world.api.lose();
  mock.timers.tick(1);
  await world.api.ring();
  assert.equal(world.api.starts.length, 2);
});

test("our own start alone does not let an alarm start the API again", async () => {
  const world = await warm();
  world.api.container.running = false;
  await nextLook(world);
  assert.deepEqual([world.api.starts.length, world.api.alarmAt], [1, null]);
});

test("a look at an old API that still runs sends it nothing and leaves it alone", async () => {
  const world = await warm();
  world.api.info.image = "old@sha256:0";
  world.api.lose();
  world.api.sent.length = 0;
  const before = structuredClone(world.api.events);
  await nextLook(world);
  assert.deepEqual([world.api.events, world.api.sent], [before, []]);
});

test("while the API cannot say, no right to start it is given or taken away", async () => {
  const cannot = [
    () => Response.json({ detail: "A run may be about to start. Ask again." }, { status: 503 }),
    () => Response.json({ detail: "" }, { status: 500 }),
    () => {
      throw new Error("the connection broke");
    },
  ];
  for (const [owed, reply] of [false, true].flatMap((owed) => cannot.map((reply) => [owed, reply]))) {
    const world = await warm();
    if (owed) await world.fetch(post("/api/runs"));
    const before = world.api.data.get("looking").owed;
    assert.equal(before !== undefined, owed);
    const { API } = world;
    world.API = async function (request, place) {
      if (request.url.endsWith("/unfinished-runs")) return reply();
      return API.call(this, request, place);
    };
    await nextLook(world);
    assert.deepEqual([world.api.data.get("looking").owed, world.api.data.get("looking").failures], [before, 1]);
    world.API = API;
    world.api.container.running = false;
    await nextLook(world); // the list is empty now
    assert.equal(world.api.starts.length, owed ? 2 : 1);
    if (owed) await nextLook(world);
    assert.equal(lookAt(world), null); // and that was all
  }
});

test("a wrong list does not take recovery away from an accepted run", async () => {
  const world = await quiet();
  await world.fetch(post("/api/runs"));
  world.unfinished = [null];
  await nextLook(world);
  world.api.container.running = false;
  world.unfinished = [RUN, "7c9e6679742540deb44b1f0c0d2f3a11"];
  await nextLook(world);
  assert.equal(world.api.starts.length, 2);
  assert.equal(world.api.data.get("looking").failures, 0);
});

test("a run accepted while the last allowed look fails is not forgotten", async () => {
  const world = await quiet();
  await world.fetch(post("/api/runs"));
  world.api.data.set("looking", { ...world.api.data.get("looking"), failures: 19 });
  const { API } = world;
  world.API = async function (request, place) {
    if (!request.url.endsWith("/unfinished-runs")) return API.call(this, request, place);
    world.API = API;
    await world.fetch(post("/api/runs"));
    return new Response(null, { status: 500 });
  };
  await nextLook(world);
  assert.equal(world.api.alarmAt, Date.now() + 30_000);
  assert.equal(world.api.data.get("looking").failures, 1);
});

test("a run that starts while an alarm looks is not forgotten", async () => {
  const world = await warm();
  const { API } = world;
  world.API = async function (request, place) {
    const answer = await API.call(this, request, place); // an empty list, already out of date
    if (request.url.endsWith("/unfinished-runs")) {
      world.API = API;
      await world.fetch(post("/api/runs"));
    }
    return answer;
  };
  mock.timers.setTime(START + 30_000);
  await world.api.ring();
  assert.equal(world.api.alarmAt, START + 60_000);
  world.api.container.running = false;
  await nextLook(world);
  assert.equal(world.api.starts.length, 2);
});

test("the alarm gives up after 20 failures in a row", async () => {
  const world = await warm();
  await world.fetch(post("/api/runs"));
  const { API } = world;
  world.API = async function (request, place) {
    if (request.url.endsWith("/unfinished-runs")) return new Response(null, { status: 500 });
    return API.call(this, request, place);
  };
  let rings = 0;
  while (lookAt(world) !== null && rings < 50) {
    mock.timers.setTime(lookAt(world));
    world.api.lose();
    await world.api.ring();
    rings += 1;
  }
  assert.equal(rings, 20);
  assert.equal(world.api.data.has("looking"), false);
});

// --- The reader and the price job

test("the reader opens only for a verified API that has the password", async () => {
  const world = offline();
  assert.equal((await world.gateway(scrape())).status, 403, "the API is not running");
  await world.prepare();
  for (const request of [
    scrape({ authorization: "Bearer from-worker" }),
    scrape({ authorization: "" }),
    new Request("http://reader.internal/health", { headers: scrape().headers }),
    new Request("http://reader.internal/v2/crawl", { method: "POST", headers: scrape().headers }),
  ]) {
    assert.equal((await world.gateway(request)).status, 403);
  }
  world.api.info.image = "old@sha256:0";
  world.api.lose();
  assert.equal((await world.gateway(scrape())).status, 403, "another build asks");
  // The gateway of an older version passes everything on.
  const direct = world.env.READER.getByName("one");
  const late = scrape();
  assert.equal((await direct.fetch(late)).status, 403);
  assert.equal(late.bodyUsed, false);
  asleep({ api: world.reader, reader: world.reader });
  assert.equal(world.api.starts.length, 1, "asking does not replace it");

  await world.prepare();
  assert.equal((await world.gateway(scrape())).status, 200);
  assert.deepEqual(world.reader.events, ["start", "stay 60000", "stay 60000", "exec"]);
  assert.equal((await direct.fetch(scrape({ authorization: "" }))).status, 403);
  const crawl = new Request("http://reader.internal/v2/crawl", { method: "POST", headers: scrape().headers });
  assert.equal((await direct.fetch(crawl)).status, 403);
  assert.deepEqual(world.reader.starts[0].env, { FIRECRAWL_LOCAL_TOKEN: "for-reader" });
});

test("an API that asks for a page while it starts waits for its own proof", async () => {
  for (const [build, status] of [["build-1", 200], ["build-0", 403]]) {
    const world = offline();
    world.build = build;
    const { API } = world;
    let page;
    world.API = async function (request, place) {
      page ??= world.gateway(scrape()); // a run it went on with at once
      return API.call(this, request, place);
    };
    await world.prepare().catch(() => {});
    assert.equal((await page).status, status);
    assert.equal(world.reader.starts.length, status === 200 ? 1 : 0);
  }
});

// The API's own start command, run for real, with something else in place of uvicorn.
test("the start command writes the ledger to a private file, and only then becomes the program", async (t) => {
  const world = await warm();
  const [{ entrypoint }] = world.api.starts;
  const command = entrypoint.slice(entrypoint.indexOf("sh"), entrypoint.indexOf("uvicorn"));
  const says = "console.log(JSON.stringify([process.pid, process.env, process.argv]))";
  const odd = `{"a":"it's \\" $HOME $(echo no) \`echo no\` %s %n \\\\ é 雪", "b": [1]}\n\n  * ; & | > <`;
  // The image's `sh` is dash.
  for (const shell of ["sh", "/bin/dash"].filter((one) => one === "sh" || existsSync(one))) {
    const top = mkdtempSync(join(tmpdir(), "ledger-"));
    t.after(() => rmSync(top, { recursive: true, force: true }));
    const path = join(top, "own", "ledger.json");
    const run = (at) =>
      spawnSync(shell, [...command.slice(1), process.execPath, "-e", says], {
        env: { PATH: process.env.PATH, DELETION_LEDGER: at, DELETION_LEDGER_JSON: odd },
        encoding: "utf8",
      });

    // Twice, and the second time the file is there already, open to others.
    for (const again of [false, true]) {
      if (again) chmodSync(path, 0o644);
      const done = run(path);
      assert.equal(done.status, 0, done.stderr);
      const [pid, env, argv] = JSON.parse(done.stdout);
      assert.equal(pid, done.pid); // `exec`, so signals reach it
      assert.equal(env.DELETION_LEDGER, path);
      assert.equal(env.DELETION_LEDGER_JSON, undefined);
      assert.ok(!JSON.stringify([env, argv, command]).includes("echo no"));
      assert.equal(readFileSync(path, "utf8"), odd);
      assert.equal(statSync(path).mode & 0o777, 0o600);
      assert.equal(statSync(join(top, "own")).mode & 0o777, 0o700);
    }

    // It cannot be written: the folder takes no file, or there is no folder.
    rmSync(path);
    chmodSync(join(top, "own"), 0o500);
    for (const at of [path, join(top, "own", "new", "ledger.json")]) {
      const done = run(at);
      assert.notEqual(done.status, 0);
      assert.equal(done.stdout, ""); // the program never began
      assert.ok(!done.stderr.includes("echo no"));
    }
    chmodSync(join(top, "own"), 0o700);
  }
});

test("the price job gets only what it needs, and none of its words are logged", async () => {
  const world = offline();
  await world.scheduled();
  const [{ command, options }] = world.api.execs;
  assert.deepEqual(command.slice(-6), ["env", "-u", "DELETION_LEDGER_JSON", "stack-finder", "prices", "run"]);
  assert.deepEqual(Object.keys(options.env).sort(), [
    "ANTHROPIC_API_KEY",
    "DATABASE_URL",
    "DELETION_LEDGER",
    "FIRECRAWL_LOCAL_TOKEN",
    "FIRECRAWL_LOCAL_URL",
  ]);
  assert.equal(options.env.DELETION_LEDGER, world.api.starts[0].env.DELETION_LEDGER);
  assert.deepEqual([options.stdout, options.stderr], ["ignore", "ignore"]);
  assert.deepEqual(logged.mock.calls.map((c) => c.arguments), [["prices, exit code 0"]]);
  world.exitCode = 1;
  await assert.rejects(world.scheduled(Date.now() + DAY), { message: "the price job ended with exit code 1" });
});

test("errors never say an address, a token or a setting, to the caller or the log", async () => {
  const world = await warm();
  const canary = `postgresql://canary ${settings.API_TOKEN} ${token()}`;
  world.reply = () => {
    throw new Error(canary);
  };
  const response = await world.fetch(call("/api/sizes?project_id=canary"));
  assert.doesNotMatch(await response.clone().text(), /canary/);
  assert.equal(response.headers.get("x-no-capacity"), null); // it broke, which can pass
  await refused(response, 503);
  world.unfinished = null;
  mock.timers.setTime(START + 30_000);
  await world.api.ring();
  (await world.api.object()).ctx.container.exec = async () => {
    throw new Error(canary);
  };
  await assert.rejects(world.scheduled(), { message: "the price job did not finish" });
  const lines = said.mock.calls.map((c) => c.arguments);
  assert.deepEqual(lines, [["a call failed before the API answered"], ["could not check on the runs"]]);

  const broken = offline({ env: { CLERK_JWT_KEY: "canary" } });
  await refused(await broken.fetch(call("/api/sizes")), 503);
  asleep(broken);
});

// --- One start for one key

const runs = (world) => world.api.sent.filter((r) => r.url === "http://api/api/runs");
const reservations = (world) => runs(world).map((r) => r.headers.get("x-stack-reservation").split(":")[0]);
const begin = (world, key, body = "{}") => world.fetch(post("/api/runs", { body, headers: { "idempotency-key": key } }));
const slots = (world) => world.api.data.get("today")?.count ?? 0;

// The API's part: it saves a run under its key, and only when the Worker says that it is new.
function saves(world) {
  world.reply = (request) => {
    const key = request.headers.get("idempotency-key");
    if (world.started.has(key)) return Response.json({ id: RUN });
    if (!request.headers.get("x-stack-reservation").startsWith("new:")) {
      return Response.json({ detail: "Not known yet" }, { status: 503 });
    }
    world.started.set(key, RUN);
    return Response.json({ id: RUN }, { status: 202 });
  };
  return world;
}

test("a start without one good key is 400 at both hops, and nothing else is asked", async () => {
  const world = offline();
  for (const key of [
    undefined,
    "",
    KEY.toUpperCase(),
    KEY.replaceAll("-", ""),
    KEY.slice(1),
    `${KEY}0`,
    `{${KEY}}`,
    `${KEY}, ${KEY}`,
    `${KEY},`,
    KEY.replace("-4", "-1"),
    KEY.replace("-4", "-7"),
    KEY.replace("-8", "-c"),
    "00000000-0000-0000-0000-000000000000",
    "user_a",
  ]) {
    await refused(await begin(world, key), 400);
    const ours = { authorization: "Bearer from-worker", "idempotency-key": key };
    await refused(await world.env.API.getByName("one").fetch(post("/api/runs", { headers: ours })), 400);
  }
  const twice = post("/api/runs", { headers: { "idempotency-key": KEY } });
  twice.headers.append("idempotency-key", KEY);
  await refused(await world.fetch(twice), 400);
  asleep(world);
});

test("a refusal before the start keeps its status and words, and takes and starts nothing", async () => {
  for (const status of [401, 403, 404, 409, 422, 429, 503]) {
    for (const detail of ["No such project", [{ input: "canary" }]]) {
      const world = await quiet();
      world.preflight = () =>
        Response.json({ detail, owner: "canary" }, { status, headers: { "x-canary": "1", "x-no-capacity": "1" } });
      const response = await begin(world, KEY);
      assert.doesNotMatch(JSON.stringify([...response.headers]) + (await response.clone().text()), /canary|x-no-cap/);
      if (typeof detail === "string") assert.equal((await response.clone().json()).detail, detail);
      await refused(response, status);
      assert.deepEqual([runs(world), slots(world), lookAt(world)], [[], 0, null]);
    }
  }
});

test("without a whole and exact word on whose start it is, none is made", async () => {
  const good = { owner: "a".repeat(32), digest: "b".repeat(64), existing: false };
  const json = (body, init) => () => Response.json(body, init);
  for (const preflight of [
    json({ ...good, owner: undefined }),
    json({ ...good, owner: "A".repeat(32) }),
    json({ ...good, owner: "a".repeat(31) }),
    json({ ...good, owner: ["a".repeat(32)] }),
    json({ ...good, owner: `${"a".repeat(32)}\n` }),
    json({ ...good, digest: "b".repeat(63) }),
    json({ ...good, digest: ["b".repeat(64)] }),
    json({ ...good, existing: "false" }),
    json({ ...good, existing: 0 }),
    json({ ...good, existing: null }),
    json({ ...good, canary: 1 }),
    json([good]),
    json(null),
    json("canary"),
    json(good, { status: 201 }),
    json(good, { status: 202 }),
    json(good, { status: 500 }),
    () => new Response(JSON.stringify(good), { headers: { "content-type": "text/plain" } }),
    () => new Response("canary{", { headers: { "content-type": "application/json" } }),
    () => new Response(null, { status: 307, headers: { location: "http://canary.test" } }),
  ]) {
    const world = await quiet();
    world.preflight = preflight;
    const response = await begin(world, KEY);
    assert.doesNotMatch(await response.clone().text(), /canary/);
    assert.equal(response.headers.get("x-no-capacity"), null);
    await refused(response, 502);
    assert.deepEqual([runs(world), slots(world), lookAt(world)], [[], 0, null]);
  }
  const world = await quiet();
  world.preflight = () => {
    throw new Error("the connection broke");
  };
  await refused(await begin(world, KEY), 503);
  assert.deepEqual([runs(world), slots(world)], [[], 0]);
});

test("a start whose answer was lost is found again, also the next day, and never paid for twice", async () => {
  const world = saves(await quiet());
  const { reply } = world;
  world.reply = (request) => {
    reply(request);
    throw new Error("the answer was lost");
  };
  const lost = await begin(world, KEY);
  assert.equal(lost.headers.get("x-no-capacity"), null);
  await refused(lost, 503);
  world.reply = reply;
  for (const time of [START + 40_000, Date.parse("2026-12-29T00:00:01Z")]) {
    if (time > START + 40_000) await rest(world);
    mock.timers.setTime(time);
    world.api.lose();
    await world.prepare();
    const spent = structuredClone(world.api.data.get("capacity").periods.map((period) => period.spent));
    const again = await begin(world, KEY);
    assert.deepEqual([again.status, (await again.json()).id], [200, RUN]);
    assert.deepEqual(world.api.data.get("capacity").periods.map((period) => period.spent), spent);
    assert.equal(world.api.data.get("looking").owed, undefined, "200 gives no right to wake the API");
  }
  assert.deepEqual(reservations(world), ["new", "prior", "prior"]);
  assert.deepEqual([world.started.size, slots(world)], [1, 1]);
});

test("a start that may have been lost before it was saved stays unclear, and begins nothing new", async () => {
  const world = saves(await quiet());
  const { reply } = world;
  world.reply = () => {
    throw new Error("the connection broke");
  };
  await refused(await begin(world, KEY), 503);
  world.reply = reply;
  for (const lose of [false, true]) {
    if (lose) world.api.lose(), await world.prepare();
    const again = await begin(world, KEY);
    assert.equal(again.headers.get("x-no-capacity"), null);
    await refused(again, 503);
  }
  assert.deepEqual([reservations(world), world.started.size, slots(world)], [["new", "prior", "prior"], 0, 1]);

  // The same key for something else. The API knows no such run, but the slot does.
  await refused(await begin(world, KEY, '{"a":1}'), 409);
  assert.equal(runs(world).length, 3);
  // A new intent is a new start.
  assert.equal((await begin(world, crypto.randomUUID())).status, 202);
  assert.deepEqual([world.started.size, slots(world)], [1, 2]);
});

// It stops while its time is asked for, after every other check.
function stopsLate(world, nth = 1) {
  const { transactionSync } = world.api.storage;
  world.api.storage.transactionSync = (work) => {
    if (--nth === 0) world.api.container.running = false;
    return transactionSync(work);
  };
}

test("an old start that finds no time or no API is unclear, not a lack of capacity", async () => {
  const breaks = {
    "the API stops": (world) => (world.api.container.running = false),
    "the API stops at the last moment": (world) => stopsLate(world, 2),
    "its time is no longer allowed": (world) => (world.periods = () => []),
  };
  for (const [why, spoil] of Object.entries(breaks)) {
    const world = saves(await quiet());
    await begin(world, KEY);
    world.started.clear();
    const { preflight } = world;
    world.preflight = async function (request) {
      const answer = await preflight.call(this, request);
      spoil(world);
      return answer;
    };
    const again = await begin(world, KEY);
    assert.equal(again.headers.get("x-no-capacity"), null, why);
    await refused(again, 503);
    assert.equal(runs(world).length, 1, why);
    // A new one that was not sent on is sure.
    if (why === "the API stops") {
      world.api.container.running = true;
      await noCapacity(await begin(world, crypto.randomUUID()));
      assert.equal(runs(world).length, 1);
    }
  }
});

test("a 202 for a start that only may find a run is unclear, and changes no right to wake the API", async () => {
  for (const owed of [undefined, START + 30_000]) {
    const world = await quiet();
    if (owed) assert.equal((await begin(world, crypto.randomUUID())).status, 202);
    world.started.set(KEY, RUN);
    const response = await begin(world, KEY); // which the API may not say
    assert.equal(response.headers.get("x-no-capacity"), null);
    await refused(response, 502);
    assert.deepEqual([reservations(world).at(-1), slots(world)], ["prior", owed ? 1 : 0]);
    assert.equal(looking(world).owed, owed);
  }
});

test("clicks that come together make one start, and 2 for a member and 20 for all are exact", async () => {
  const world = saves(await quiet());
  const same = await Promise.all(Array.from({ length: 5 }, () => begin(world, KEY)));
  assert.equal(same.filter(({ status }) => status === 202).length, 1);
  assert.deepEqual(same.map(({ status }) => status).filter((status) => ![200, 202, 503].includes(status)), []);
  assert.deepEqual([reservations(world).filter((one) => one === "new").length, slots(world)], [1, 1]);

  const mine = await Promise.all(Array.from({ length: 5 }, () => begin(world, crypto.randomUUID())));
  assert.deepEqual(mine.map(({ status }) => status).sort(), [202, 429, 429, 429, 429]);
  let member = 0;
  const { preflight } = world;
  world.preflight = async (request) => {
    const answer = await (await preflight.call(world, request)).json();
    return Response.json({ ...answer, owner: String((member += 1)).padStart(32, "0") });
  };
  const all = await Promise.all(Array.from({ length: 25 }, () => begin(world, crypto.randomUUID())));
  assert.deepEqual([all.filter(({ status }) => status === 202).length, slots(world)], [18, 20]);
  assert.equal(all.filter(({ status }) => status === 429).length, 7);
});

test("a deleted member starts nothing, and no address leads to forgetting one", async () => {
  const world = saves(await quiet());
  assert.equal((await begin(world, KEY)).status, 202);
  const api = await world.api.object();
  for (const wrong of ["user_a", KEY, "", undefined, "A".repeat(32)]) await assert.rejects(api.forget(wrong));
  await api.forget(world.owner);
  world.api.lose();
  await world.prepare();
  world.started.clear();
  for (const key of [KEY, crypto.randomUUID()]) await refused(await begin(world, key), 403);
  assert.deepEqual([runs(world).length, slots(world)], [1, 1]);
  assert.doesNotMatch(JSON.stringify([...world.api.data]), new RegExp(`${world.owner}|${KEY}`));
  for (const path of ["/api/forget", "/forget", `/api/members/${world.owner}`]) {
    for (const method of ["GET", "POST", "DELETE"]) {
      await refused(await world.fetch(call(path, { method, body: undefined })), 404);
    }
  }
});

// --- The time that is paid for

const at = (minutes) => mock.timers.setTime(START + minutes * MINUTE);
const spent = (world) => {
  const all = world.api.data.get("capacity")?.periods.map((period) => period.spent) ?? [];
  const sum = (name) => all.reduce((n, { price, other }) => n + price[name] + other[name], 0) / MINUTE;
  return [sum("api"), sum("reader")];
};
const bigger = (change) => () => approvals({ revision: 2, ...change });
const NOTHING_LEFT = { used: { gib: 0, vcpu: 1800, gb: 0, cost: 0 }, meteredAt: START };
const events = (place) => place.events.filter((event) => !event.startsWith("stay"));
// Much more time for both than any one start sets aside, as a run that goes on for long gets.
const muchMore = async (world) =>
  (await world.api.object()).cover("other", { api: 63 * MINUTE, reader: 62 * MINUTE }, Infinity);
/** A run that the API has not finished, which reads a page each minute, until `until`. */
async function goOn(world, until, meanwhile = () => {}) {
  world.unfinished = [RUN];
  for (let page = Date.now(); Date.now() < until; ) {
    await meanwhile();
    if (Date.now() >= page) {
      assert.equal((await world.gateway(scrape())).status, 200);
      page += MINUTE;
    }
    mock.timers.setTime(Math.min(world.api.alarmAt, page, until));
    for (const place of [world.reader, world.api]) {
      if (place.alarmAt !== null && place.alarmAt <= Date.now()) await place.ring();
    }
  }
  world.unfinished = [];
}
/** Lets everything that is planned happen, with the containers asleep once no run is left. */
async function rest(world) {
  while (lookAt(world) !== null) await nextLook(world);
  world.api.container.running = world.reader.container.running = false;
  for (const place of [world.reader, world.api]) {
    while (place.alarmAt !== null) {
      mock.timers.setTime(Math.max(Date.now(), place.alarmAt));
      await place.ring();
    }
  }
}

test("without an approval, a fresh metering or room, no path starts, probes or plans anything", async () => {
  const none = {
    "nothing approved": () => [],
    "no limits": bigger({ limits: { gib: 0, vcpu: 0, gb: 0, cost: 0 } }),
    "no price share or room": bigger({ price: { api: 0, reader: 0 }, ...NOTHING_LEFT }),
    "old metering": bigger({ meteredAt: START - 25 * 60 * MINUTE }),
    "a missing counter": bigger({ used: { gib: 0, vcpu: 0, gb: 0 } }),
    "a wrong price": bigger({ rates: { gib: 1, vcpu: 1, gb: 1 } }),
    "a gap": () => approvals().slice(1),
  };
  for (const [why, periods] of Object.entries(none)) {
    const world = offline();
    world.periods = periods;
    world.api.data.set("looking", { ...OWED });
    world.api.alarmAt = START - 1;
    await assert.rejects(world.prepare(), why);
    await assert.rejects(world.scheduled(), why);
    await noCapacity(await world.fetch(call("/api/sizes")));
    assert.equal((await world.gateway(scrape())).status, 403);
    await world.api.ring();
    for (const place of [world.api, world.reader]) {
      assert.deepEqual([place.events, place.sent, place.execs, place.inspections], [[], [], [], 0], why);
    }
    assert.deepEqual(spent(world), spent(world).map(() => 0), why);
    assert.equal(world.api.data.get("looking").failures, 1); // the run is not forgotten
  }
});

test("without a list of approvals, as in index.js, an open gate still starts nothing", async () => {
  const world = offline();
  const { Api } = create(DurableObject, WorkerEntrypoint, { open: true });
  world.api.Class = Api;
  await assert.rejects(world.prepare());
  await assert.rejects(world.scheduled());
  assert.deepEqual([world.api.events, world.api.sent, world.api.alarmAt], [[], [], null]);
  const lines = said.mock.calls.map((c) => c.arguments[0]);
  assert.deepEqual(lines, ["no time for other work: no_approval", "no time for price work: no_approval"]);
});

// --- A run is paid for as it goes on: 8 and 7 minutes to begin, and more while it is not over

// The processor minutes that are left to other work, when the price job's share is kept for it.
const roomFor = (minutes) => {
  const { api, reader } = approvals()[0].price;
  return bigger({ limits: { gib: 3600, vcpu: api + reader + minutes, gb: 12_000, cost: 30_000_000 } });
};

test("a run that takes as long as runs do is charged exactly 8 and 7 minutes on a warm API", async () => {
  const world = await warm();
  assert.deepEqual(spent(world), [8, 0]);
  assert.equal((await begin(world, KEY)).status, 202);
  assert.deepEqual(spent(world), [8, 7]);
  await goOn(world, START + 44_000); // the longest of 82 real ones
  await rest(world);
  assert.deepEqual(spent(world), [8, 7]);

  // And it is not begun without all of them.
  const short = await warm();
  short.periods = roomFor(14);
  await noCapacity(await begin(short, KEY));
  assert.deepEqual([spent(short), slots(short), runs(short).length], [[8, 0], 0, 0]);
});

test("a run that goes on for an hour asks again and again, also on a new object", async (t) => {
  const charged = [];
  for (const lost of [[], [10, 33]]) {
    at(0);
    const world = await warm();
    assert.equal((await begin(world, KEY)).status, 202);
    await goOn(world, START + 60 * MINUTE, () => {
      if (Date.now() >= START + lost[0] * MINUTE) (lost.shift(), world.api.lose());
    });
    assert.deepEqual([events(world.api), world.reader.starts.length, destroys(world.reader)], [["start"], 1, 0]);
    assert.equal(world.api.data.get("looking").failures, 0);
    assert.ok(lease(world).epoch > 8);
    await rest(world);
    charged.push(spent(world));
  }
  t.diagnostic(`charged for a run of an hour, API and reader minutes: ${charged[0]}`);
  assert.deepEqual(charged, [[66.5, 63], [66.5, 63]]);
});

test("the month's cap is reached to the minute, one more is refused, and a run that is cut off is still owed", async () => {
  const world = await warm();
  world.periods = roomFor(15);
  assert.equal((await begin(world, KEY)).status, 202); // the last 15 minutes of the month
  const api = await world.api.object();
  for (const name of ["api", "reader"]) {
    const left = lease(world, name).until - Date.now();
    await api.cover("other", { [name]: left }, Infinity);
    await assert.rejects(api.cover("other", { [name]: left + MINUTE }, Infinity));
  }
  assert.deepEqual(spent(world), [8, 7]);

  world.unfinished = [RUN];
  while (world.api.container.running) {
    assert.ok(Date.now() < START + 7 * MINUTE);
    await nextLook(world);
  }
  assert.equal(Date.now(), START + 7 * MINUTE); // all that was paid for was used
  assert.deepEqual([events(world.api), spent(world)], [["start", "destroy"], [8, 7]]);
  assert.ok(world.api.data.get("looking").owed);

  world.periods = bigger({ revision: 3 });
  const asked = atWork(world.api).length;
  await nextLook(world); // and with new room it goes on
  assert.deepEqual([world.api.starts.length, atWork(world.api).slice(asked)], [2, ["/api/unfinished-runs"]]);
  assert.ok(world.api.data.get("looking").owed);
});

test("the price job has 16 and 15 minutes, both set aside before it starts, and each ends on time", async () => {
  const limits = mock.method(AbortSignal, "timeout");
  const world = offline();
  const { API } = world;
  world.API = async function (request, place) {
    assert.deepEqual(spent(world), [16, 15]); // already at the first question
    return API.call(this, request, place);
  };
  let address;
  (await world.api.object()).ctx.container.exec = async (command, { env, signal }) => {
    assert.ok(signal);
    address = env.FIRECRAWL_LOCAL_URL;
    assert.match(address, /^http:\/\/reader\.internal\/prices\/[0-9a-f-]{36}$/);
    assert.equal((await world.gateway(price(address))).status, 200);
    return { exitCode: Promise.resolve(0) };
  };
  await world.scheduled();
  const most = Math.max(...limits.mock.calls.map((c) => c.arguments[0]));
  limits.mock.restore();
  assert.equal(most, 14 * MINUTE);
  assert.deepEqual([lease(world).until, lease(world, "reader").until], [START + 16 * MINUTE, START + 15 * MINUTE]);
  assert.equal(world.reader.alarmAt, START + 14 * MINUTE);
  assert.deepEqual([(await world.gateway(price(address))).status, spent(world)], [403, [16, 15]], "the job is over");

  // Both hang on. The looks end, and then each is stopped a minute before its time is over.
  while (lookAt(world) !== null) await nextLook(world);
  at(14);
  await world.reader.ring();
  assert.deepEqual([world.reader.container.running, events(world.reader).at(-1)], [false, "destroy"]);
  await world.api.ring();
  assert.equal(world.api.container.running, true);
  at(15);
  await world.api.ring();
  assert.deepEqual([world.api.container.running, world.api.alarmAt, world.reader.alarmAt], [false, null, null]);
  assert.deepEqual([lease(world).open, lease(world, "reader").open], [false, false]);
  assert.deepEqual(spent(world), [16, 15]);
});
const price = (address) => new Request(`${address}/v2/scrape`, scrape());
/** A price job that goes on until `end` is called. What it does with its signal is its own business. */
async function pricesRun(world, scheduledTime) {
  const { container, execs } = world.api;
  const { exec } = container;
  const job = {};
  container.exec = async (command, options) => {
    container.exec = exec;
    execs.push({ command, options });
    Object.assign(job, { address: options.env.FIRECRAWL_LOCAL_URL, signal: options.signal });
    return { exitCode: new Promise((end) => (job.end = end)) };
  };
  job.over = world.scheduled(scheduledTime).then(() => "done", (error) => error.message);
  await settled();
  assert.ok(job.end, "it runs");
  return job;
}

test("research just before the daily job does not take away the job's time for the reader", async () => {
  mock.timers.setTime(Date.parse("2026-12-28T10:09:05Z"));
  const world = await warm();
  assert.equal((await world.gateway(new Request("http://reader.internal/v2/scrape", scrape()))).status, 200);
  mock.timers.setTime(Date.parse("2026-12-28T10:15:00Z"));
  const job = await pricesRun(world);
  // The reader was told of 10:15:05, and both it and the API are woken for that.
  mock.timers.setTime(Date.parse("2026-12-28T10:15:05Z"));
  await world.reader.ring();
  await world.api.ring();
  for (let i = 0; i < 2; i++) assert.equal((await world.gateway(price(job.address))).status, 200);
  assert.deepEqual(spent(world)[1], 7 + 15 - 1 - 1 / 12, "no more than the job had set aside");
  job.end(0);
  assert.equal(await job.over, "done");
});

const DAILY = Date.parse("2026-12-28T10:15:00Z");
const DAY = 24 * 60 * MINUTE;

test("the daily trigger of one day runs the job once, however often and late it comes", async () => {
  mock.timers.setTime(DAILY);
  const world = offline();
  // Both go to sleep, and the alarm sees to it.
  const rest = async () => {
    for (const place of [world.api, world.reader]) place.container.running = false;
    while (world.api.alarmAt !== null) {
      mock.timers.setTime(Math.max(Date.now(), world.api.alarmAt));
      await world.api.ring();
    }
  };
  await world.scheduled(DAILY);
  await rest();
  const paid = spent(world);
  mock.timers.setTime(DAILY + 20 * MINUTE);
  world.api.lose();
  await world.scheduled(DAILY);
  assert.deepEqual([world.api.execs.length, spent(world)], [1, paid]);
  mock.timers.setTime(DAILY + DAY);
  await world.scheduled(DAILY + DAY);
  await world.scheduled(DAILY); // yesterday's once more, after today's
  assert.equal(world.api.execs.length, 2);
});

test("a day's job that was cut off goes on only within the time that was set aside for it", async () => {
  for (const late of [5, 20]) {
    mock.timers.setTime(DAILY);
    const world = offline();
    const { container } = world.api;
    const { exec } = container;
    container.exec = async () => {
      container.exec = exec;
      throw new Error("cut off");
    };
    await assert.rejects(world.scheduled(DAILY), { message: "the price job did not finish" });
    const paid = spent(world);
    mock.timers.setTime(DAILY + late * MINUTE);
    if (late < 15) await world.scheduled(DAILY);
    else await assert.rejects(world.scheduled(DAILY));
    assert.deepEqual([world.api.execs.length, spent(world)], [late < 15 ? 1 : 0, paid], `after ${late} minutes`);
  }
});

test("cron, our own starts and calls that come together share one start and one stretch of time", async () => {
  const world = offline();
  await Promise.all([world.scheduled(), world.prepare(), world.scheduled(), world.prepare()]);
  assert.equal(world.api.starts.length, 1);
  assert.equal(world.api.execs.length, 1, "one price job");
  assert.deepEqual(spent(world), [16, 15]);
  await Promise.all(Array.from({ length: 9 }, () => world.fetch(call("/api/sizes"))));
  assert.deepEqual(spent(world), [16, 15]);
});

test("a look that is refused does not take away the time of a price job that starts", async () => {
  const share = 31 * 31;
  const world = offline();
  world.periods = bigger({ limits: { gib: 3600, vcpu: share, gb: 12_000, cost: 30_000_000 } }); // prices only
  world.api.data.set("looking", { ...OWED });
  world.api.alarmAt = START - 1;
  await Promise.all([world.scheduled(), world.api.ring()]);
  assert.deepEqual([world.api.starts.length, world.api.execs.length, spent(world)], [1, 1, [16, 15]]);
});

for (const days of [30, 31]) {
  test(`${days} days with a price job and a view each, and 4 long runs, cost exactly what was planned`, async () => {
    const first = Date.UTC(2026, days === 31 ? 11 : 10, 1);
    const world = offline();
    const DAY = 24 * 60 * MINUTE;
    world.periods = () => [
      ...approvals({ from: first, to: first + days * DAY, price: { api: days * 16, reader: days * 15 } }).slice(0, 1),
    ];
    const run = async () => {
      await world.prepare();
      return begin(world, crypto.randomUUID());
    };
    for (let day = 0; day < days; day++) {
      mock.timers.setTime(first + day * DAY + 10 * 60 * MINUTE);
      await world.scheduled();
      await rest(world);
      mock.timers.setTime(first + day * DAY + 14 * 60 * MINUTE);
      await world.prepare(); // somebody looks at a report
      assert.equal((await world.fetch(call("/api/reports/demo"))).status, 200);
      await rest(world);
      if (day % 7 === 0 && day < 28) {
        mock.timers.setTime(first + day * DAY + 16 * 60 * MINUTE);
        assert.equal((await run()).status, 202);
        await goOn(world, Date.now() + 60 * MINUTE);
        await rest(world);
      }
    }
    const [api, reader] = spent(world);
    assert.deepEqual([api, reader], days === 30 ? [986, 702] : [1010, 717]);
    assert.deepEqual([api + 3 * reader, api + reader, 4 * api + 8 * reader], days === 30 ? [3092, 1688, 9560] : [3161, 1727, 9776]);

    // A fifth such run begins, and is cut off when the month's 1,800 minutes of processor time are used.
    if (days === 30) return;
    mock.timers.setTime(first + (days - 1) * DAY + 18 * 60 * MINUTE);
    assert.equal((await run()).status, 202);
    world.unfinished = [RUN];
    const began = Date.now();
    while (world.api.container.running) {
      await world.gateway(scrape());
      await nextLook(world);
    }
    assert.ok(Date.now() - began < 40 * MINUTE);
    const [ofApi, ofReader] = spent(world);
    assert.ok(ofApi + ofReader <= 1800 && ofApi + ofReader > 1784, `${ofApi} + ${ofReader}`);
    assert.ok(said.mock.calls.some((c) => c.arguments[0] === "no time for other work: over_limit vcpu"));
    assert.ok(world.api.data.get("looking").owed, "the run is not forgotten");
  });
}

test("a member who goes on looking keeps the API awake, and nobody else does", async () => {
  for (const [sub, status, ends] of [[PEOPLE.A, 200, false], [PEOPLE.stranger, 403, true]]) {
    const world = await quiet();
    world.reply = rules;
    for (let seconds = 40; seconds < 600; seconds += 10) {
      mock.timers.setTime(START + seconds * 1000);
      if (world.api.alarmAt <= Date.now()) await world.api.ring();
      const response = await ask(world, sub, ["GET", "/api/categories"]);
      assert.equal(response.status, ends && seconds >= 420 ? 503 : status);
    }
    assert.equal(world.api.container.running, !ends);
    assert.deepEqual(events(world.api), ends ? ["start", "destroy"] : ["start"]);
    if (ends) assert.deepEqual(spent(world), [8, 0]);
  }
});

test("when no more is allowed, what was paid for is used up, and then it stops and stays off", async () => {
  const world = saves(await quiet());
  await world.fetch(post("/api/runs"));
  world.unfinished = [RUN];
  world.periods = bigger(NOTHING_LEFT);
  await nextLook(world); // which no longer allows it at all
  // The run's own time was already over the new limit, so it stops at once.
  assert.deepEqual([world.api.container.running, lease(world).open], [false, false]);
  while (lookAt(world) !== null) await nextLook(world);
  assert.equal(world.api.starts.length, 1, "it is never started again");

  // Here the time that is left is still allowed, but not a minute more.
  const other = await quiet();
  other.unfinished = [RUN];
  other.api.data.set("looking", { ...OWED, at: START + 40_000 });
  other.api.alarmAt = START + 40_000;
  const { price: share } = approvals()[0];
  other.periods = bigger({ limits: { gib: 3600, vcpu: share.api + share.reader + 8, gb: 12_000, cost: 30_000_000 } });
  while (other.api.container.running) {
    assert.ok(Date.now() < START + 7 * MINUTE);
    mock.timers.setTime(other.api.alarmAt);
    await other.api.ring();
    if (other.api.container.running) assert.equal(other.api.data.get("looking").failures, 0);
  }
  assert.equal(Date.now(), START + 7 * MINUTE);
  assert.ok(other.api.data.get("looking").owed, "the run is not forgotten");
  assert.deepEqual([spent(other), events(other.api)], [[8, 0], ["start", "destroy"]]);
  await nextLook(other);
  assert.equal(other.api.starts.length, 1);
  other.periods = bigger({ revision: 3 });
  await nextLook(other); // and with new room it goes on
  assert.equal(other.api.starts.length, 2);
  assert.equal(lease(other, "reader").open, true, "a run that goes on needs both");
});

test("time that both uses share must be allowed for each when it is used, also on a new object", async () => {
  for (const lose of [false, true]) {
    // The price job made the time. Then only its own share is left.
    const world = offline();
    const job = await pricesRun(world);
    assert.equal((await world.fetch(call("/api/sizes"))).status, 200);
    assert.equal((await world.gateway(scrape())).status, 200);
    const share = { api: 31 * 16, reader: 31 * 15 };
    world.periods = bigger({ limits: { gib: 3600, vcpu: share.api + share.reader - 1, gb: 12_000, cost: 30_000_000 } });
    if (lose) world.reader.lose();
    let before = [structuredClone(world.api.data.get("capacity").leases), spent(world), atWork(world.api), world.reader.sent.length];
    await noCapacity(await world.fetch(call("/api/sizes")));
    await noCapacity(await begin(world, KEY));
    assert.equal((await world.gateway(scrape())).status, 503);
    assert.deepEqual([world.api.data.get("capacity").leases, spent(world), atWork(world.api), world.reader.sent.length], before);
    assert.equal((await world.gateway(price(job.address))).status, 200, "the job itself goes on");

    // The other way round: a run goes on, and the job's own share is taken away.
    world.periods = bigger({ revision: 3 });
    assert.equal((await begin(world, KEY)).status, 202);
    await muchMore(world);
    world.periods = bigger({ revision: 4, price: { api: 0, reader: 0 } });
    before = [structuredClone(world.api.data.get("capacity").leases), spent(world), world.reader.sent.length];
    assert.equal((await world.gateway(price(job.address))).status, 503);
    assert.deepEqual([world.api.data.get("capacity").leases, spent(world), world.reader.sent.length], before);
    assert.equal((await world.gateway(scrape())).status, 200);
    job.end(0);
    assert.equal(await job.over, "done");
    if (lose) world.api.lose();
    const execs = world.api.execs.length;
    await assert.rejects(world.scheduled(Date.now() + DAY));
    assert.deepEqual([world.api.data.get("capacity").leases, spent(world), world.api.execs.length], [...before.slice(0, 2), execs]);
    assert.equal((await world.gateway(price(job.address))).status, 403, "a new object knows of no job");
  }
});

test("a container that runs on when the metering gets old is stopped at the next alarm", async () => {
  const world = await quiet();
  await world.fetch(post("/api/runs"));
  world.unfinished = [RUN];
  world.periods = bigger({ meteredAt: START - 24 * 60 * MINUTE + 50_000 });
  world.api.data.get("capacity").periods.forEach((period) => (period.meteredAt = 0));
  await nextLook(world);
  assert.deepEqual([world.api.container.running, lease(world).open], [false, false]);
});

test("one that cannot be stopped closes both, is tried again, and is paid for before anything starts", async () => {
  for (const name of ["API", "READER"]) {
    at(0);
    const world = offline();
    await world.scheduled();
    assert.equal((await world.gateway(scrape())).status, 200);
    while (lookAt(world) !== null) await nextLook(world);
    world.destroyFails = name;
    let tries = 0;
    for (; Date.now() < START + 20 * MINUTE; tries++) {
      mock.timers.setTime(world.api.alarmAt);
      if (world.reader.alarmAt !== null && world.reader.alarmAt <= Date.now()) await world.reader.ring();
      world.api.lose();
      await world.api.ring();
      assert.ok(world.api.alarmAt > Date.now() && world.api.alarmAt <= START + 15 * MINUTE + tries * 30_000);
    }
    assert.ok(tries >= 10);
    const place = world[name.toLowerCase()];
    assert.equal(place.container.running, true);
    const sent = world.reader.sent.length + world.api.sent.length;
    await assert.rejects(world.prepare());
    await assert.rejects(world.scheduled(Date.now() + DAY));
    await noCapacity(await world.fetch(call("/api/sizes")));
    assert.equal(world.reader.sent.length + world.api.sent.length, sent);

    world.destroyFails = false;
    if (world.reader.alarmAt !== null) {
      mock.timers.setTime(world.reader.alarmAt);
      await world.reader.ring();
    }
    mock.timers.setTime(Math.max(Date.now(), world.api.alarmAt));
    await world.api.ring();
    assert.deepEqual([lease(world, name.toLowerCase()).open, world.api.alarmAt], [false, null]);
    const late = (Date.now() - START) / MINUTE;
    await world.prepare();
    assert.deepEqual(spent(world), name === "API" ? [late + 8, 15] : [16 + 8, late]);
  }
});

test("a crash around setting time aside starts nothing, and the next try goes on", async () => {
  for (const [why, spoil] of Object.entries({
    "nothing was stored": (place) => (place.storage.transactionSync = () => { throw new Error("crash"); }),
    "it was stored but its answer lost": (place) => {
      const { transactionSync } = place.storage;
      place.storage.transactionSync = (work) => {
        transactionSync(work);
        throw new Error("crash");
      };
    },
    "no alarm was set": (place) => (place.storage.setAlarm = async () => { throw new Error("crash"); }),
  })) {
    const world = offline();
    const saved = { ...world.api.storage };
    spoil(world.api);
    await assert.rejects(world.prepare(), why);
    assert.deepEqual([world.api.events, world.api.sent, world.api.alarmAt], [[], [], null], why);
    Object.assign(world.api.storage, saved);
    world.api.lose();
    // Much later, so that what was set aside is over. No container ran.
    at(why === "nothing was stored" ? 0 : 30);
    await world.prepare();
    assert.equal(world.api.starts.length, 1, why);
    lookAt(world);
  }
});

test("an old alarm, an old stop and a second wake do not touch time that was renewed", async () => {
  const world = await quiet();
  assert.equal((await world.gateway(scrape())).status, 200);
  const old = lease(world, "reader").epoch;
  await muchMore(world);
  world.reader.alarmAt = null;
  assert.equal(await world.env.READER.getByName("one").halt(old - 1), false);
  assert.equal((await world.gateway(scrape())).status, 200);
  assert.equal(world.reader.alarmAt, START + 30_000 + 61 * MINUTE);
  assert.equal(await world.env.READER.getByName("one").halt(old), false);
  at(8);
  await world.reader.ring({ late: true });
  world.reader.lose();
  await world.reader.ring({ late: true });
  await world.api.ring({ late: true });
  assert.deepEqual([world.api.container.running, world.reader.container.running], [true, true]);
  assert.equal(world.reader.alarmAt, START + 30_000 + 61 * MINUTE);

  // The API sleeps. Nobody needs the reader then, and what comes next uses the time that is left.
  world.unfinished = [];
  while (lookAt(world) !== null) await nextLook(world);
  world.api.container.running = false;
  await world.api.ring({ late: true });
  assert.deepEqual([world.reader.container.running, world.api.alarmAt, world.reader.alarmAt], [false, null, null]);
  const before = spent(world);
  await world.prepare();
  assert.equal((await world.gateway(scrape())).status, 200);
  assert.deepEqual([spent(world), world.api.starts.length, world.reader.starts.length], [before, 2, 2]);
});

test("a reader stops by its own alarm when the API's object cannot reach it, and only then", async () => {
  const world = await quiet();
  await world.gateway(scrape());
  const { alarmAt } = world.reader;
  assert.equal(alarmAt, lease(world, "reader").until - MINUTE);
  await world.reader.ring({ late: true });
  assert.deepEqual([world.reader.container.running, world.reader.alarmAt], [true, alarmAt]);
  mock.timers.setTime(alarmAt);
  world.reader.lose();
  world.destroyFails = true;
  await world.reader.ring();
  assert.equal(world.reader.alarmAt, alarmAt + 30_000, "it goes on trying");
  world.destroyFails = false;
  mock.timers.setTime(world.reader.alarmAt);
  await world.reader.ring();
  assert.deepEqual([world.reader.container.running, world.reader.alarmAt], [false, null]);
  await world.reader.ring({ late: true });
  assert.equal(events(world.reader).filter((event) => event === "destroy").length, 2);
});

test("a closed gate still stops what runs when its time is over, and starts nothing", async () => {
  const world = await quiet();
  await world.fetch(post("/api/runs"));
  const { Api } = create(DurableObject, WorkerEntrypoint, { open: false, periods: () => approvals() });
  world.api.Class = Api;
  world.api.lose();
  world.unfinished = [RUN];
  const sent = world.api.sent.length;
  mock.timers.setTime(world.api.alarmAt);
  await world.api.ring();
  assert.deepEqual([world.api.container.running, world.api.sent.length], [true, sent]);
  while (world.api.alarmAt !== null) {
    mock.timers.setTime(world.api.alarmAt);
    await world.api.ring();
  }
  assert.deepEqual([world.api.container.running, world.api.sent.length, world.api.starts.length], [false, sent, 1]);
});

test("a call after the time is over, but before the alarm, stops the API and pays for nothing", async () => {
  const world = await quiet();
  at(7.5);
  await noCapacity(await world.fetch(call("/api/sizes")));
  assert.deepEqual([world.api.container.running, spent(world), atWork(world.api).length], [false, [8, 0], 1]);

  // One that cannot be stopped gets no more time either.
  const stuck = await quiet();
  stuck.destroyFails = true;
  at(7.5);
  await assert.rejects(stuck.scheduled());
  assert.equal(await stuck.env.API.getByName("one").lend("other").then(({ status }) => status), 503);
  assert.deepEqual([spent(stuck), stuck.api.execs], [[8, 0], []]);
});

test("a call whose API stops at the last moment is not sent", async () => {
  const world = await quiet();
  const sent = world.api.sent.length;
  stopsLate(world);
  await noCapacity(await world.fetch(call("/api/sizes")));
  assert.equal(world.api.sent.length, sent);
});

test("an API that runs and was never paid for is stopped, not used", async () => {
  for (const ask of [
    (world) => world.gateway(scrape()).then(({ status }) => assert.equal(status, 503)),
    (world) => world.prepare().then(() => assert.equal(world.api.starts.length, 1)),
  ]) {
    const world = offline();
    world.api.container.running = true;
    world.api.info = { image: world.images.api, labels: { build: "build-1" } };
    await ask(world);
    assert.equal(world.api.events[0], "destroy");
    assert.deepEqual(spent(world), world.api.starts.length ? [8, 0] : [0, 0]);
  }
});

test("a price job on an API that runs already moves the alarm, and ends if it is no longer allowed", async () => {
  const world = await quiet();
  await world.scheduled();
  assert.equal(lookAt(world), null); // which checks the alarm
  assert.equal(world.api.alarmAt, START + 14.5 * MINUTE);

  at(0);
  const other = offline();
  const { API } = other;
  other.API = async function (request, place) {
    other.periods = bigger({ price: { api: 0, reader: 0 } }); // while it starts
    return API.call(this, request, place);
  };
  await assert.rejects(other.scheduled());
  assert.deepEqual([other.api.starts.length, other.api.execs], [1, []]);
});

test("what starts late, or never answers, ends when its time does", async () => {
  const slow = offline();
  slow.api.container.interceptOutboundHttp = async () => at(9);
  await assert.rejects(slow.prepare());
  assert.deepEqual([slow.api.starts, slow.api.sent], [[], []]);

  at(0);
  const silent = offline();
  silent.API = async () => {
    throw new Error("connection refused");
  };
  globalThis.scheduler = { wait: async () => mock.timers.tick(10_000) };
  await assert.rejects(silent.prepare());
  assert.equal(Date.now(), START + 7 * MINUTE);
  assert.deepEqual([silent.api.inspections, silent.api.sent.length], [43, 42]); // the last was too late

  // A page near the end of the price job. Nothing it needs is allowed to take longer than is left.
  at(0);
  globalThis.scheduler = { wait: async () => {} };
  const world = offline();
  (await world.api.object()).ctx.container.exec = async (command, { env }) => {
    at(14 - 1 / 6);
    const limits = mock.method(AbortSignal, "timeout");
    assert.equal((await world.gateway(price(env.FIRECRAWL_LOCAL_URL))).status, 200);
    const all = limits.mock.calls.map((c) => c.arguments[0]);
    limits.mock.restore();
    // For its timeouts and one look inside each 10 seconds at most, and these for the three calls to it.
    assert.deepEqual(all.filter((ms) => ms !== 10_000), [2000]);
    assert.ok(all.length === 6);
    return { exitCode: Promise.resolve(0) };
  };
  await world.scheduled();
  assert.deepEqual(world.reader.events, ["start", "stay 10000", "stay 10000", "exec"]);
});

// --- A run that was saved and then lost, before the API accepted it

// The API's part. Until such a run is a minute old it cannot say what became of it, and says so with a
// 503. After that a list, or its owner's question about the run, ends it for good.
function loses(world) {
  const run = { saved: 0, status: "running" };
  const decide = () => {
    if (run.saved && Date.now() - run.saved >= MINUTE) run.status = "failed";
    return run.status !== "running";
  };
  const { API } = world;
  world.API = async function (request, place) {
    const { pathname } = new URL(request.url);
    if (pathname === "/api/unfinished-runs" && run.saved) {
      if (decide()) return Response.json([]);
      return Response.json({ detail: "A run may be about to start. Ask again." }, { status: 503 });
    }
    if (pathname === `/api/runs/${RUN}`) return decide(), Response.json({ id: RUN, status: run.status });
    return API.call(this, request, place);
  };
  world.reply = (request) => {
    if (world.started.has(request.headers.get("idempotency-key"))) return decide(), Response.json({ id: RUN });
    run.saved = Date.now();
    world.started.set(request.headers.get("idempotency-key"), RUN);
    throw new Error("the answer was lost");
  };
  return run;
}
const looking = (world) => world.api.data.get("looking");

test("a run that the API cannot decide on yet is asked about again, until it says that none is left", async () => {
  const world = await quiet();
  const run = loses(world);
  await refused(await begin(world, KEY), 503);
  const { until } = lease(world);
  await nextLook(world); // 30 s old: 503
  assert.deepEqual([run.status, looking(world).failures, looking(world).owed], ["running", 1, undefined]);
  assert.equal(lookAt(world), START + 90_000);
  await nextLook(world); // a minute old: []
  assert.deepEqual([run.status, looking(world), lookAt(world)], ["failed", undefined, null]);
  assert.equal(lease(world).until, until);
  world.api.container.running = false;
  await world.api.ring({ late: true });
  assert.deepEqual([world.api.starts.length, slots(world)], [1, 1]);
});

const cuts = {
  "the API stopped": async (world) => {
    world.api.container.running = false;
    await nextLook(world);
  },
  "its time is no longer allowed": async (world) => {
    world.periods = () => [];
    await nextLook(world);
    assert.deepEqual(events(world.api), ["start", "destroy"]);
  },
  "the alarm and the object were lost": async (world) => {
    world.api.container.running = false;
    world.api.alarmAt = null;
    world.api.lose();
  },
};
for (const [why, cut] of Object.entries(cuts)) {
  test(`when ${why} before that, nothing wakes for the run, and its owner's question settles it later`, async () => {
    const world = await quiet();
    const run = loses(world);
    await refused(await begin(world, KEY), 503);
    await nextLook(world);
    await cut(world);
    at(10);
    await noCapacity(await world.fetch(call(`/api/runs/${RUN}`)));
    await noCapacity(await begin(world, KEY));
    await world.api.ring({ late: true });
    assert.deepEqual([run.status, world.api.starts.length], ["running", 1], "still not decided");

    // Something of our own starts the API. No look has come yet.
    world.periods = () => approvals();
    await world.prepare();
    const answer = await world.fetch(call(`/api/runs/${RUN}`));
    assert.deepEqual([answer.status, (await answer.json()).status], [200, "failed"]);

    // The same key finds that run. That is no new start, and no reason to wake the API.
    const paid = spent(world);
    for (let i = 0; i < 2; i++) assert.equal((await begin(world, KEY)).status, 200);
    assert.deepEqual([slots(world), spent(world), looking(world).owed], [1, paid, undefined]);
    assert.deepEqual(reservations(world), ["new", "prior", "prior"]);
    world.api.container.running = false;
    await nextLook(world);
    assert.deepEqual([world.api.starts.length, lookAt(world)], [2, null]);
  });
}

test("an API that never decides is asked only in the time it already had", async () => {
  const world = await quiet();
  const { API } = world;
  world.API = async function (request, place) {
    if (request.url.endsWith("/unfinished-runs")) return Response.json({ detail: "" }, { status: 503 });
    return API.call(this, request, place);
  };
  world.api.data.set("looking", { build: "build-1", at: START + 5 * MINUTE, asked: START, failures: 0 });
  at(5);
  await world.api.ring({ late: true });
  while (world.api.alarmAt !== null) {
    mock.timers.setTime(world.api.alarmAt);
    await world.api.ring();
  }
  assert.equal(Date.now(), START + 7 * MINUTE);
  assert.deepEqual([spent(world), events(world.api), looking(world)], [[8, 0], ["start", "destroy"], undefined]);
});

test("a start that the API refuses for good is not looked for, and one it could not save is", async () => {
  for (const [status, look] of [[403, null], [409, null], [503, START + 60_000]]) {
    const world = await quiet();
    world.reply = () => Response.json({ detail: "No" }, { status });
    await refused(await begin(world, KEY), status);
    assert.deepEqual([lookAt(world), looking(world)?.owed, slots(world)], [look, undefined, 1]);
  }
});

// --- What changes while something waits

const copy = (world) => structuredClone([world.api.data.get("capacity").leases, spent(world)]);
/** A page whose body comes when the test says so. */
function slowPage(path = "") {
  let send;
  const body = new ReadableStream({
    start: (to) => (send = () => (to.enqueue(new TextEncoder().encode("{}")), to.close())),
  });
  const { headers } = scrape();
  return [new Request(`http://reader.internal${path}/v2/scrape`, { method: "POST", body, headers, duplex: "half" }), send];
}
// Checking a sign-in is done by other threads, which may be slow on a busy machine. This queues behind it.
const settled = async () => {
  for (let i = 0; i < 20; i++) {
    await crypto.subtle.digest("SHA-256", new Uint8Array(1e5));
    await new Promise(setImmediate);
  }
};
const pages = (world) => atWork(world.reader).length;

test("a page whose body comes after the reader was stopped starts nothing, also when others may again", async () => {
  for (const again of [false, true]) {
    const world = await quiet();
    const [page, send] = slowPage();
    const answer = world.gateway(page);
    await settled();
    assert.ok(world.reader.data.has("lease"));
    // The API sleeps, and its alarm stops both.
    world.api.container.running = false;
    await world.api.ring({ late: true });
    assert.deepEqual([world.reader.data.has("lease"), world.reader.alarmAt], [false, null]);
    if (again) {
      await world.prepare();
      assert.equal((await world.gateway(scrape())).status, 200);
    }
    const before = [copy(world), structuredClone(world.reader.events), pages(world), world.reader.alarmAt];
    send();
    assert.equal((await answer).status, 503);
    assert.deepEqual([copy(world), world.reader.events, pages(world), world.reader.alarmAt], before);
  }
});

test("a page of a price job is refused once that job is over, also while a later one runs", async () => {
  const world = offline();
  const first = await pricesRun(world);
  const [page, send] = slowPage(new URL(first.address).pathname);
  const [other, sendOther] = slowPage(new URL(first.address).pathname);
  const answers = [world.gateway(page), world.gateway(other)];
  await settled();
  first.end(0);
  assert.equal(await first.over, "done");
  let before = copy(world);
  send();
  assert.equal((await answers[0]).status, 403);
  assert.deepEqual([copy(world), world.reader.events, world.reader.sent], [before, [], []]);

  const second = await pricesRun(world, Date.now() + DAY);
  assert.notEqual(second.address, first.address);
  before = copy(world);
  sendOther();
  assert.equal((await answers[1]).status, 403);
  const all = [first.address, "http://reader.internal/prices", "http://reader.internal/prices/undefined"];
  for (const address of all) {
    assert.equal((await world.gateway(price(address))).status, 403);
    assert.equal((await world.env.READER.getByName("one").fetch(price(address))).status, 403);
  }
  assert.deepEqual([copy(world), world.reader.events, world.reader.sent], [before, [], []]);
  assert.equal((await world.gateway(price(second.address))).status, 200);

  // A run that goes on gives both containers more time, but not the job or its pages.
  await muchMore(world);
  at(13.9);
  const limits = mock.method(AbortSignal, "timeout");
  assert.equal((await world.gateway(price(second.address))).status, 200);
  assert.equal(limits.mock.calls.at(-1).arguments[0], 6000); // the page itself
  assert.equal((await world.gateway(scrape())).status, 200);
  assert.ok(limits.mock.calls.at(-1).arguments[0] > 40 * MINUTE);
  limits.mock.restore();
  at(14);
  assert.equal((await world.gateway(price(second.address))).status, 403);
  const ids = [first, second].map(({ address }) => address.split("/").at(-1));
  const lines = JSON.stringify([said, logged].map(({ mock }) => mock.calls.map((c) => c.arguments)));
  assert.ok(ids.every((id) => !lines.includes(id)));
});

test("a page whose body comes after a refusal is refused, and after more time it uses that", async () => {
  const world = await quiet();
  let [page, send] = slowPage();
  let answer = world.gateway(page);
  await settled();
  world.periods = bigger(NOTHING_LEFT);
  send();
  assert.equal((await answer).status, 503);
  assert.deepEqual([world.reader.events, world.reader.sent], [[], []]);

  world.periods = bigger({ revision: 3, meteredAt: START + 1 });
  [page, send] = slowPage();
  answer = world.gateway(page);
  await settled();
  const { epoch } = world.reader.data.get("lease");
  await muchMore(world); // the reader never stopped, and has more time now
  send();
  assert.equal((await answer).status, 200);
  assert.equal(world.reader.data.get("lease").epoch, epoch + 1);
  assert.equal(world.reader.alarmAt, lease(world, "reader").until - MINUTE);
});

test("a yes that arrives after the reader was stopped, or after a newer one, is not used", async () => {
  const world = await quiet();
  const real = world.env.API.getByName("one");
  let calls = 0;
  let meanwhile;
  world.env.API = {
    getByName: () => ({
      ...real,
      lend: async (...given) => {
        const said = await real.lend(...given);
        if ((calls += 1) === 2) await meanwhile(said); // the reader's own first question
        return said;
      },
    }),
  };
  meanwhile = ({ epoch }) => world.env.READER.getByName("one").halt(epoch);
  assert.equal((await world.gateway(scrape())).status, 503);
  assert.deepEqual([world.reader.events, world.reader.data.has("lease"), world.reader.alarmAt], [[], false, null]);

  calls = 0;
  meanwhile = async () => {
    await muchMore(world);
    assert.equal((await world.gateway(scrape())).status, 200);
  };
  assert.equal((await world.gateway(scrape())).status, 200);
  assert.equal(world.reader.data.get("lease").epoch, lease(world, "reader").epoch);
  assert.equal(world.reader.starts.length, 1);

  // The same for its last question, right before the page is sent. The newer alarm stays.
  at(5);
  calls = -2;
  meanwhile = async () => {
    await muchMore(world);
    assert.equal((await world.gateway(scrape())).status, 200);
  };
  const { epoch } = world.reader.data.get("lease");
  assert.equal((await world.gateway(scrape())).status, 200);
  assert.equal(world.reader.data.get("lease").epoch, epoch + 1);
  assert.equal(world.reader.alarmAt, lease(world, "reader").until - MINUTE);
});

test("an old start that is found again near the end gets no more time, but a look by a member does", async () => {
  const world = await quiet();
  world.reply = () => Response.json({ id: RUN });
  world.started.set(KEY, RUN);
  at(5);
  const before = copy(world);
  for (let i = 0; i < 3; i++) assert.equal((await begin(world, KEY)).status, 200);
  assert.deepEqual([copy(world), slots(world)], [before, 0]);
  await nextLook(world); // which asks, and takes no more either
  assert.deepEqual(copy(world), before);
  assert.equal((await world.fetch(call("/api/sizes"))).status, 200);
  assert.deepEqual(spent(world), [(Date.now() - START) / MINUTE + 8, 0]);
});

test("a use that loses its right while the API starts starts nothing, asks nothing and stays no longer", async () => {
  const early = offline();
  early.api.container.interceptOutboundHttp = async () => (early.periods = bigger(NOTHING_LEFT));
  await assert.rejects(early.prepare());
  assert.deepEqual([early.api.events, early.api.sent, early.api.inspections], [[], [], 0]);

  for (const revoke of ["before a question", "during the last one"]) {
    const world = offline();
    const { API } = world;
    let asked = 0;
    world.API = async function (request, place) {
      asked += 1;
      if (asked === 1) throw new Error("not listening yet");
      world.periods = bigger(NOTHING_LEFT);
      if (revoke === "before a question") throw new Error("not listening yet");
      return API.call(this, request, place);
    };
    await assert.rejects(world.prepare());
    assert.deepEqual([asked, world.api.events], [2, ["start", "stay 120000"]]);
    await noCapacity(await world.fetch(call("/api/sizes")));
    assert.equal(world.api.sent.length, 2);
  }
});

test("a use that loses its right while the reader starts stops the start, and the page is not sent", async () => {
  const early = await quiet();
  early.reader.storage.get = async () => void (early.periods = bigger(NOTHING_LEFT));
  assert.equal((await early.gateway(scrape())).status, 503);
  assert.deepEqual([early.reader.events, early.reader.sent], [[], []]);

  const world = await quiet();
  const { READER } = world;
  world.READER = async function (request, place) {
    world.periods = bigger(NOTHING_LEFT);
    return READER.call(this, request, place);
  };
  assert.equal((await world.gateway(scrape())).status, 503);
  assert.deepEqual([world.reader.events, pages(world)], [["start", "stay 60000"], 0]);

  // While its health is checked, which is the last wait before the page goes in.
  const late = await quiet();
  const { exec } = late.reader.container;
  late.reader.container.exec = function (...given) {
    late.periods = bigger(NOTHING_LEFT);
    return exec.apply(this, given);
  };
  assert.equal((await late.gateway(scrape())).status, 503);
  assert.deepEqual([late.reader.execs.length, pages(late)], [1, 0]);
});

test("a start that loses its right while its alarm is set is not sent", async () => {
  const world = await quiet();
  const { getAlarm } = world.api.storage;
  world.api.storage.getAlarm = async () => {
    world.periods = bigger(NOTHING_LEFT);
    return getAlarm();
  };
  await noCapacity(await begin(world, KEY));
  assert.deepEqual([atWork(world.api).at(-1), slots(world)], ["/api/run-preflight", 1]);
});

test("when one use loses its right during a start that two share, the other goes on with it", async () => {
  const world = offline();
  const { API } = world;
  world.API = async function (request, place) {
    world.API = API;
    const { price: share } = approvals()[0];
    const limits = { gib: 3600, vcpu: share.api + share.reader, gb: 12_000, cost: 30_000_000 };
    world.periods = bigger({ limits }); // prices only
    throw new Error("not listening yet");
  };
  const [other, prices] = await Promise.allSettled([world.prepare(), world.scheduled()]);
  assert.deepEqual([other.status, prices.status], ["rejected", "fulfilled"]);
  assert.deepEqual([world.api.starts.length, world.api.execs.length], [1, 1]);
});

test("one that must stop early and cannot closes everything, and is tried again every 30 seconds", async () => {
  const world = await quiet();
  assert.equal((await begin(world, KEY)).status, 202);
  await muchMore(world);
  world.unfinished = [RUN];
  world.destroyFails = "API";
  world.periods = bigger(NOTHING_LEFT);
  await nextLookOnly(world);
  const { until } = lease(world);
  assert.ok(until > Date.now() + 60 * MINUTE, "its time is far from over");
  world.periods = bigger({ revision: 3, meteredAt: START + 1 }); // and now it would be allowed again
  const before = [copy(world), world.api.sent.length, world.api.execs.length];
  for (let tries = 1; tries <= 25; tries++) { // more often than a look may fail
    assert.equal(world.api.alarmAt, Date.now() + 30_000);
    assert.equal(events(world.api).filter((event) => event === "destroy").length, tries);
    if (tries > 2) world.api.lose();
    await noCapacity(await world.fetch(call("/api/sizes")));
    await noCapacity(await begin(world, crypto.randomUUID()));
    assert.ok([403, 503].includes((await world.gateway(scrape())).status));
    await assert.rejects(world.prepare());
    await assert.rejects(world.scheduled());
    assert.deepEqual([copy(world), world.api.sent.length, world.api.execs.length], before);
    mock.timers.setTime(world.api.alarmAt);
    if (tries === 25) world.destroyFails = false;
    await world.api.ring();
  }
  // Gone for certain. Only then it is written down, and the run goes on.
  assert.equal(world.api.data.has("stopping"), false);
  assert.equal(events(world.api).filter((event) => event === "destroy").length, 26);
  assert.deepEqual([world.api.starts.length, lease(world).open], [2, true]);
  lookAt(world);
});
const nextLookOnly = async (world) => {
  mock.timers.setTime(world.api.alarmAt);
  await world.api.ring();
};

test("a stop that is cut off by a crash is not forgotten", async () => {
  const world = await quiet();
  await begin(world, KEY);
  world.unfinished = [RUN];
  const { destroy } = world.api.container;
  world.api.container.destroy = () => new Promise(() => {});
  world.periods = bigger(NOTHING_LEFT);
  mock.timers.setTime(world.api.alarmAt);
  void world.api.ring();
  await settled();
  world.api.lose();
  assert.deepEqual(world.api.data.get("stopping").names, ["api", "reader"]);
  assert.equal(world.api.alarmAt, Date.now() + 30_000);
  assert.equal(lease(world).open, true, "nobody said that it is gone");
  world.periods = bigger({ revision: 3, meteredAt: START + 1 });
  await assert.rejects(world.prepare());
  world.api.container.destroy = destroy;
  await nextLookOnly(world);
  assert.deepEqual([events(world.api), world.api.data.has("stopping")], [["start", "destroy", "start"], false]);
});

/** Nobody gets anything, and nothing is counted, sent or started. */
async function closed(world) {
  const state = () => [copy(world), ...[world.api, world.reader].flatMap((p) => [p.sent.length, p.execs.length, p.starts.length])];
  const before = state();
  await noCapacity(await world.fetch(call("/api/sizes")));
  await noCapacity(await begin(world, crypto.randomUUID()));
  assert.ok([403, 503].includes((await world.gateway(scrape())).status));
  await assert.rejects(world.prepare());
  await assert.rejects(world.scheduled());
  assert.deepEqual(state(), before);
}

/** Chrome crashed, until the test puts `exec` back. */
function crash(world) {
  const { container } = world.reader;
  const { exec } = container;
  container.exec = async () => ({ output: async () => ({ exitCode: 1 }) });
  return () => (container.exec = exec);
}
/** The reader's object gets no answer from the API's object to these. */
function unheard(world, names) {
  const { API } = world.env;
  const lost = async () => {
    throw new Error("lost");
  };
  const all = { ...API.getByName("one"), ...Object.fromEntries(names.map((name) => [name, lost])) };
  world.env.API = { getByName: () => all };
  return () => (world.env.API = API);
}
const destroys = (place) => place.events.filter((event) => event === "destroy").length;

test("a reader that must stop early and cannot closes the API too, until it is certainly gone", async () => {
  for (const hasAlarm of [true, false]) {
    at(0);
    const world = await quiet();
    assert.equal((await world.gateway(scrape())).status, 200);
    world.destroyFails = "READER";
    const repair = crash(world);
    const { setAlarm } = world.reader.storage;
    if (!hasAlarm) world.reader.storage.setAlarm = async () => { throw new Error("the write failed"); };
    const old = world.reader.alarmAt;
    await assert.rejects(world.gateway(scrape()));
    assert.equal(world.reader.alarmAt, hasAlarm ? Date.now() + 30_000 : old);
    for (let tries = 0; tries < 3; tries++) {
      assert.deepEqual(world.api.data.get("stopping"), { names: ["reader"], at: Date.now() + 30_000 });
      assert.equal(world.api.alarmAt, Date.now() + 30_000);
      if (tries) world.api.lose();
      if (tries > 1) world.reader.lose();
      await closed(world);
      mock.timers.setTime(world.api.alarmAt);
      if (tries === 2) world.destroyFails = false;
      // The reader's own try can come first. That it worked opens nothing until the API's object asked.
      await world.reader.ring();
      if (tries === 2) await closed(world);
      await world.api.ring();
    }
    assert.deepEqual([world.reader.container.running, world.reader.data.has("lease")], [false, false]);
    assert.deepEqual([world.api.data.has("stopping"), lease(world, "reader").open, lease(world).open], [false, false, true]);
    repair();
    world.reader.storage.setAlarm = setAlarm;
    assert.equal((await world.gateway(scrape())).status, 200); // for which the API proves itself anew
    assert.equal((await world.fetch(call("/api/sizes"))).status, 200);
  }
});

test("a reader is not stopped early unless the API's object knows, which is told again when it worked", async () => {
  const world = await quiet();
  assert.equal((await world.gateway(scrape())).status, 200);
  let repair = crash(world);
  // It cannot be told, so nothing began: the reader stays as it was, in time that is paid for.
  const hear = unheard(world, ["stuck"]);
  const { alarmAt } = world.reader;
  await assert.rejects(world.gateway(scrape()));
  assert.deepEqual([destroys(world.reader), world.reader.data.get("lease").over, world.reader.alarmAt], [0, undefined, alarmAt]);
  assert.equal(world.api.data.has("stopping"), false);
  assert.equal((await world.fetch(call("/api/sizes"))).status, 200);
  hear();

  // Now it is. While it stops everything is shut, and right after that the page goes on.
  const { destroy } = world.reader.container;
  world.reader.container.destroy = async function () {
    await noCapacity(await world.fetch(call("/api/sizes")));
    repair();
    return destroy.call(this);
  };
  assert.equal((await world.gateway(scrape())).status, 200);
  assert.deepEqual([destroys(world.reader), world.reader.starts.length, world.api.data.has("stopping")], [1, 2, false]);
  assert.equal((await world.fetch(call("/api/sizes"))).status, 200);
  world.reader.container.destroy = destroy;

  // That it worked is not heard. The API's object finds out by itself, and what comes late opens nothing.
  const late = [];
  const real = world.env.API.getByName("one");
  const all = { ...real, unstuck: async (...given) => { late.push(given); throw new Error("lost"); } };
  world.env.API = { getByName: () => all };
  repair = crash(world);
  world.reader.container.destroy = async function () {
    repair();
    return destroy.call(this);
  };
  assert.equal((await world.gateway(scrape())).status, 503);
  assert.deepEqual([world.reader.container.running, late.length], [false, 1]);
  await closed(world);
  await nextLookOnly(world);
  assert.equal(world.api.data.has("stopping"), false);
  await real.stuck("reader", crypto.randomUUID());
  for (const given of [late[0], ["reader", undefined], ["reader"]]) await real.unstuck(...given);
  await real.stuck("reader");
  for (const given of [late[0], ["reader", undefined]]) await real.unstuck(...given);
  assert.deepEqual(world.api.data.get("stopping").names, ["reader"]);
  await closed(world);
});

test("a mark without an alarm gets one with the next call, so it does not stay for good", async () => {
  const world = await quiet();
  assert.equal((await world.gateway(scrape())).status, 200);
  const repair = crash(world);
  const { setAlarm } = world.api.storage;
  world.api.storage.setAlarm = async () => {
    throw new Error("the write failed");
  };
  await assert.rejects(world.gateway(scrape()));
  assert.deepEqual([destroys(world.reader), world.api.data.get("stopping").names], [0, ["reader"]]);
  world.api.storage.setAlarm = setAlarm;
  await closed(world);
  assert.equal(world.api.alarmAt, Date.now() + 30_000);
  repair();
  await nextLookOnly(world);
  assert.deepEqual([destroys(world.reader), world.api.data.has("stopping")], [1, false]);
  assert.equal((await world.gateway(scrape())).status, 200);
});

test("when the reader's time is over and it can tell nobody that it did not stop, all is shut", async () => {
  for (const lost of [["stuck"], ["stuck", "alarm"], ["stuck", "alarm", "halt"]]) {
    at(0);
    const world = await quiet();
    assert.equal((await world.gateway(scrape())).status, 200);
    // Both get more time, but the reader hears of that only when it asks for a page itself. The
    // gateway asked too, and then its page was lost.
    await muchMore(world);
    assert.ok((await world.env.API.getByName("one").lend("other")).stopBy);
    const { alarmAt } = world.reader;
    assert.ok(lease(world, "reader").until > alarmAt + 50 * MINUTE);
    world.destroyFails = "READER";
    const hear = unheard(world, ["stuck"]);
    const { setAlarm } = world.reader.storage;
    const { READER } = world.env;
    if (lost.includes("alarm")) world.reader.storage.setAlarm = async () => { throw new Error("the write failed"); };
    if (lost.includes("halt")) {
      const halt = async () => { throw new Error("lost"); };
      world.env.READER = { getByName: () => ({ ...READER.getByName("one"), halt }) };
    }
    mock.timers.setTime(alarmAt - 1);
    assert.equal((await world.fetch(call("/api/sizes"))).status, 200, "until then it may work");
    mock.timers.setTime(alarmAt);
    await world.reader.ring().catch(() => {}); // Cloudflare repeats one that fails
    assert.equal(world.reader.data.get("lease").over, true);
    assert.equal(world.api.data.has("stopping"), false, "it was not told");
    world.api.lose();
    await world.api.object();
    await closed(world);
    assert.deepEqual(world.api.data.get("stopping").names, ["reader"]);
    hear();
    Object.assign(world.reader.storage, { setAlarm });
    world.env.READER = READER;
    await closed(world);
    world.destroyFails = false;
    await nextLookOnly(world);
    assert.deepEqual([world.reader.container.running, world.api.data.has("stopping"), world.api.data.has("lent")], [false, false, false]);
    assert.equal((await world.gateway(scrape())).status, 200);
    assert.deepEqual([lease(world, "reader").open, world.api.starts.length], [true, 1]);
  }
});

test("what the reader says while the API is being stopped is not lost when that works", async () => {
  const world = await quiet();
  const { destroy } = world.api.container;
  world.api.container.destroy = async function () {
    await world.env.API.getByName("one").stuck("reader");
    return destroy.call(this);
  };
  at(7);
  await world.api.ring();
  assert.deepEqual([world.api.container.running, lease(world).open], [false, false]);
  assert.deepEqual(world.api.data.get("stopping"), { names: ["reader"], at: Date.now() + 30_000 });
  await closed(world);
  await nextLookOnly(world); // it is gone, and says so
  assert.deepEqual([world.api.data.has("stopping"), world.api.alarmAt], [false, null]);
});

/** Time limits that end only when the test says so. */
function byHand(t) {
  const all = [];
  t.mock.method(AbortSignal, "timeout", (ms) => {
    const one = new AbortController();
    all.push([ms, () => one.abort(new DOMException("too long", "TimeoutError"))]);
    return one.signal;
  });
  return () => all.splice(0).forEach(([, end]) => end());
}

test("a stop that hangs is given up, never believed, and tried again by the same object", async (t) => {
  for (const hangs of ["API", "READER", "the way to the reader"]) {
    at(0);
    const world = await quiet();
    assert.equal((await world.gateway(scrape())).status, 200);
    assert.equal((await begin(world, KEY)).status, 202);
    world.unfinished = [RUN];
    const place = hangs === "API" ? world.api : world.reader;
    const { container } = place;
    const { destroy } = container;
    const { READER } = world.env;
    const late = [];
    const never = () => new Promise((...ends) => late.push(...ends));
    if (hangs === "the way to the reader") {
      world.env.READER = { getByName: () => ({ ...READER.getByName("one"), halt: never }) };
    } else container.destroy = never;
    world.periods = bigger(NOTHING_LEFT);
    const timeIsUp = byHand(t);
    mock.timers.setTime(world.api.alarmAt);
    for (let tries = 1; tries <= 3; tries++) {
      const began = Date.now();
      let isOver = false;
      const ring = world.api.ring().then(() => (isOver = true));
      await settled();
      assert.equal(isOver, false);
      mock.timers.setTime(began + 10_000);
      timeIsUp();
      await ring;
      const name = hangs === "API" ? "api" : "reader";
      assert.deepEqual([lease(world, name).open, container.running, late.length], [true, true, 2 * tries]);
      assert.deepEqual(world.api.data.get("stopping").names, [name]);
      assert.equal(world.api.alarmAt, began + 30_000, "however long the last try took");
      await closed(world);
      timeIsUp();
      mock.timers.setTime(world.api.alarmAt);
    }
    // One that works, on the same object. Then the old ones end after all, one way or the other.
    container.destroy = destroy;
    world.env.READER = READER;
    world.periods = bigger({ revision: 3, meteredAt: START + 1 });
    await world.api.ring();
    assert.equal(world.api.data.has("stopping"), false);
    assert.equal((await world.gateway(scrape())).status, 200);
    const before = [copy(world), world.api.starts.length, world.reader.starts.length, world.api.alarmAt, world.reader.alarmAt];
    late.forEach((end, i) => end(i % 2 ? new Error("late") : true));
    await settled();
    assert.deepEqual([copy(world), world.api.starts.length, world.reader.starts.length, world.api.alarmAt, world.reader.alarmAt], before);
    assert.deepEqual([world.api.data.has("stopping"), world.reader.data.get("lease").over], [false, undefined]);
    assert.deepEqual([world.api.container.running, world.reader.container.running], [true, true]);
    t.mock.restoreAll();
  }
});

test("a look that hangs while the API starts does not keep the alarm from stopping it", async (t) => {
  for (const what of ["interceptOutboundHttp", "setInactivityTimeout", "inspect"]) {
    at(0);
    const world = offline();
    world.api.data.set("looking", { ...OWED });
    world.api.alarmAt = START;
    world.api.container[what] = () => new Promise(() => {});
    const timeIsUp = byHand(t);
    globalThis.scheduler = { wait: async () => {} };
    let isOver = false;
    const ring = world.api.ring().then(() => (isOver = true));
    for (let i = 0; !isOver && i < 60; i++) {
      await settled();
      mock.timers.tick(10_000);
      timeIsUp();
    }
    await ring;
    if (what === "interceptOutboundHttp") assert.equal(world.api.starts.length, 0);
    if (what === "inspect") assert.deepEqual(world.api.sent, []);
    for (let i = 0; world.api.container.running && i < 30; i++) {
      mock.timers.setTime(Math.max(Date.now(), world.api.alarmAt));
      const again = world.api.ring();
      for (let j = 0; j < 60; j++) {
        await settled();
        timeIsUp();
      }
      await again;
    }
    assert.ok(Date.now() <= lease(world).until);
    assert.equal(world.api.container.running, false, what);
    t.mock.restoreAll();
  }
});

test("a yes for a page that comes when its time is over starts and sends nothing", async () => {
  // The answers come to: the gateway, before the body, before the start, after a look at it, before it
  // stays, before its health is checked, and before the page goes in.
  for (let late = 2; late <= 7; late++) {
    at(0);
    const world = await quiet();
    const real = world.env.API.getByName("one");
    let calls = 0;
    world.env.API = {
      getByName: () => ({
        ...real,
        lend: async (...given) => {
          const said = await real.lend(...given);
          if ((calls += 1) === late) mock.timers.setTime(said.stopBy); // no alarm came
          return said;
        },
      }),
    };
    assert.equal((await world.gateway(scrape())).status, 503, String(late));
    const { events, sent, execs } = world.reader;
    assert.deepEqual([calls, pages(world), execs.length], [late, 0, late === 7 ? 1 : 0]);
    if (late <= 3) assert.deepEqual([events, sent], [[], []]);
    if (late === 4) assert.deepEqual([events, sent], [["start", "stay 60000"], []]);
  }
});

test("a use that loses its right during a look at the container sends it nothing", async () => {
  for (const name of ["api", "reader"]) {
    const world = name === "api" ? offline() : await quiet();
    const { inspect } = world[name].container;
    world[name].container.inspect = async function () {
      const info = await inspect.call(this);
      world.periods = bigger(NOTHING_LEFT);
      return info;
    };
    if (name === "api") await assert.rejects(world.prepare());
    else assert.equal((await world.gateway(scrape())).status, 503);
    assert.deepEqual([world[name].starts.length, world[name].sent], [1, []]);
  }
});

test("a price job that may not go on is stopped at the next alarm, also when a run shares its time", async () => {
  for (const shared of [false, true]) {
    at(0);
    const world = offline();
    const job = await pricesRun(world);
    if (shared) assert.equal((await begin(world, KEY)).status, 202);
    if (shared) await muchMore(world); // it goes on for longer than the job
    if (shared) world.unfinished = [RUN];
    assert.equal(lease(world).use, shared ? "other" : "price");
    assert.equal(world.api.alarmAt, START + 30_000);
    await nextLookOnly(world);
    assert.deepEqual([job.signal.aborted, world.api.container.running], [false, true], "it may, so it does");
    assert.equal(world.api.alarmAt, START + 60_000);
    world.periods = bigger({ revision: 3, price: { api: 0, reader: 0 } });
    await nextLookOnly(world);
    assert.equal(job.signal.aborted, true);
    assert.equal(await job.over, "the price job did not finish");
    assert.equal(world.api.data.has("pricing"), false);
    // It is the container that had to stop. The run that was in it goes on in a new one.
    assert.deepEqual(events(world.api), shared ? ["start", "destroy", "start"] : ["start", "destroy"]);
    assert.equal((await world.gateway(price(job.address))).status, 403);
    assert.equal((await world.gateway(scrape())).status, shared ? 200 : 403);
  }
});

test("other work that may not go on stops the API at the next alarm, also when prices share its time", async () => {
  const { price: share } = approvals()[0];
  const pricesOnly = { limits: { gib: 3600, vcpu: share.api + share.reader - 1, gb: 12_000, cost: 30_000_000 } };
  const cases = {
    "a run that was found": true,
    "a run whose list was lost": true,
    "a run that was asked for until all tries were used up": true,
    "a list that is not one": true,
    "a call": true,
    "a call whose answer was lost": true,
    "no run is left": false,
    "a call that was answered": false,
    "nothing was let in": false,
  };
  for (const [what, stops] of Object.entries(cases)) {
    at(0);
    const world = offline();
    const isLook = /run|list/.test(what);
    // A run from before the API slept does not count until the API was asked to go on with it.
    world.api.data.set("looking", { ...OWED, at: isLook ? START + 10_000 : START + 13 * MINUTE });
    const { API } = world;
    let resumed = 0;
    world.API = async function (request, place) {
      if (!request.url.endsWith("/api/unfinished-runs")) return API.call(this, request, place);
      resumed += 1; // before it answers, as the real one does
      if (what === "no run is left") return Response.json([]);
      if (what === "a run that was found") return Response.json([RUN]);
      if (what === "a list that is not one") return Response.json([RUN], { status: 202 });
      throw new Error("the connection broke");
    };
    const job = await pricesRun(world);
    if (isLook) await nextLookOnly(world);
    assert.equal(resumed, isLook ? 1 : 0);
    if (what.includes("used up")) {
      while (world.api.data.has("looking")) await nextLookOnly(world);
      assert.equal(resumed, 20);
    }
    if (/lost|used up|not one/.test(what) && isLook && world.api.data.has("looking")) {
      assert.equal(looking(world).owed, OWED.owed, "a lost answer gives no new right");
    }
    if (what === "a call") {
      await new Promise((reached) => {
        world.reply = () => (reached(), new Promise(() => {}));
        void world.fetch(call("/api/sizes"));
      });
    }
    if (what === "a call whose answer was lost") {
      world.reply = () => { throw new Error("the connection broke"); };
      await refused(await world.fetch(call("/api/sizes")), 503);
    }
    if (what === "a call that was answered") assert.equal((await world.fetch(call("/api/sizes"))).status, 200);
    assert.equal(lease(world).use, "price");
    assert.equal(world.api.container.running, true);
    world.periods = bigger(pricesOnly);
    await nextLookOnly(world);
    assert.deepEqual([world.api.container.running, job.signal.aborted], [!stops, stops], what);
    if (stops) {
      // It is gone for certain, so the next one starts with nothing, and prices go on in it.
      const next = await pricesRun(world);
      await nextLookOnly(world);
      assert.deepEqual([world.api.container.running, next.signal.aborted], [true, false], what);
      next.end(0);
      assert.equal(await next.over, "done");
    }
    job.end(0);
    assert.equal(await job.over, stops ? "the price job did not finish" : "done");
  }
});

test("a list without runs says nothing about a start that came while it was asked for", async () => {
  const { price: share } = approvals()[0];
  const world = offline();
  world.api.data.set("looking", { ...OWED, at: START + 10_000 });
  const job = await pricesRun(world);
  const { API } = world;
  world.API = async function (request, place) {
    if (!request.url.endsWith("/api/unfinished-runs")) return API.call(this, request, place);
    world.reply = () => { throw new Error("the connection broke"); };
    await refused(await begin(world, KEY), 503);
    return Response.json([]);
  };
  await nextLookOnly(world);
  // Its run made time as other work, so ask as if only prices had.
  world.api.data.get("capacity").leases.api.use = "price";
  world.api.data.get("capacity").leases.reader.use = "price";
  const limits = { gib: 3600, vcpu: share.api + share.reader - 1, gb: 12_000, cost: 30_000_000 };
  world.periods = bigger({ limits, used: { gib: 0, vcpu: 0, gb: 0, cost: 0 } });
  await nextLookOnly(world);
  assert.deepEqual([world.api.container.running, job.signal.aborted], [false, true]);
});

test("the price command does not begin once its time is over, and gets what is left just before", async () => {
  for (const [left, begins] of [[1, 1], [0, 0], [-1, 0]]) {
    at(0);
    const world = await quiet();
    await muchMore(world); // so the containers have more time than the job
    const end = Date.now() + 14 * MINUTE;
    const { transactionSync } = world.api.storage;
    // The last answer about the time comes late.
    world.api.storage.transactionSync = (work) => {
      const answer = transactionSync(work);
      if (world.api.data.has("pricing")) mock.timers.setTime(end - left);
      return answer;
    };
    const limits = mock.method(AbortSignal, "timeout");
    const job = world.scheduled();
    if (begins) await job;
    else await assert.rejects(job);
    const all = limits.mock.calls.map((c) => c.arguments[0]);
    limits.mock.restore();
    assert.deepEqual([world.api.execs.length, all.includes(1), all.includes(0)], [begins, Boolean(begins), false]);
    // It had not begun, so nothing has to stop for it.
    assert.deepEqual([world.api.data.has("pricing"), world.api.container.running], [false, true]);
  }
});

test("what a page of a price job needs first ends with that job too, and does not cost others the reader", async (t) => {
  const world = await quiet();
  await muchMore(world);
  const job = await pricesRun(world);
  const end = Date.now() + 14 * MINUTE;
  mock.timers.setTime(end - 1000);
  let limits = mock.method(AbortSignal, "timeout");
  assert.equal((await world.gateway(price(job.address))).status, 200); // starts the reader
  const all = limits.mock.calls.map((c) => c.arguments[0]).filter((ms) => ms !== 10_000);
  limits.mock.restore();
  assert.deepEqual(all, [1000, 1000, 1000], "its health, Chrome's health and the page");

  // Chrome's health takes too long for the job. Another page shares that check, and asks again itself.
  const { exec } = world.reader.container;
  world.reader.container.exec = () => new Promise(() => {});
  const timers = [];
  t.mock.method(AbortSignal, "timeout", (ms) => {
    const one = new AbortController();
    timers.push([ms, () => one.abort(new DOMException("too long", "TimeoutError"))]);
    return one.signal;
  });
  const mine = world.gateway(price(job.address));
  await settled();
  const others = world.gateway(scrape());
  await settled();
  assert.deepEqual(timers.map(([ms]) => ms), [1000]);
  world.reader.container.exec = exec;
  timers[0][1]();
  assert.equal((await mine).status, 503);
  assert.equal((await others).status, 200);
  assert.deepEqual([destroys(world.reader), world.reader.starts.length, world.api.data.has("stopping")], [0, 1, false]);

  // For a page that has the time, the same is a reader that does not work.
  timers.length = 0;
  world.reader.container.exec = () => new Promise(() => {});
  const slow = world.gateway(scrape());
  await settled();
  assert.deepEqual(timers.map(([ms]) => ms), [15_000]);
  world.reader.container.exec = exec;
  timers[0][1]();
  assert.equal((await slow).status, 200);
  assert.deepEqual([destroys(world.reader), world.reader.starts.length], [1, 2]);
  job.end(0);
  assert.equal(await job.over, "done");
});

test("a price job that nobody waits for any more is stopped, not trusted", async () => {
  for (const ask of [
    (world) => nextLookOnly(world),
    async (world) => assert.equal((await world.gateway(scrape())).status, 503),
  ]) {
    at(0);
    const world = offline();
    const job = await pricesRun(world);
    world.api.lose();
    assert.equal((await world.gateway(price(job.address))).status, 403);
    assert.equal(world.api.data.get("pricing"), true);
    await ask(world);
    assert.deepEqual([events(world.api), lease(world).open], [["start", "destroy"], false]);
    assert.equal(world.api.data.has("pricing"), false);
  }

  // The same for one whose end is unknown. While it cannot be stopped it stays shut.
  const world = offline();
  world.api.container.exec = async () => {
    world.destroyFails = "API";
    throw new Error("the connection broke");
  };
  await assert.rejects(world.scheduled(), { message: "the price job did not finish" });
  assert.deepEqual([world.api.data.get("pricing"), world.api.alarmAt], [true, START + 30_000]);
  world.api.lose();
  await closed(world);
  world.destroyFails = false;
  await nextLookOnly(world);
  assert.deepEqual([world.api.container.running, world.api.data.has("pricing"), world.api.data.has("stopping")], [false, false, false]);
});

test("starting the API for prices asks for no unfinished runs, and an owed one is asked for as other work", async () => {
  const world = offline();
  world.unfinished = [RUN];
  await world.scheduled();
  assert.equal(world.api.data.has("looking"), false);
  while (world.api.alarmAt !== null) await nextLookOnly(world);
  assert.deepEqual([atWork(world.api), world.api.starts.length], [[], 1]);

  for (const isAllowed of [true, false]) {
    at(0);
    const owes = offline();
    const { price: share } = approvals()[0];
    const limits = { gib: 3600, vcpu: share.api + share.reader - 1, gb: 12_000, cost: 30_000_000 };
    if (!isAllowed) owes.periods = bigger({ limits }); // prices only
    owes.unfinished = [RUN];
    owes.api.data.set("looking", { ...OWED, at: START + 10_000 });
    const job = await pricesRun(owes);
    assert.deepEqual([owes.api.alarmAt, atWork(owes.api)], [START + 10_000, []]);
    await nextLookOnly(owes);
    assert.deepEqual(atWork(owes.api), isAllowed ? ["/api/unfinished-runs"] : []);
    assert.equal(job.signal.aborted, false);
    job.end(0);
    assert.equal(await job.over, "done");
  }
});

test("only a 200 with a JSON list says which runs are left", async () => {
  const text = JSON.stringify([RUN]);
  const json = { "content-type": "application/json" };
  for (const reply of [
    () => new Response(text, { status: 202, headers: json }),
    () => new Response(text, { status: 206, headers: json }),
    () => new Response(text, { status: 404, headers: json }),
    () => new Response(text, { status: 200, headers: { "content-type": "text/html" } }),
    () => new Response(text, { status: 200, headers: { "content-type": "" } }),
    ...["application/json-patch+json", "application/json-seq", "application/json+x", "text/plain; application/json"].map(
      (type) => () => new Response(text, { status: 200, headers: { "content-type": type } }),
    ),
  ]) {
    for (const owed of [undefined, START - 1]) {
      const world = await warm();
      if (owed) world.api.data.set("looking", { ...looking(world), owed });
      const { API } = world;
      world.API = function (request, place) {
        return request.url.endsWith("/api/unfinished-runs") ? reply() : API.call(this, request, place);
      };
      await nextLook(world);
      assert.deepEqual([looking(world).owed, looking(world).failures], [owed, 1], "neither given nor taken");
      world.api.container.running = false;
      await nextLook(world);
      assert.equal(world.api.starts.length, owed ? 2 : 1);
    }
  }
});

test("the media type of JSON is exact for the API's other answers too, however it is written", async () => {
  for (const [type, status] of [
    ["application/json-seq", 502],
    ["application/json-patch+json", 502],
    ["Application/JSON ; charset=utf-8", 202],
  ]) {
    for (const what of ["preflight", "reply"]) {
      const world = await quiet();
      const real = world[what];
      world[what] = async function (request) {
        const said = what === "reply" ? Response.json({ id: RUN }, { status: 202 }) : await real.call(this, request);
        return new Response(await said.text(), { status: said.status, headers: { "content-type": type } });
      };
      assert.equal((await begin(world, KEY)).status, status);
      assert.equal(Boolean(looking(world)?.owed), status === 202);
    }
  }
});

test("a no to a question that asked for no more time is not asked twice", async () => {
  const world = await quiet();
  world.periods = bigger(NOTHING_LEFT);
  const { transactionSync } = world.api.storage;
  let asked = 0;
  world.api.storage.transactionSync = (work) => ((asked += 1), transactionSync(work));
  await noCapacity(await world.fetch(call("/api/sizes")));
  assert.equal(asked, 1);
});

test("a yes to a start counts only with the id of a run", async () => {
  const json = (body, status = 202) => () => Response.json(body, { status });
  const broken = new ReadableStream({ pull: (to) => to.error(new Error("the connection broke")) });
  for (const reply of [
    () => new Response("accepted", { status: 202 }),
    () => new Response("{", { status: 202, headers: { "content-type": "application/json" } }),
    () => new Response(broken, { status: 202, headers: { "content-type": "application/json" } }),
    json({}),
    json(null),
    json([RUN]),
    json({ id: null }),
    json({ id: [RUN] }),
    json({ id: RUN.toUpperCase() }),
    json({ id: "0f8fad5b-d9cb-469f-a165-70867728950e" }),
    json({ id: "0".repeat(32) }),
    json({ ok: true }, 200),
    json({ id: RUN }, 201),
  ]) {
    const world = await quiet();
    world.reply = reply;
    const response = await begin(world, KEY);
    assert.equal(response.headers.get("x-no-capacity"), null);
    assert.ok([502, 503].includes(response.status));
    await refused(response, response.status);
    assert.deepEqual([looking(world).owed, lookAt(world), slots(world)], [undefined, START + 60_000, 1]);
    world.api.container.running = false;
    await nextLook(world);
    assert.deepEqual([world.api.starts.length, looking(world), world.api.alarmAt], [1, undefined, null]);
  }
  const world = await quiet();
  world.reply = json({ id: RUN, status: "queued" });
  const response = await begin(world, KEY);
  assert.deepEqual([response.status, await response.json()], [202, { id: RUN, status: "queued" }]);
  world.api.container.running = false;
  await nextLook(world);
  assert.equal(world.api.starts.length, 2);
});

test("a reader without an alarm of its own does no work, and the next page sets it", async () => {
  const world = await quiet();
  const { setAlarm } = world.reader.storage;
  world.reader.storage.setAlarm = async () => {
    throw new Error("the write failed");
  };
  for (const lose of [false, true]) {
    if (lose) world.reader.lose();
    await assert.rejects(world.gateway(scrape()));
    assert.deepEqual([world.reader.events, world.reader.sent, world.reader.data.has("lease")], [[], [], false]);
  }
  world.reader.storage.setAlarm = setAlarm;
  world.reader.lose();
  const stop = lease(world, "reader").until - MINUTE;
  assert.equal((await world.gateway(scrape())).status, 200);
  assert.equal(world.reader.alarmAt, stop);
  world.reader.alarmAt = null; // the same time, but its alarm is lost
  world.reader.lose();
  assert.equal((await world.gateway(scrape())).status, 200);
  assert.deepEqual([world.reader.alarmAt, world.reader.starts.length], [stop, 1]);
});

test("time that ran on in a billing period that nobody knows any more keeps all of it closed", async () => {
  const world = await quiet();
  const DAY = 24 * 60 * MINUTE;
  mock.timers.setTime(START + 100 * DAY); // no alarm came, and it ran all the time
  await noCapacity(await world.fetch(call("/api/sizes")));
  assert.deepEqual([world.api.container.running, lease(world).open], [false, false]);
  const { stoppedAt } = lease(world);
  for (const day of [100, 101, 140]) {
    mock.timers.setTime(START + day * DAY);
    said.mock.resetCalls();
    await assert.rejects(world.prepare());
    await assert.rejects(world.scheduled());
    assert.deepEqual(said.mock.calls.map((c) => c.arguments[0]), [
      "no time for other work: not_paid api",
      "no time for price work: not_paid api",
    ]);
    assert.deepEqual([world.api.starts.length, world.api.execs.length, lease(world).stoppedAt], [1, 0, stoppedAt]);
  }
});

test("the API's image and the Worker are given the same build id", () => {
  const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");
  // Comments go, and what is in quotes stays.
  const text = read("../wrangler.jsonc").replace(/("(?:\\.|[^"\\])*")|\/\/.*$/gm, "$1");
  const { vars, containers } = JSON.parse(text);
  const [{ images }] = containers;
  assert.match(vars.STACK_FINDER_BUILD_ID, /^\S+$/);
  assert.equal(images.api.build_vars.STACK_FINDER_BUILD_ID, vars.STACK_FINDER_BUILD_ID);
  assert.equal(vars.CLERK_AUDIENCE, "stack-finder");
  // Only the last stage is what runs.
  const last = read("../../api/Dockerfile").split(/^FROM /m).at(-1);
  assert.match(last, /^ARG STACK_FINDER_BUILD_ID=""$/m);
  assert.match(last, /^ENV STACK_FINDER_BUILD_ID=\$STACK_FINDER_BUILD_ID$/m);
});
