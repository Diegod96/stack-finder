// node --test cloud/test/worker.test.mjs
import assert from "node:assert/strict";
import { generateKeyPairSync } from "node:crypto";
import { register } from "node:module";
import { request as httpRequest } from "node:http";
import { beforeEach, mock, test } from "node:test";
import { DurableObject, listen, offline, settings, token, WorkerEntrypoint } from "./harness.mjs";

const RUN = "0f8fad5bd9cb469fa16570867728950e";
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
        "accept-encoding": "canary",
      };
      const body = method === "POST" ? '{ "a": "é" }' : undefined;
      const person = token();
      const response = await world.fetch(
        call(path, { method, body, headers: { ...dirty, "x-stack-user-token": person } }),
      );
      assert.equal(response.status, path === "/api/runs" ? 202 : 200);
      assert.equal(response.headers.get("cache-control"), "no-store");
      const [health, sent] = world.api.sent;
      assert.deepEqual(Object.fromEntries(health.headers), { authorization: "Bearer from-worker" });
      assert.equal(sent.method, method);
      assert.equal(sent.url, `http://api${path}`);
      assert.deepEqual(Object.fromEntries(sent.headers), {
        authorization: "Bearer from-worker",
        "x-stack-user-token": person,
        ...(method === "POST" && { origin: settings.APP_ORIGIN, "content-type": "application/json" }),
      });
      assert.equal(await sent.text(), body ?? "");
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
      assert.equal(await world.env.API.getByName("one").isVerified(), false);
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
  return Response.json({ ok: true }, { status: pathname === "/api/runs" ? 202 : 200 });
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

  const { put } = world.api.storage;
  const alarmAt = world.api.alarmAt;
  mock.timers.setTime(START + 1000);
  world.api.storage.put = async (key, value) => {
    await put(key, value);
    if (key === "today") world.api.container.running = false;
  };
  await noCapacity(await world.fetch(post("/api/runs")));
  assert.deepEqual([atWork(world.api), world.api.starts.length, world.api.alarmAt], [[], 1, alarmAt]);
});

test("a warm API's refusals wake no reader and plan nothing", async () => {
  const world = await warm();
  world.reply = rules;
  mock.timers.setTime(START + 30_000);
  await world.api.ring(); // the look that follows our own start
  const events = structuredClone(world.api.events);
  for (const one of ASKS) {
    for (const sub of [PEOPLE.stranger, PEOPLE.disabled]) await refused(await ask(world, sub, one), 403);
    const foreign = JSON.stringify(one).match(new RegExp(`p1|${RUN}`));
    const response = await ask(world, PEOPLE.B, one);
    if (foreign) await refused(response, 404);
    else assert.equal(response.status, 200);
  }
  assert.deepEqual(world.api.events, events);
  assert.equal(world.api.alarmAt, null);
  assert.equal(world.api.data.has("looking"), false);
  asleep({ api: world.reader, reader: world.reader });

  assert.equal((await ask(world, PEOPLE.A, ["POST", "/api/runs", { project_id: "p1" }])).status, 202);
  assert.equal(world.api.alarmAt, START + 60_000);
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
  assert.equal(world.api.alarmAt, null);
  return world;
}
const nextLook = async (world) => {
  mock.timers.setTime(world.api.alarmAt);
  await world.api.ring();
};

for (const [why, reply] of Object.entries(unclear)) {
  const start = (world) => ask(world, PEOPLE.stranger, ["POST", "/api/runs", { project_id: "p1" }]);

  test(`when ${why}, a look follows only while the API still runs`, async () => {
    for (const lost of [false, true]) {
      const world = await quiet();
      world.reply = reply;
      await start(world);
      assert.equal(world.api.alarmAt, START + 60_000);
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
    assert.equal(world.api.alarmAt, known.at, "the look is not put off");

    // None are left. The look for the unclear one goes on, but no longer starts the API.
    await nextLook(world);
    assert.equal(world.api.alarmAt, known.at + 30_000);
    world.api.container.running = false;
    await nextLook(world);
    assert.equal(world.api.starts.length, 1);
    assert.equal(world.api.alarmAt, null);
  });
}

// --- Starting, and proving which build runs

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
    "FIRECRAWL_LOCAL_TOKEN",
    "FIRECRAWL_LOCAL_URL",
  ]);
  assert.doesNotMatch(entrypoint.join(" "), /migrate|sh -c/);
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
    world.api.lose();
    await refused(await world.fetch(post("/api/runs")), 503); // not counted
    await world.prepare();
    assert.equal((await world.fetch(post("/api/runs"))).status, 202);
  }
  mock.timers.setTime(START + 30_000);
  await world.api.ring();
  await refused(await world.fetch(post("/api/runs")), 429);
  assert.equal(world.api.alarmAt, null, "a refused run plans nothing");
  mock.timers.setTime(Date.parse("2026-12-29T00:00:00Z"));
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
  assert.equal(world.api.alarmAt, null);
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
  const { alarmAt } = world.api;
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
    assert.equal(world.api.alarmAt, null); // and that was all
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
  while (world.api.alarmAt !== null && rings < 50) {
    mock.timers.setTime(world.api.alarmAt);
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

test("the price job gets only what it needs, and none of its words are logged", async () => {
  const world = offline();
  await world.scheduled();
  const [{ command, options }] = world.api.execs;
  assert.deepEqual(command.slice(-3), ["stack-finder", "prices", "run"]);
  assert.deepEqual(Object.keys(options.env).sort(), [
    "ANTHROPIC_API_KEY",
    "DATABASE_URL",
    "FIRECRAWL_LOCAL_TOKEN",
    "FIRECRAWL_LOCAL_URL",
  ]);
  assert.deepEqual([options.stdout, options.stderr], ["ignore", "ignore"]);
  assert.deepEqual(logged.mock.calls.map((c) => c.arguments), [["prices, exit code 0"]]);
  world.exitCode = 1;
  await assert.rejects(world.scheduled(), { message: "the price job ended with exit code 1" });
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
