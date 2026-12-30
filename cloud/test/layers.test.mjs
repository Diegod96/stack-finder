// The page's server, the Worker and the API together, over real HTTP: `make check-layers`.
// All on this machine, with new secrets, a database of its own and stand-ins for pages and AI
// (api/tests/serve.py). It needs the built page and Postgres, and fails without them.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { randomBytes, randomUUID } from "node:crypto";
import { once } from "node:events";
import { createServer } from "node:net";
import { createInterface } from "node:readline";
import { after, mock, test as nodeTest } from "node:test";
import { setTimeout as wait } from "node:timers/promises";
import { fileURLToPath } from "node:url";
import { inspect } from "node:util";
import { listen, offline } from "./harness.mjs";

const folder = (path) => fileURLToPath(new URL(`../../${path}`, import.meta.url));
const { PATH, HOME, TMPDIR, DATABASE_URL } = process.env;
const LIMIT = { body: 131_072, query: 8_192 };
const secret = () => randomBytes(24).toString("hex");
const CANARY = `canary${randomBytes(6).toString("hex")}`; // in the project, and in nothing else

// --- Three layers. Each process gets only its own settings, and no secret as an argument.

const names = {}; // each secret, and what a failure calls it instead
/** A failure is printed, also by CI. It keeps its reason and place, and loses all that is private. */
function safe(error) {
  let text = String(error?.stack ?? error);
  for (const [secret, name] of Object.entries(names)) text = text.replaceAll(secret, `<${name}>`);
  text = text
    .replace(/\b(?!file:)\w+:\/\/[^\s"'`,)]+/g, "<address>")
    .replace(/\b\d+\.\d+\.\d+\.\d+(:\d+)?/g, "<address>")
    .replace(/\b[0-9a-f]{12,}/g, "<id>"); // also when something cut it short
  // A new one, because the first also carries what was compared and where it could not connect.
  return Object.assign(new Error(), { stack: text.slice(0, 4000) });
}
const safely = async (work) => {
  try {
    return await work();
  } catch (error) {
    throw safe(error);
  }
};
/** One person asks all of it, so what they asked for in the last test must not count in the next. */
const test = (name, work) =>
  nodeTest(name, { timeout: 90_000 }, (t) => safely(async () => (await tell("forget"), work(t))));
async function within(seconds, what, promise) {
  const over = new AbortController();
  const late = wait(seconds * 1000, undefined, { signal: over.signal }).then(() => assert.fail(`${what} took over ${seconds} s`));
  try {
    return await Promise.race([promise, late]);
  } finally {
    over.abort();
    late.catch(() => {});
  }
}

const processes = [];
const noise = []; // all that any of them logs. Never shown, only looked through at the end
function run(what, command, args, cwd, env) {
  const child = spawn(command, args, { cwd, env: { PATH, HOME, TMPDIR, ...env } });
  child.stderr.on("data", (text) => noise.push(String(text)));
  child.stdin.on("error", () => {}); // it is gone, which `ended` says
  const ended = new Promise((done) => child.on("error", (error) => done(error.code)).on("exit", (code, signal) => done(code ?? signal)));
  const tooSoon = ended.then((how) => assert.fail(`${what} stopped too soon (${how}). Run it by hand to see why`));
  tooSoon.catch(() => {});
  processes.push({ what, child, ended });
  return { child, ended, tooSoon };
}
// Both stop when their input ends, which it also does when this process is killed.
const STOPS = 'data:text/javascript,process.stdin.resume().on("end", () => process.exit())';
let worker;
async function stop() {
  worker?.close();
  for (const { child } of processes) child.stdin.end();
  const all = await Promise.allSettled(
    processes.map(({ what, child, ended }) =>
      within(15, `stopping ${what}`, ended).catch(async (error) => {
        child.kill("SIGINT"); // with this the API still drops its database
        await within(5, what, ended).catch(() => child.kill("SIGKILL"));
        throw error;
      }),
    ),
  );
  for (const { reason } of all) if (reason) throw reason;
}
// A test that never ends would keep this process open after that.
const finish = () => stop().finally(() => setTimeout(() => process.exit(1), 5_000).unref());
after(() => safely(finish));
for (const name of ["log", "info", "warn", "error"]) mock.method(console, name, (...said) => noise.push(said.join(" ")));

let world, env, API, PAGE, python, next, read;
let arrived = 0; // calls that the page's server passed on
const reaching = []; // headers, as they reached the Worker
const start = (more) => offline({ env, apiUrl: API, ...more });
const tell = async (line) => {
  python.child.stdin.write(`${line}\n`);
  return read();
};
async function begin() {
  assert.ok(DATABASE_URL, "Run this through make, which sets DATABASE_URL");
  names[DATABASE_URL] = "DATABASE_URL";
  names[CANARY] = "canary";
  const spare = createServer().listen(0, "127.0.0.1");
  await once(spare, "listening");
  const { port } = spare.address();
  await new Promise((done) => spare.close(done));
  PAGE = `http://127.0.0.1:${port}`;

  python = run("the API", folder("api/.venv/bin/python"), ["-m", "tests.serve", PAGE], folder("api"), { DATABASE_URL });
  const lines = createInterface({ input: python.child.stdout })[Symbol.asyncIterator]();
  read = async () => {
    const line = await within(60, "an answer of the API's process", Promise.race([lines.next(), python.tooSoon]));
    if (line.done) return python.tooSoon;
    try {
      return JSON.parse(line.value);
    } catch {
      assert.fail("the API's process said something that is not JSON"); // the reason would quote it
    }
  };
  const said = await read(); // only once it takes requests
  API = said.url;
  env = { ...said.settings, API_TOKEN: secret(), READER_TOKEN: secret() };
  for (const name of ["API_TOKEN", "API_INTERNAL_TOKEN", "READER_TOKEN"]) names[env[name]] = name;

  world = start();
  await within(60, "the Worker's check of the API", world.prepare());
  worker = await listen({
    fetch: (request) => {
      arrived += 1;
      reaching.push(Object.fromEntries(request.headers));
      return world.fetch(request);
    },
  });
  next = run("the page", process.execPath, ["--import", STOPS, "node_modules/next/dist/bin/next", "start", "-H", "127.0.0.1", "-p", String(port)], folder("web"), {
    NEXT_TELEMETRY_DISABLED: "1",
    API_URL: worker.url,
    ...Object.fromEntries(["API_TOKEN", "APP_ORIGIN"].map((name) => [name, env[name]])),
  });
  let out = "";
  const ready = new Promise((done) => {
    next.child.stdout.on("data", (text) => {
      noise.push(String(text));
      if (/Ready in/.test((out += text))) done();
    });
  });
  // Without a build it says it is ready, and then stops.
  const answers = ready.then(() => fetch(`${PAGE}/api/health`)).catch(() => next.tooSoon);
  await within(60, "starting the page", Promise.race([answers, next.tooSoon]));
}
await safely(async () => {
  try {
    await begin();
  } catch (error) {
    await finish().catch(() => {}); // or what did start would keep this process open
    throw error;
  }
});

// --- How each layer is asked

const HOPS = {
  page: { url: PAGE, proof: () => ({}) },
  worker: { url: worker.url, proof: () => ({ authorization: `Bearer ${env.API_TOKEN}` }) },
  api: { url: API, proof: () => ({ authorization: `Bearer ${env.API_INTERNAL_TOKEN}` }) },
};
const answers = []; // every one, to look for what must not be there
/** A header that is undefined is left out. */
async function ask(hop, path, { method = "GET", body, headers = {} } = {}) {
  const { url, proof } = HOPS[hop];
  const sent = proof();
  if (method === "POST") Object.assign(sent, { origin: PAGE, "content-type": "application/json" });
  // A start has a new key, unless the test says which. To the API itself it must also look checked.
  if (method === "POST" && path === "/api/runs") {
    sent["idempotency-key"] = randomUUID();
    if (hop === "api") sent["x-stack-reservation"] = `new:${"0".repeat(32)}:${"0".repeat(64)}`;
  }
  Object.assign(sent, headers);
  for (const name in sent) if (sent[name] === undefined) delete sent[name];
  const raw = body === undefined || typeof body === "string" || body instanceof ReadableStream;
  const response = await fetch(url + path, {
    method,
    headers: sent,
    body: raw ? body : JSON.stringify(body),
    redirect: "manual",
    duplex: "half",
    signal: AbortSignal.timeout(15_000),
  });
  const text = await response.text();
  const answer = { hop, path, status: response.status, headers: Object.fromEntries(response.headers), text };
  answers.push(answer);
  assert.match(answer.headers["cache-control"] ?? "", /no-store/, `${hop} ${path}`);
  if (!/^application\/json\b/.test(answer.headers["content-type"])) return answer;
  return { ...answer, json: JSON.parse(text) };
}
const post = (hop, path, body, more) => ask(hop, path, { method: "POST", body, ...more });
function refused(answer, status, why = `${answer.hop} ${answer.path}`) {
  assert.equal(answer.status, status, why);
  assert.deepEqual(Object.keys(answer.json), ["detail"], why);
}
async function until(done) {
  for (let tries = 0; tries < 400; tries++) {
    const found = await done();
    if (found) return found;
    await wait(50);
  }
  assert.fail("it took too long");
}
/** Everything outside that was used or paid for, and all that is saved. */
const work = async () => ({ ...(await tell("calls")), ...(await tell("rows")) });
/** The answer to a call that found the service asleep, and so starts it. Nothing was accepted. */
function isStarting(answer) {
  refused(answer, 503);
  assert.deepEqual([answer.headers["x-no-capacity"], answer.headers["retry-after"]], ["1", "5"]);
}
/** What this Worker's own counters say: today's runs, and those of each owner. */
const slots = () => [world.api.data.get("today")?.count ?? 0, ...Object.values(world.api.data.get("capacity").members)];
const finished = (id) =>
  until(async () => {
    const { json } = await ask("page", `/api/runs/${id}`);
    return json.status !== "running" && json;
  });

// What the first test makes, and the others then use.
let project, id, report, start_;

test("a project is read, one run starts, its link opens again and editing the answer is free", async () => {
  const made = await post("page", "/api/projects", { kind: "description", text: `A Postgres app ${CANARY}` });
  assert.equal(made.status, 200);
  project = made.json;
  assert.match(made.text, new RegExp(CANARY)); // so looking for it elsewhere means something

  const sizes = await ask("page", `/api/sizes?project_id=${project.id}&category=database`);
  assert.equal(sizes.status, 200);
  start_ = { project_id: project.id, category: "database", size: sizes.json[0], needs: [], product_ids: null };
  const started = await post("page", "/api/runs", start_);
  assert.equal(started.status, 202);
  id = started.json.id;
  const run = await finished(id);
  assert.equal(run.status, "done");
  ({ report } = run);
  const before = await work();
  assert.deepEqual([before.facts, before.explain, before.runs, before.projects], [3, 1, 1, 1]);

  // The link, as on a reload and in another tab: the page itself, and then what it asks for.
  for (const headers of [{}, { rsc: "1" }]) {
    let page = await ask("page", `/?run=${id}`, { headers });
    // Next first adds a mark to the address of a part of a page.
    if (headers.rsc) page = await ask("page", page.headers.location, { headers });
    assert.equal(page.status, 200);
    assert.equal(page.headers["cache-control"], "no-store");
    assert.ok(!page.text.includes(CANARY));
  }
  assert.deepEqual((await ask("page", `/api/runs/${id}`)).json.report, report);
  assert.deepEqual((await ask("page", `/api/reports/${id}`)).json, report);
  assert.deepEqual((await ask("page", `/api/projects/${project.id}`)).json, project);
  assert.deepEqual((await ask("page", "/api/reports")).json.map((item) => item.id), [id]);

  // Unchanged needs give the saved ranking. Each edit gives what the API alone gives.
  const same = await post("page", "/api/decide", { report_id: id, size: start_.size });
  assert.deepEqual(same.json, report.decision);
  const [need] = report.decision.inputs.needs;
  for (const edit of [
    { size: report.sizes.at(-1) },
    { size: start_.size, needs: [{ id: need.id, level: "not_needed" }] },
  ]) {
    const answer = await post("page", "/api/decide", { report_id: id, ...edit });
    assert.equal(answer.status, 200);
    assert.deepEqual(answer.json, (await post("api", "/api/decide", { report_id: id, ...edit })).json);
  }
  assert.deepEqual(await work(), before);
});

test("nobody gets any of it without the layer's own proof, and what is not there is 404", async () => {
  const before = await work();
  const size = start_.size;
  const about = (run, of) => [
    ["GET", `/api/runs/${run}`],
    ["GET", `/api/reports/${run}`],
    ["GET", `/api/projects/${of}`],
    ["GET", `/api/sizes?project_id=${of}&category=database`],
    ["POST", "/api/decide", { report_id: run, size }],
    ["POST", "/api/decide", { report_id: run, size, tab: "tab-one-0001", turn: 1, hints: { sizes: report.sizes } }],
    ["POST", "/api/runs", { ...start_, project_id: of }],
  ];
  const open = [
    ...["reports", "categories", "products?category=database", "sizes", "reports/demo", "reports/sample"].map((p) => ["GET", `/api/${p}`]),
    ["POST", "/api/projects", { kind: "description", text: "An app" }],
    ["POST", "/api/decide", { report_id: "sample", size }],
  ];
  for (const hop in HOPS)
    for (const [method, path, body] of about("0f8fad5bd9cb469fa16570867728950e", "nobodys")) refused(await ask(hop, path, { method, body }), 404);
  for (const [method, path, body] of [...about(id, project.id), ...open]) {
    // Nothing else that is sent makes up for it, or for that of another layer.
    const stray = { "x-stack-user-token": "a.b.c", cookie: "__session=a.b.c" };
    for (const [hop, others] of [["worker", [env.API_INTERNAL_TOKEN, env.READER_TOKEN]], ["api", [env.API_TOKEN, env.READER_TOKEN]]]) {
      const sent = world.api.sent.length;
      for (const proof of [undefined, "", ...others])
        refused(await ask(hop, path, { method, body, headers: { ...stray, authorization: proof && `Bearer ${proof}` } }), 401);
      assert.equal(world.api.sent.length, sent);
    }
    // The page's server has the proof, so it asks who is calling: never another site's page.
    const was = arrived;
    for (const site of ["cross-site", "same-site"]) refused(await ask("page", path, { method, body, headers: { "sec-fetch-site": site } }), 403);
    assert.equal(arrived, was);
  }
  assert.deepEqual(await work(), before);
});

test("one batch of hints says what the questions say one by one, and is one call", async () => {
  const before = await work();
  const edit = { report_id: id, size: report.sizes[0], tab: "tab-one-0001", turn: 1 };
  assert.equal((await post("page", "/api/decide", edit)).status, 200);
  const was = arrived;
  const { status, json } = await post("page", "/api/decide", { ...edit, hints: { sizes: report.sizes } });
  assert.deepEqual([status, json.next_page, arrived], [200, null, was + 1]);
  const others = json.hints.filter(({ kind }) => kind === "size");
  assert.deepEqual(others.map(({ about }) => about), report.sizes.slice(1).map(({ name }) => name));
  for (const { about, decision } of others) {
    const size = report.sizes.find(({ name }) => name === about);
    assert.deepEqual(decision, (await post("page", "/api/decide", { report_id: id, size })).json);
  }
  assert.deepEqual(await work(), before);
});

/** Tabs of one browser that run the page's own code, without React. */
async function browser(use) {
  const real = globalThis.fetch;
  let tabs = 0;
  globalThis.fetch = (url, init) =>
    String(url).startsWith("/") ? real(PAGE + url, { ...init, headers: { ...init?.headers, ...(init?.method === "POST" && { origin: PAGE }) } }) : real(url, init);
  const { createFlow } = await import(new URL("../../web/src/flow.ts", import.meta.url));
  try {
    await use(async () => createFlow(await import(new URL(`../../web/src/api.ts?tab=${(tabs += 1)}`, import.meta.url))));
  } finally {
    globalThis.fetch = real;
  }
}

test("what a browser makes up does not reach the API", async () => {
  const before = await work();
  const forged = {
    "x-stack-user-token": "a.b.c",
    "x-stack-owner": "canary",
    cookie: "__session=a.b.c",
    "x-forwarded-host": "evil.test",
    "x-middleware-subrequest": "proxy",
  };
  for (const [hop, headers] of [["page", { ...forged, authorization: "Bearer made-up" }], ["worker", forged]]) {
    const mine = await ask(hop, `/api/reports/${id}`, { headers });
    assert.deepEqual(mine.json, report);
    assert.deepEqual(Object.fromEntries(world.api.sent.at(-1).headers), { authorization: `Bearer ${env.API_INTERNAL_TOKEN}` });
    assert.equal(mine.headers["set-cookie"], undefined);
    if (hop === "page") {
      // Nothing that a browser made up was passed on to the Worker either.
      const sent = reaching.at(-1);
      for (const name of Object.keys(forged)) assert.equal(sent[name], undefined, name);
      assert.equal(sent.authorization, `Bearer ${env.API_TOKEN}`);
    }
  }
  for (const hop in HOPS) {
    const decide = (headers, more) => post(hop, "/api/decide", { report_id: "sample", size: start_.size }, { headers, ...more });
    const [wasArrived, wasSent] = [arrived, world.api.sent.length];
    for (const origin of [undefined, "null", "https://evil.test", `${PAGE}/`]) refused(await decide({ origin }), 403);
    if (hop === "page") assert.equal(arrived, wasArrived, hop);
    assert.equal(world.api.sent.length, wasSent, hop);
    for (const type of ["text/plain", "application/x-www-form-urlencoded"]) refused(await decide({ "content-type": type }), 415);
    refused(await decide({ "content-encoding": "gzip" }), 415);
    refused(await post(hop, "/api/decide", "{"), 422);
  }
  assert.deepEqual(await work(), before);
});

test("addresses that are only for us do not exist from outside", async () => {
  const before = await work();
  const calls = [
    ...["session", "health", "unfinished-runs", "prices", "openapi.json", `runs/${id}/progress-grant`, `runs/${id}/`, "../v2/scrape"].map((p) => ["GET", `/api/${p}`]),
    ["POST", "/api/unfinished-runs"], ["POST", `/api/runs/${id}`], ["DELETE", `/api/runs/${id}`], ["PUT", "/api/projects"], ["GET", "/api/runs"],
  ];
  for (const [method, path] of calls) {
    const was = arrived;
    // Outside /api the page has its own 404.
    if (path.includes("..")) assert.equal((await ask("page", path, { method })).status, 404);
    else refused(await ask("page", path, { method }), 404);
    assert.equal(arrived, was);
    const sent = world.api.sent.length;
    refused(await ask("worker", path, { method }), 404);
    assert.equal(world.api.sent.length, sent);
    // The Worker's own calls to these two do reach the API, which is checked below.
    if (!["/api/health", "/api/unfinished-runs"].includes(path))
      refused(await ask("api", path, { method, headers: method === "GET" ? {} : { origin: PAGE, "content-type": "application/json" }, body: method === "GET" ? undefined : "{}" }), 404);
  }
  // Only the Worker asks this, before a start. From outside it is not there.
  for (const hop of ["page", "worker"]) {
    const sent = world.api.sent.length;
    refused(await post(hop, "/api/run-preflight", start_, { headers: { "idempotency-key": randomUUID() } }), 404);
    assert.equal(world.api.sent.length, sent);
  }
  for (const path of ["/api/health", "/api/unfinished-runs"]) {
    assert.equal((await ask("api", path)).status, 200); // as the Worker asks
    refused(await ask("api", path, { headers: { authorization: `Bearer ${env.API_TOKEN}` } }), 401);
  }
  assert.deepEqual(await work(), before);
});

test("each layer has the same limits, to the byte", async () => {
  const before = await work();
  const body = (size) => JSON.stringify({ report_id: "sample", size: start_.size }).padEnd(size);
  const inPieces = (text) => ReadableStream.from([0, 1, 2].map((n) => new TextEncoder().encode(text.slice(n * 50_000, n === 2 ? undefined : (n + 1) * 50_000))));
  const query = (size) => `/api/categories?${"a=".padEnd(size, "b")}`;
  for (const hop in HOPS) {
    for (const make of [(text) => text, inPieces]) {
      assert.equal((await post(hop, "/api/decide", make(body(LIMIT.body)))).status, 200);
      refused(await post(hop, "/api/decide", make(body(LIMIT.body + 1))), 413);
    }
    assert.equal((await ask(hop, query(LIMIT.query))).status, 200);
    refused(await ask(hop, query(LIMIT.query + 1)), 413);
  }
  assert.deepEqual(await work(), before);
  // The longest text that may be sent, in the characters that take the most bytes.
  const text = (size) => ({ kind: "description", text: "😀".repeat(size) });
  assert.equal((await post("page", "/api/projects", text(20_000))).status, 200);
  assert.equal((await post("page", "/api/projects", text(20_001))).status, 422);
});

// --- What starts the container again

const looking = () => world.api.data.get("looking");
/** Lets the next look come, by moving only the Worker's clock. False when none is planned. */
async function look() {
  if (world.api.alarmAt === null) return false;
  mock.timers.enable({ apis: ["Date"], now: world.api.alarmAt });
  try {
    return await world.api.ring();
  } finally {
    mock.timers.reset();
  }
}
const stopContainer = () => {
  world.api.container.running = false;
  world.api.lose();
};
const asked = () => world.api.sent.filter((request) => request.url.endsWith("/api/unfinished-runs")).length;
async function another() {
  world = start();
  await world.prepare();
}
const unfinished = async () => (await ask("api", "/api/unfinished-runs")).json;
/** One case, with a Worker of its own. When it fails it leaves no run or held start to the next. */
async function alone(work) {
  await another();
  try {
    await work();
    assert.deepEqual(await unfinished(), []);
  } catch (error) {
    const tidy = async () => {
      if (await tell("held")) await tell("fail commit");
      for (const line of ["hang nothing", "later", "stop", "start"]) await tell(line); // which cuts off what hangs
      await until(async () => (await unfinished()).length === 0);
    };
    await within(30, "tidying up", tidy()).catch(() => {}); // what went wrong first is what counts
    throw error;
  }
}
/** The API answers one start, but the Worker never hears it. Or the API never gets it. */
function loseOne(what = "answer") {
  const { API: real } = world;
  world.API = async function (request, place) {
    const isStart = new URL(request.url).pathname === "/api/runs";
    if (isStart) world.API = real;
    if (isStart && what === "call") throw new Error("the call was lost");
    const response = await real.call(this, request, place);
    if (isStart) throw new Error("the answer was lost");
    return response;
  };
}
const found = async () => [await tell("found alpha"), await tell("found gamma")];
/** The container of a run that waits for beta is lost. The next look starts it again, once. */
async function goesOnOnce(run, before, was) {
  await until(async () => (await found()).every((now, n) => now > was[n]));
  await tell("stop");
  stopContainer();
  await tell("hang nothing");
  assert.equal(world.api.starts.length, 1);
  await tell("start");
  const facts = (await work()).facts;
  assert.equal(facts, before.facts + 3);
  await look();
  assert.equal(world.api.starts.length, 2);
  const paths = world.api.sent.map((request) => new URL(request.url).pathname);
  assert.deepEqual(paths.slice(-2), ["/api/health", "/api/unfinished-runs"]);

  const done = await finished(run); // only then can looks find nothing left
  assert.equal(done.status, "done");
  const { facts: all, explain, runs, reports } = await work();
  // Only the question that was cut off is asked again.
  assert.deepEqual([all, explain, runs, reports], [facts + 1, before.explain + 1, before.runs + 1, before.reports + 1]);
  for (let looks = 0; await look(); looks++) assert.ok(looks < 5);
  assert.equal(looking(), undefined); // so it may sleep
  assert.equal(world.api.starts.length, 2);
}

test("a start that was saved and then refused is never a reason to start the API again", async () => {
  for (const stopped of ["after every look", "before the first look"])
    await alone(async () => {
      const { runs, ...before } = await work();
      await tell("refuse start");
      refused(await post("page", "/api/runs", start_), 503);
      const { runs: now, ...rest } = await work();
      assert.deepEqual([now, rest], [runs + 1, before]); // it is saved, but did nothing
      assert.equal(looking().owed, undefined);
      assert.ok(looking().asked);
      if (stopped === "before the first look") stopContainer();
      // For a minute nobody can tell whether it will begin after all. That is no reason to keep it either.
      const pending = await ask("api", "/api/unfinished-runs");
      assert.deepEqual([pending.status, pending.json], [503, { detail: "A run may be about to start. Ask again." }]);
      assert.equal(await look(), true);
      assert.deepEqual([looking()?.failures, looking()?.owed], [stopped === "after every look" ? 1 : undefined, undefined]);
      await tell("later");
      let looks = 0;
      while (await look()) {
        assert.ok((looks += 1) < 5);
        assert.equal(looking()?.owed, undefined);
      }
      assert.equal(asked() > 0, stopped === "after every look");
      stopContainer();
      await world.api.ring({ late: true });
      assert.equal(world.api.starts.length, 1); // only ours, in `another`
      assert.deepEqual(await unfinished(), []);
      assert.deepEqual({ ...(await work()), runs }, { ...before, runs });
    });
});

// What the page is told when the start ends in each way, and when that answer gets lost.
const ENDS = {
  fail: [503, "The run could not be started. Try again."],
  let: [202, undefined],
};
for (const reply of ["heard", "lost"])
  for (const [ends, [status, detail]] of Object.entries(ENDS))
    test(`a start gives no right to start the API again until it is saved: ${ends}, and its answer is ${reply}`, () =>
      alone(async () => {
        const before = await work();
        const was = await found();
        if (reply === "lost") loseOne();
        await tell("hang beta"); // so a run that begins is still going when we look
        await tell("hold commit");
        const starting = post("page", "/api/runs", start_);
        starting.catch(() => {}); // if this fails before it is awaited
        await until(() => tell("held"));
        await look(); // meanwhile
        assert.deepEqual([asked(), looking().failures, looking().owed], [1, 1, undefined]);
        const pending = await ask("api", "/api/unfinished-runs"); // this is what it was told, not a 500
        assert.deepEqual([pending.status, pending.json], [503, { detail: "A run may be about to start. Ask again." }]);
        await tell(`${ends === "fail" ? "fail" : "let"} commit`);
        const answer = await starting;
        assert.equal(answer.status, reply === "lost" ? 503 : status);
        if (detail) assert.equal(answer.json.detail === detail, reply === "heard"); // else it is the Worker's
        assert.equal(Boolean(looking().owed), ends === "let" && reply === "heard");

        const listed = await unfinished();
        if (ends === "let") {
          assert.equal(listed.length, 1);
          if (reply === "heard") assert.equal(listed[0], answer.json.id);
          await look();
          assert.ok(looking().owed); // also when its answer was lost, as it is in the list
          return goesOnOnce(listed[0], before, was);
        }
        assert.deepEqual(listed, []);
        stopContainer();
        await look();
        assert.deepEqual([looking(), world.api.alarmAt, world.api.starts.length], [undefined, null, 1]);
        assert.deepEqual(await work(), { ...before, runs: before.runs + 1 }); // it is saved, but did nothing
        await tell("hang nothing");
      }));

test("the page's own code gets through a cold start, starts research once and finds it again", () =>
  alone(() => browser(async (open) => {
    const before = await work();
    world = start(); // asleep
    const flow = await open();
    await flow.readProject(`A Postgres app ${CANARY}`);
    assert.deepEqual([flow.get().step, world.api.starts.length], ["setup", 1]);
    await until(() => flow.get().setup.products.state === "ready");
    const starts = () => world.api.sent.filter(({ url }) => url.endsWith("/api/runs")).length;
    void flow.startRun();
    void flow.startRun(); // pressed twice
    await until(() => flow.get().step === "report");
    const after = await work();
    assert.deepEqual([starts(), after.runs, slots()], [1, before.runs + 1, [1, 1]]);

    // Its link in another tab only reads it.
    const other = await open();
    void other.resume(flow.get().runId);
    await until(() => other.get().step === "report");
    assert.deepEqual(other.get().report, flow.get().report);
    assert.deepEqual([await work(), starts()], [after, 1]);
  })));

test("the first visit to a sleeping service starts it, and a start sent meanwhile is no run until it is sent again", () =>
  alone(async () => {
    const before = await work();
    const key = randomUUID();
    world = start();
    refused(await post("worker", "/api/runs", start_, { headers: { authorization: undefined } }), 401);
    refused(await post("page", "/api/runs", start_, { headers: { "sec-fetch-site": "cross-site" } }), 403);
    assert.deepEqual([world.api.events, world.api.alarmAt], [[], null]);

    isStarting(await again(key));
    await until(async () => {
      const answer = await ask("page", "/api/categories");
      if (answer.status !== 200) isStarting(answer);
      return answer.status === 200;
    });
    assert.deepEqual([world.api.starts.length, slots(), await work()], [1, [0], before]);
    const { status, json } = await again(key);
    assert.equal(status, 202);
    assert.equal((await finished(json.id)).status, "done");
    assert.deepEqual([(await work()).runs, slots()], [before.runs + 1, [1, 1]]);
  }));

test("a run that did begin starts the API again after it stopped, and is not paid for twice", async () => {
  for (const reply of ["202", "lost"])
    await alone(async () => {
      const before = await work();
      const was = await found();
      await tell("hang beta");
      if (reply === "lost") loseOne();
      const started = await post("page", "/api/runs", start_);
      assert.equal(started.status, reply === "202" ? 202 : 503);
      assert.equal(Boolean(looking().owed), reply === "202");
      await look();
      assert.ok(looking().owed); // now it was seen to be working
      const listed = await unfinished();
      assert.equal(listed.length, 1);
      if (reply === "202") assert.equal(listed[0], started.json.id);
      await goesOnOnce(listed[0], before, was);
    });
});

// --- One key is one run

const again = (key, { hop = "page", body = start_, headers } = {}) =>
  post(hop, "/api/runs", body, { headers: { "idempotency-key": key, ...headers } });
/** No answer to a start may look like a refusal from before it was sent, or the page would call it unspent. */
function unclear(answer) {
  refused(answer, 503);
  assert.equal(answer.headers["x-no-capacity"], undefined);
}

test("one key is one run and one of the day's two, at once, again and when the day is used up", () =>
  alone(async () => {
    const before = await work();
    const [one, two] = [randomUUID(), randomUUID()];
    const all = await Promise.all([one, one, one, one].map((key) => again(key)));
    // The others find it, or cannot tell yet. Only one of them began it.
    const begun = all.filter(({ status }) => status === 202);
    assert.equal(begun.length, 1);
    const run = begun[0].json.id;
    for (const answer of all) if (answer !== begun[0]) answer.status === 200 ? assert.equal(answer.json.id, run) : unclear(answer);
    assert.equal((await finished(run)).status, "done");
    const after = await work();
    assert.deepEqual([after.runs, after.facts, after.explain], [before.runs + 1, before.facts + 3, before.explain + 1]);
    assert.deepEqual(slots(), [1, 1]);

    // For something else it is refused, and that says nothing about the first.
    refused(await again(one, { body: { ...start_, product_ids: ["alpha"] } }), 409);
    const second = await again(two);
    assert.equal(second.status, 202);
    await finished(second.json.id);
    const full = await work();
    refused(await again(randomUUID()), 429);
    for (const key of [one, one]) {
      const { status, json } = await again(key);
      assert.deepEqual([status, json.id, json.status], [200, run, "done"]);
    }
    assert.deepEqual([await work(), slots()], [full, [2, 2]]);
  }));

test("a start whose answer was lost after it was saved is found again, and is paid for once", () =>
  alone(async () => {
    const before = await work();
    const key = randomUUID();
    loseOne();
    unclear(await again(key));
    const { status, json } = await again(key);
    assert.equal(status, 200);
    assert.equal((await finished(json.id)).status, "done");
    assert.equal((await again(key)).json.id, json.id);
    const after = await work();
    assert.deepEqual([after.runs, after.facts, after.explain, slots()], [before.runs + 1, before.facts + 3, before.explain + 1, [1, 1]]);
  }));

test("a start that never arrived stays unclear, and never becomes a run later", () =>
  alone(async () => {
    const before = await work();
    const key = randomUUID();
    loseOne("call");
    unclear(await again(key));
    for (let tries = 0; tries < 2; tries++) unclear(await again(key));
    assert.deepEqual([await work(), slots()], [before, [1, 1]]);
    const other = await again(randomUUID()); // which the person asked for as a new one
    assert.equal(other.status, 202);
    await finished(other.json.id);
    assert.deepEqual([(await work()).runs, slots()], [before.runs + 1, [2, 2]]);
  }));

test("nobody outside can say that a start was checked, or send one without one good key", () =>
  alone(async () => {
    const before = await work();
    const key = randomUUID();
    const { owner } = (await post("api", "/api/run-preflight", start_, { headers: { "idempotency-key": key } })).json;
    for (const hop of ["page", "worker"]) {
      const sent = world.api.sent.length;
      for (const bad of [undefined, "", key.toUpperCase(), key.replaceAll("-", ""), `${key}, ${key}`, "0f8fad5b-d9cb-169f-a165-70867728950e"])
        refused(await again(bad, { hop }), 400);
      assert.equal(world.api.sent.length, sent);
    }
    // What a browser adds to a good one is dropped, and so is not believed.
    const headers = { "x-stack-reservation": `prior:${owner}:${"0".repeat(64)}`, "x-stack-owner": "canary" };
    const { status, json } = await again(key, { headers });
    assert.equal(status, 202);
    const sent = world.api.sent.filter(({ url }) => url.endsWith("/api/runs"));
    assert.equal(sent.length, 1);
    assert.match(sent[0].headers.get("x-stack-reservation"), new RegExp(`^new:${owner}:(?!0{64})[0-9a-f]{64}$`));
    assert.equal(sent[0].headers.get("x-stack-owner"), null);
    await finished(json.id);
    // And with the Worker's proof too, one that says it is new changes nothing about an old one.
    headers["x-stack-reservation"] = `new:${owner}:${"0".repeat(64)}`;
    assert.deepEqual([(await again(key, { hop: "worker", headers })).json.id, slots()], [json.id, [1, 1]]);
    // The API itself does not believe the Worker about another request.
    refused(await again(randomUUID(), { hop: "api", headers }), 400);
    assert.equal((await work()).runs, before.runs + 1);
  }));

test("a closed service stays that way, whatever is asked", async () => {
  const before = await work();
  world = start({ open: false });
  for (const [method, path, body] of [["GET", `/api/reports/${id}`], ["GET", "/api/categories"], ["POST", "/api/runs", start_]]) {
    const answer = await ask("page", path, { method, body });
    refused(answer, 503);
    assert.deepEqual([answer.headers["x-no-capacity"], answer.headers["retry-after"]], ["1", undefined]);
    assert.ok(!answer.text.includes(id));
  }
  await world.scheduled(); // the daily job
  await world.api.ring({ late: true });
  assert.deepEqual([world.api.events, world.api.sent, world.reader.events, world.api.alarmAt], [[], [], [], null]);
  assert.deepEqual(await work(), before);
});

test("an answer that is not the API's is 502", async () => {
  await another();
  await tell("stop"); // the container still counts as running, but nobody answers
  refused(await ask("page", "/api/categories"), 503); // the Worker's own words
  await tell("start");
  const { fetch: real } = world;
  world.fetch = async () => new Response(CANARY, { headers: { "content-type": "text/html" } });
  refused(await ask("page", "/api/categories"), 502); // the page's
  world.fetch = real;
});

test("121 questions at once are 120 answers and one 429, and our own calls go on", async (t) => {
  await another();
  const wanted = { "/api/categories": 200, "/api/sizes": 200, "/api/products": 200, "/api/reports/0f8fad5bd9cb469fa16570867728950e": 404 };
  const paths = Object.keys(wanted);
  for (const hop in HOPS) {
    await tell("forget");
    const began = performance.now();
    const all = Promise.all(Array.from({ length: 121 }, (_, n) => ask(hop, paths[n % 4])));
    const ours = [];
    for (let n = 0; n < 5; n++) for (const path of ["/api/health", "/api/unfinished-runs"]) ours.push((await ask("api", path)).status);
    const got = await all; // each was also seen to be no-store
    t.diagnostic(`${hop}: ${Math.round(performance.now() - began)} ms`);
    const tooMany = got.filter(({ status }) => status === 429);
    assert.equal(tooMany.length, 1, hop);
    for (const answer of got) if (answer !== tooMany[0]) assert.equal(answer.status, wanted[answer.path], `${hop} ${answer.path}`);
    assert.deepEqual(ours, Array(10).fill(200), hop);
    refused(await ask(hop, "/api/categories"), 429);
  }
});

test("once the operator deletes the owner, all of it is gone and every layer is closed", async (t) => {
  await another();
  const key = randomUUID();
  await finished((await again(key)).json.id);
  const before = await work();

  const began = performance.now();
  const said = await tell("delete a"); // the real command, while the API runs
  t.diagnostic(`the command took ${Math.round(performance.now() - began)} ms`);
  assert.equal(said.did, "deleted");
  const { deleted } = said;
  assert.ok(deleted.reports && deleted.checkpoints && deleted.checkpoint_blobs && deleted.members === 1);
  const after = await work();
  for (const what in before) assert.equal(after[what], before[what] && before[what] - (deleted[what] ?? 0), what);

  const closed = [
    ["GET", "/api/categories"],
    ["GET", "/api/products?category=database"],
    ["GET", "/api/sizes"],
    ["GET", `/api/sizes?project_id=${project.id}&category=database`],
    ["GET", `/api/runs/${id}`],
    ["GET", `/api/reports/${id}`],
    ["GET", "/api/reports"],
    ["GET", `/api/projects/${project.id}`],
    ["GET", "/api/reports/demo"],
    ["GET", "/api/reports/sample"],
    ["POST", "/api/projects", { kind: "description", text: "Another app" }],
    ["POST", "/api/decide", { report_id: id, size: start_.size }],
    ["POST", "/api/decide", { report_id: "sample", size: start_.size }],
    ["POST", "/api/runs", start_],
  ];
  for (const hop in HOPS)
    for (const [method, path, body] of closed) refused(await ask(hop, path, { method, body }), 503);
  assert.equal((await tell("delete a")).did, "nothing, it was done before");

  // Nothing can be started, also not with the key of the run that is gone. That takes no run of the day.
  const used = slots();
  for (const start of [key, randomUUID()]) unclear(await again(start));
  assert.deepEqual([slots(), await work()], [used, after]);
  // Only this test calls what makes the Worker forget an owner. The total of the day stays.
  const [sent] = world.api.sent.filter(({ url }) => url.endsWith("/api/runs"));
  const [, owner] = sent.headers.get("x-stack-reservation").split(":");
  const object = await world.api.object();
  const kept = () => [...world.api.data.keys()].filter((name) => name.startsWith("capacity:start:")).length;
  for (let times = 0; times < 2; times++) await object.forget(owner);
  assert.deepEqual([kept(), slots()], [0, [1]]);
});

test("no secret and nothing private is anywhere it should not be, and everything stops", async (t) => {
  // The page and its scripts, which hold nothing of anyone's.
  const page = await ask("page", "/");
  const files = [...new Set(page.text.match(/\/_next\/static\/[^"\\]+/g))];
  assert.ok(files.length > 3);
  const loaded = await Promise.all(files.map(async (path) => (await fetch(PAGE + path)).text()));

  await stop();
  assert.equal(await python.ended, 0); // it has dropped its database

  const secrets = Object.keys(names).filter((secret) => secret !== CANARY);
  const has = (text, words) => words.filter((word) => text.includes(word)).map((word) => names[word] ?? "something private");
  for (const { hop, path, text, headers } of answers) assert.deepEqual(has(text + JSON.stringify(headers), secrets), [], `${hop} ${path}`);
  for (const { hop, status, text, path } of answers) if (status >= 400) assert.deepEqual(has(text, [CANARY, id, project.id]), [], `${hop} ${path}`);
  for (const text of loaded) assert.deepEqual(has(text, [...secrets, "API_TOKEN", "CLERK_", CANARY]), []);
  const log = noise.join("\n");
  assert.deepEqual(has(log, [...secrets, CANARY, id, project.id]), []);
  // Nor in what a failure prints.
  const all = [...secrets, API, PAGE, worker.url, CANARY, id, project.id];
  let failure;
  await safely(() => assert.deepEqual(all, [])).catch((error) => (failure = inspect(error)));
  assert.match(failure, /<API_TOKEN>/);
  assert.deepEqual(has(failure, [...all, "127.0.0.1"]), []);
  // Also when only the beginning of an id is left, as at the end of a text that was cut.
  for (const whole of [id, project.id]) {
    const cut = `/api/reports/${whole}`.slice(0, 40);
    await safely(() => assert.deepEqual([cut], [], cut)).catch((error) => (failure = inspect(error)));
    assert.match(failure, /\/api\/reports\/<id>/);
    assert.ok(!failure.includes(whole.slice(0, 12)));
  }
  t.diagnostic(`${answers.length} answers, ${files.length} open files and ${log.length} characters of log were looked through`);
});
