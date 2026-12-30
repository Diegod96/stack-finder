// The page's server, the Worker and the API together, over real HTTP: `make check-layers`.
// All on this machine, with new keys, a database of its own and stand-ins for Clerk, pages and AI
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
const LIMIT = { body: 131_072, query: 8_192, token: 4_096 };
const secret = () => randomBytes(24).toString("hex");
const CANARY = `canary${randomBytes(6).toString("hex")}`; // in A's project, and in nothing else

// --- Three layers. Each process gets only its own settings, and no secret as an argument.

const names = {}; // each secret, and what a failure calls it instead
/** A failure is printed, also by CI. It keeps its reason and place, and loses all that is private. */
function safe(error) {
  let text = String(error?.stack ?? error);
  for (const [secret, name] of Object.entries(names)) text = text.replaceAll(secret, `<${name}>`);
  text = text
    .replace(/-----BEGIN[^]*?(-----END[^-]*-----|$)/g, "<key>")
    .replace(/eyJ[\w.-]*/g, "<token>")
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
const test = (name, work) => nodeTest(name, { timeout: 90_000 }, (t) => safely(() => work(t)));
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
  for (const name of ["API_TOKEN", "API_INTERNAL_TOKEN", "READER_TOKEN", "CLERK_SECRET_KEY"]) names[env[name]] = name;

  world = start();
  await within(60, "the Worker's check of the API", world.prepare());
  worker = await listen({ fetch: (request) => ((arrived += 1), world.fetch(request)) });
  next = run("the page", process.execPath, ["--import", STOPS, "node_modules/next/dist/bin/next", "start", "-H", "127.0.0.1", "-p", String(port)], folder("web"), {
    NEXT_TELEMETRY_DISABLED: "1",
    API_URL: worker.url,
    ...Object.fromEntries(["API_TOKEN", "APP_ORIGIN", "CLERK_ISSUER", "CLERK_AUDIENCE", "CLERK_JWT_KEY"].map((name) => [name, env[name]])),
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
  page: { url: PAGE, proof: () => ({}), person: (token) => ({ cookie: `__session=${token}` }) },
  worker: { url: worker.url, proof: () => ({ authorization: `Bearer ${env.API_TOKEN}` }), person: (token) => ({ "x-stack-user-token": token }) },
  api: { url: API, proof: () => ({ authorization: `Bearer ${env.API_INTERNAL_TOKEN}` }), person: (token) => ({ "x-stack-user-token": token }) },
};
const answers = []; // every one, to look for what must not be there
/** `as` is a person's name or a token. A header that is undefined is left out. */
async function ask(hop, path, { as, method = "GET", body, headers = {} } = {}) {
  const { url, proof, person } = HOPS[hop];
  const token = as?.includes(".") ? as : as && (await tell(`token ${as}`));
  const sent = { ...proof(), ...(token && person(token)) };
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
  const answer = { hop, as: as === token ? "a token" : as, path, status: response.status, headers: Object.fromEntries(response.headers), text };
  answers.push(answer);
  assert.match(answer.headers["cache-control"] ?? "", /no-store/, `${hop} ${path}`);
  if (!/^application\/json\b/.test(answer.headers["content-type"])) return answer;
  return { ...answer, json: JSON.parse(text) };
}
const post = (hop, path, body, more) => ask(hop, path, { method: "POST", body, ...more });
function refused(answer, status, why = `${answer.hop} ${answer.path} as ${answer.as}`) {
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
/** Everything outside that was used or paid for, and all that is saved. Asking Clerk is free. */
const work = async () => ({ ...(await tell("calls")), clerk: undefined, ...(await tell("rows")) });
/** What this Worker's own counters say: today's runs of everyone, and of each member. */
const slots = () => [world.api.data.get("today")?.count ?? 0, ...Object.values(world.api.data.get("capacity").members)];
const finished = (id, as = "a") =>
  until(async () => {
    const { json } = await ask("page", `/api/runs/${id}`, { as });
    return json.status !== "running" && json;
  });

// What A makes in the first test, and the others then try to get at.
let project, id, report, start_;

test("A makes a project, starts one run, opens its link again and edits the answer for free", async () => {
  const made = await post("page", "/api/projects", { kind: "description", text: `A Postgres app ${CANARY}` }, { as: "a" });
  assert.equal(made.status, 200);
  project = made.json;
  assert.match(made.text, new RegExp(CANARY)); // so looking for it elsewhere means something

  const sizes = await ask("page", `/api/sizes?project_id=${project.id}&category=database`, { as: "a" });
  assert.equal(sizes.status, 200);
  start_ = { project_id: project.id, category: "database", size: sizes.json[0], needs: [], product_ids: null };
  const started = await post("page", "/api/runs", start_, { as: "a" });
  assert.equal(started.status, 202);
  id = started.json.id;
  const run = await finished(id);
  assert.equal(run.status, "done");
  ({ report } = run);
  const before = await work();
  assert.deepEqual([before.facts, before.explain, before.runs, before.projects], [3, 1, 1, 1]);

  // The link, as on a reload and in another tab: the page itself, and then what it asks for.
  for (const headers of [{}, { rsc: "1" }]) {
    let page = await ask("page", `/?run=${id}`, { as: "a", headers });
    // Next first adds a mark to the address of a part of a page.
    if (headers.rsc) page = await ask("page", page.headers.location, { as: "a", headers });
    assert.equal(page.status, 200);
    assert.equal(page.headers["cache-control"], "no-store");
    assert.ok(!page.text.includes(CANARY));
  }
  assert.deepEqual((await ask("page", `/api/runs/${id}`, { as: "a" })).json.report, report);
  assert.deepEqual((await ask("page", `/api/reports/${id}`, { as: "a" })).json, report);

  // Unchanged needs give the saved ranking. Each edit gives what the API alone gives.
  const same = await post("page", "/api/decide", { report_id: id, size: start_.size }, { as: "a" });
  assert.deepEqual(same.json, report.decision);
  const [need] = report.decision.inputs.needs;
  for (const edit of [
    { size: report.sizes.at(-1) },
    { size: start_.size, needs: [{ id: need.id, level: "not_needed" }] },
  ]) {
    const answer = await post("page", "/api/decide", { report_id: id, ...edit }, { as: "a" });
    assert.equal(answer.status, 200);
    assert.deepEqual(answer.json, (await post("api", "/api/decide", { report_id: id, ...edit }, { as: "a" })).json);
  }
  assert.deepEqual(await work(), before);
});

test("nobody else gets any of it, at any layer, and no work is done for them", async () => {
  const before = await work();
  const size = start_.size;
  const about = (run, of) => [
    ["GET", `/api/runs/${run}`],
    ["GET", `/api/reports/${run}`],
    ["GET", `/api/sizes?project_id=${of}&category=database`],
    ["POST", "/api/decide", { report_id: run, size }],
    ["POST", "/api/decide", { report_id: run, size, tab: "tab-one-0001", turn: 1, hints: { sizes: report.sizes } }],
    ["POST", "/api/runs", { ...start_, project_id: of }],
  ];
  const own = about(id, project.id);
  const unknown = about("0f8fad5bd9cb469fa16570867728950e", "nobodys");
  const open = [
    ...["session", "categories", "products?category=database", "sizes", "reports/demo", "reports/sample"].map((p) => ["GET", `/api/${p}`]),
    ["POST", "/api/projects", { kind: "description", text: "An app" }],
    ["POST", "/api/decide", { report_id: "sample", size }],
  ];
  const seen = ({ status, text, headers }) => [status, text, headers["cache-control"], headers["content-type"]];
  for (const hop in HOPS) {
    for (const [n, [method, path, body]] of own.entries()) {
      const [, otherPath, otherBody] = unknown[n];
      const foreign = await ask(hop, path, { method, body, as: "b" });
      refused(foreign, 404);
      assert.deepEqual(seen(foreign), seen(await ask(hop, otherPath, { method, body: otherBody, as: "b" })));
    }
    for (const [method, path, body] of [...own, ...open]) {
      // Signed in but not a member, and once a member.
      for (const as of ["stranger", "c"]) refused(await ask(hop, path, { method, body, as }), 403);
      const { clerk } = await tell("calls");
      const was = arrived;
      refused(await ask(hop, path, { method, body }), 401);
      // Without the layer's own proof, or with that of the next one, a good session does not help.
      if (hop !== "page")
        for (const proof of [undefined, "", env[hop === "api" ? "API_TOKEN" : "API_INTERNAL_TOKEN"], env.READER_TOKEN])
          refused(await ask(hop, path, { method, body, as: "a", headers: { authorization: proof && `Bearer ${proof}` } }), 401);
      // The cookie is only for the page, and the header is not.
      const token = await tell("token a");
      const misplaced = hop === "page" ? { "x-stack-user-token": token, authorization: `Bearer ${token}` } : { cookie: `__session=${token}` };
      refused(await ask(hop, path, { method, body, headers: misplaced }), 401);
      assert.equal((await tell("calls")).clerk, clerk);
      if (hop === "page") assert.equal(arrived, was);
    }
  }
  refused(await ask("page", `/?run=${id}`), 401);
  assert.deepEqual(await work(), before);
});

test("one batch of hints says what the questions say one by one, and is one call", async () => {
  const before = await work();
  const edit = { report_id: id, size: report.sizes[0], tab: "tab-one-0001", turn: 1 };
  assert.equal((await post("page", "/api/decide", edit, { as: "a" })).status, 200);
  const was = arrived;
  const { status, json } = await post("page", "/api/decide", { ...edit, hints: { sizes: report.sizes } }, { as: "a" });
  assert.deepEqual([status, json.next_page, arrived], [200, null, was + 1]);
  const others = json.hints.filter(({ kind }) => kind === "size");
  assert.deepEqual(others.map(({ about }) => about), report.sizes.slice(1).map(({ name }) => name));
  for (const { about, decision } of others) {
    const size = report.sizes.find(({ name }) => name === about);
    assert.deepEqual(decision, (await post("page", "/api/decide", { report_id: id, size }, { as: "a" })).json);
  }
  assert.deepEqual(await work(), before);
});

/** Tabs of one browser that run the page's own code, without React. Its clock is ours. */
async function browser(use) {
  const jar = { token: await tell("token a") };
  const clock = { now: Date.now() };
  const real = globalThis.fetch;
  const tabs = [];
  globalThis.fetch = (url, init) =>
    String(url).startsWith("/") ? real(PAGE + url, { ...init, headers: { ...init.headers, cookie: `__session=${jar.token}`, ...(init.method === "POST" && { origin: PAGE }) } }) : real(url, init);
  const web = (name) => import(new URL(`../../web/src/${name}.ts`, import.meta.url));
  const { createSession } = await web("session");
  const { createFlow } = await web("flow");
  async function open(run) {
    const api = await import(new URL(`../../web/src/api.ts?tab=${tabs.length}`, import.meta.url));
    const flow = createFlow(api);
    const session = createSession({
      check: api.checkSession,
      owned: flow.readAgain,
      shows: flow.shows,
      forget: (mark) => mark || flow.forget(),
      tell: (message) => tabs.forEach((tab) => tab.session === session || tab.session.heard(message)),
      now: () => clock.now,
    });
    api.guardWith(session.guard);
    flow.subscribe(() => flow.shows() === "draft" && session.tick());
    tabs.push({ session });
    if (run) void flow.resume(run);
    await session.open();
    if (run) await until(() => flow.get().step === "report" || session.get().state === "paused");
    const sees = () => JSON.stringify([flow.get(), flow.draft()]).includes(CANARY);
    return { api, flow, session, sees, why: () => session.get().why ?? session.get().state };
  }
  function pass(ms) {
    clock.now += ms;
    tabs.forEach(({ session }) => session.tick());
  }
  try {
    await use({ jar, clock, open, pass });
  } finally {
    globalThis.fetch = real;
    for (const line of ["session a active", "member a yes", "clerk up", "forget"]) await tell(line);
  }
}

test("the page's own code forgets A as soon as access ends or the sign-in changes", () =>
  browser(async ({ jar, open, pass }) => {
    const before = await work();
    for (const [ends, again, why] of [["session a revoked", "session a active", "signed out"], ["member a no", "member a yes", "not a member"]]) {
      const [one, two] = [await open(id), await open(id)];
      assert.ok(one.sees() && two.sees());
      two.session.hide("hidden");
      await tell(ends);
      pass(30_000);
      await until(() => one.session.get().state === "paused");
      assert.deepEqual([one.why(), one.sees(), two.why(), two.sees()], [why, false, "changed", false]);
      const was = arrived;
      pass(3_600_000);
      assert.equal(arrived, was);
      await two.session.open(); // it was a Resume of nothing, and it is still over
      assert.deepEqual([two.why(), two.sees()], [why, false]);
      await tell(again);
    }

    // B signs in elsewhere in this browser, and this page has not heard of it.
    for (const what of ["an edit", "a draft", "typing on", "Resume"]) {
      jar.token = await tell("token a");
      const page = await open(id);
      if (what === "a draft" || what === "typing on") {
        page.flow.reset();
        page.flow.write(`Another app ${CANARY}`);
      }
      jar.token = await tell("token b");
      const was = arrived;
      if (what === "an edit") await assert.rejects(page.api.decide(id, report.decision.inputs));
      else if (what === "a draft") await page.flow.readProject(page.flow.draft());
      else if (what === "typing on") {
        pass(29_000);
        page.session.touch();
        pass(1000);
        await until(() => page.session.get().state === "paused");
      } else {
        page.session.hide("back");
        await page.session.open();
      }
      assert.deepEqual([page.why(), page.sees(), arrived], ["changed", false, was], what);
      await page.session.open(); // as B
      assert.deepEqual([page.why(), page.flow.get()], ["open", { step: "start" }]);
      void page.flow.resume(id); // A's address, in B's history
      await until(() => page.flow.get().error);
      assert.ok(!page.sees());
    }
    assert.deepEqual(await work(), before); // so no draft of A's was saved for B

    // Nobody pays for a Resume by waking the API, and it says why it shows nothing.
    jar.token = await tell("token a");
    const page = await open(id);
    page.session.hide("idle");
    const { starts } = world.api;
    stopContainer();
    await page.session.open();
    assert.deepEqual([page.why(), world.api.starts.length, world.api.container.running], ["capacity", starts.length, false]);
    await another();
    await page.session.open();
    assert.ok(page.why() === "open" && page.sees());
  }));

test("what a browser makes up does not reach the API", async () => {
  const b = await tell("token b");
  const forged = {
    authorization: `Bearer ${env.API_INTERNAL_TOKEN}`,
    "x-stack-user-token": b,
    "x-stack-owner": "user_b",
    "x-forwarded-host": "evil.test",
    "x-middleware-subrequest": "proxy",
  };
  const a = await tell("token a");
  const mine = await ask("page", `/api/reports/${id}`, { as: a, headers: forged });
  answers.at(-1).as = "a"; // the only raw token that may see anything of A's
  assert.deepEqual(mine.json, report);
  const sent = world.api.sent.at(-1);
  assert.deepEqual(Object.fromEntries(sent.headers), {
    authorization: `Bearer ${env.API_INTERNAL_TOKEN}`,
    "x-stack-user-token": a,
  });
  refused(await ask("page", `/api/reports/${id}`, { as: b, headers: { ...forged, "x-stack-user-token": a } }), 404);
  refused(await ask("page", `/api/reports/${id}`, { headers: { ...forged, "x-stack-user-token": a } }), 401);
  refused(await ask("page", `/api/reports/${id}`, { headers: { cookie: `__session=${a}; __session=${b}` } }), 401);
  for (const hop in HOPS) {
    const decide = (headers, more) => post(hop, "/api/decide", { report_id: "sample", size: start_.size }, { as: "a", headers, ...more });
    for (const origin of [undefined, "null", "https://evil.test", `${PAGE}/`]) refused(await decide({ origin }), 403);
    for (const type of ["text/plain", "application/x-www-form-urlencoded"]) refused(await decide({ "content-type": type }), 415);
    refused(await decide({ "content-encoding": "gzip" }), 415);
    refused(await post(hop, "/api/decide", "{", { as: "a" }), 422);
  }
});

test("addresses that are only for us do not exist for a person", async () => {
  const before = await work();
  const calls = [
    ...["health", "unfinished-runs", "prices", "openapi.json", `runs/${id}/progress-grant`, `runs/${id}/`, "../v2/scrape"].map((p) => ["GET", `/api/${p}`]),
    ["POST", "/api/unfinished-runs"], ["POST", `/api/runs/${id}`], ["DELETE", `/api/runs/${id}`], ["PUT", "/api/projects"], ["GET", "/api/runs"],
  ];
  for (const [method, path] of calls) {
    const was = arrived;
    // Outside /api the page has its own 404.
    if (path.includes("..")) refused(await ask("page", path, { method }), 401);
    else refused(await ask("page", path, { method, as: "a" }), 404);
    assert.equal(arrived, was);
    const sent = world.api.sent.length;
    refused(await ask("worker", path, { method, as: "a" }), 404);
    assert.equal(world.api.sent.length, sent);
    refused(await ask("api", path, { method, as: "a", headers: method === "GET" ? {} : { origin: PAGE, "content-type": "application/json" }, body: method === "GET" ? undefined : "{}" }), 404);
  }
  // The Worker asks this for a person, so the API answers it with both proofs. From outside it is not there.
  for (const hop of ["page", "worker"]) {
    const sent = world.api.sent.length;
    refused(await post(hop, "/api/run-preflight", start_, { as: "a", headers: { "idempotency-key": randomUUID() } }), 404);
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
      assert.equal((await post(hop, "/api/decide", make(body(LIMIT.body)), { as: "a" })).status, 200);
      refused(await post(hop, "/api/decide", make(body(LIMIT.body + 1)), { as: "a" }), 413);
    }
    assert.equal((await ask(hop, query(LIMIT.query), { as: "a" })).status, 200);
    refused(await ask(hop, query(LIMIT.query + 1), { as: "a" }), 413);
  }
  assert.deepEqual(await work(), before);
  // The longest text that may be sent, in the characters that take the most bytes.
  const text = (size) => ({ kind: "description", text: "😀".repeat(size) });
  assert.equal((await post("page", "/api/projects", text(20_000), { as: "a" })).status, 200);
  assert.equal((await post("page", "/api/projects", text(20_001), { as: "a" })).status, 422);
});

// --- One list of tokens, all with our real signature, and the same answer everywhere

const encode = (part) => Buffer.from(typeof part === "string" ? part : JSON.stringify(part)).toString("base64url");
const HEAD = { alg: "RS256", typ: "JWT", cat: "cl_B7d4PD111AAA", kid: "test" };
const claims = () => {
  const now = Math.floor(Date.now() / 1000);
  return { v: 2, iss: env.CLERK_ISSUER, aud: "stack-finder", azp: PAGE, sub: "user_b", sid: "sess_b", iat: now, nbf: now, exp: now + 60 };
};
const signed = (head, body) => tell(`sign ${encode(head)}.${encode(body)}`);
/** With a claim or header field changed. `raw` is put in as it is, for what JSON.stringify cannot say. */
const token = (more = {}, head = {}, raw = "") =>
  signed({ ...HEAD, ...head }, JSON.stringify({ ...claims(), ...more }).replace(/}$/, `${raw}}`));
async function ofLength(size) {
  for (const kid of ["test", "test1", "test12", "test123"])
    for (let pad = size / 2; pad < size; pad++) {
      const text = `${encode({ ...HEAD, kid })}.${encode({ ...claims(), pad: "a".repeat(pad) })}`;
      if (text.length + 1 + 342 === size) return tell(`sign ${text}`);
      if (text.length + 343 > size) break;
    }
  assert.fail(`no token has ${size} characters`);
}

test("the same tokens are good or bad at every layer, before anything is passed on", async (t) => {
  const now = Math.floor(Date.now() / 1000);
  const good = {
    plain: await token(),
    "with sts": await token({ sts: "active" }),
    "with a claim nobody knows": await token({ role: "none", fva: [1, -1] }),
    "without kid": await token({}, { kid: undefined }),
    "dates with a fraction": await token({ iat: now - 0.5, nbf: now - 0.5, exp: now + 60.5 }),
    "v as 2.0": await token({ v: undefined }, {}, ',"v":2.0'),
    "as long as allowed": await ofLength(LIMIT.token),
  };
  for (const name of ["typ", "type", "token_type", "token_use"])
    for (const value of ["session", "session_token"]) good[`${name} ${value}`] = await token({ [name]: value });

  const bad = { "one character too long": await ofLength(LIMIT.token + 1), "not a token": "a.b.c" };
  const plain = await token();
  const [head, body, signature] = plain.split(".");
  Object.assign(bad, {
    "no signature": `${head}.${body}.`,
    "alg none": `${encode({ ...HEAD, alg: "none" })}.${body}.${signature}`,
    "claims of another token": `${head}.${(await token({ sub: "user_a", sid: "sess_a" })).split(".")[1]}.${signature}`,
    "a fourth part": `${plain}.${signature}`,
    "claims that are a list": await signed(HEAD, "[]"),
    "claims that are not JSON": await signed(HEAD, "{"),
  });
  const heads = {
    alg: ["HS256", "RS512", undefined],
    typ: [undefined, null, "at+jwt", "jwt"],
    cat: [undefined, null, "", "cl_B7d4PD222AAA", "cl_b7d4pd111aaa", ["cl_B7d4PD111AAA"]],
    crit: [null, [], ["exp"], ["b64"], "b64"],
  };
  for (const [name, values] of Object.entries(heads))
    for (const value of values) bad[`header ${name} ${JSON.stringify(value)}`] = await token({}, { [name]: value });
  bad["header crit b64, with b64"] = await token({}, { crit: ["b64"], b64: true });
  const kinds = [null, "", "access", "m2m_token", ["session_token"], true];
  const dates = [undefined, null, true, "", [], {}];
  const wrong = {
    v: [undefined, null, 1, 3, "2", true, [2]],
    iss: [undefined, null, "https://other.test.invalid", `${env.CLERK_ISSUER}/`, [env.CLERK_ISSUER]],
    aud: [undefined, null, "other", "", [], ["stack-finder"], ["stack-finder", "other"]],
    azp: [undefined, null, "https://evil.test", `${PAGE}/`, [PAGE]],
    sub: [undefined, null, "", "user_", "mch_b", "user_é", "user_b\n", ["user_b"], 1],
    sid: [undefined, null, "", "sess_", "user_b", "sess_é", "sess_b\n", ["sess_b"], 1],
    sts: [null, "", "pending", "expired", true],
    typ: kinds, type: kinds, token_type: kinds, token_use: kinds,
    exp: [...dates, now - 1, String(now + 60), 0, -1],
    nbf: [...dates, now + 60, now + 60.5, String(now)],
    iat: [...dates, now + 60, now + 60.5, String(now)],
  };
  for (const [name, values] of Object.entries(wrong))
    for (const value of values) bad[`${name} ${JSON.stringify(value)}`] = await token({ [name]: value });
  for (const value of [{ sub: "user_c" }, {}, "user_c", "", false, 0, null]) bad[`act ${JSON.stringify(value)}`] = await token({ act: value });
  // Numbers that JSON allows and JSON.stringify never writes, and two that only Python reads.
  for (const name of ["exp", "nbf", "iat"])
    for (const value of ["1e999", "-1e999", "NaN", "Infinity"]) bad[`${name} ${value}`] = await token({ [name]: undefined }, {}, `,"${name}":${value}`);

  const refusals = {};
  const { clerk } = await tell("calls");
  for (const [why, spoiled] of Object.entries(bad)) {
    const was = arrived;
    const page = await ask("page", "/api/categories", { as: spoiled });
    const passed = arrived - was;
    const sent = world.api.sent.length;
    const direct = await ask("worker", "/api/categories", { as: spoiled });
    const api = await ask("api", "/api/categories", { as: spoiled });
    const got = [passed ? "passed on" : page.status, world.api.sent.length > sent ? "passed on" : direct.status, api.status];
    if (String(got) !== "401,401,401") refusals[why] = got;
  }
  assert.equal((await tell("calls")).clerk, clerk);
  for (const [why, fine] of Object.entries(good)) {
    const got = [];
    for (const hop in HOPS) got.push((await ask(hop, "/api/categories", { as: fine })).status);
    if (String(got) !== "200,200,200") refusals[`good: ${why}`] = got;
  }
  t.diagnostic(`${Object.keys(bad).length} bad and ${Object.keys(good).length} good tokens at 3 layers`);
  assert.deepEqual(refusals, {}, "page, Worker, API");
});

test("a token ends on time, and so does access when Clerk or we say so", async (t) => {
  const now = Math.floor(Date.now() / 1000);
  const short = await token({ exp: now + 2 });
  for (const hop in HOPS) assert.equal((await ask(hop, "/api/categories", { as: short })).status, 200);
  await wait((now + 2) * 1000 - Date.now() + 5);
  for (const hop in HOPS) refused(await ask(hop, "/api/categories", { as: short }), 401);

  // Two good tokens of one session, as when Clerk renews it: each hop gives the end of the one it got.
  for (const exp of [now + 45, now + 58]) {
    const as = await token({ exp });
    for (const hop in HOPS) {
      const { status, json } = await ask(hop, "/api/session", { as });
      assert.deepEqual([status, json], [200, { expires_at: exp }], hop);
    }
  }

  // C is a member for this test only, so that the questions do not count for the others.
  await tell("member c yes");
  const c = await tell("token c");
  const categories = () => ask("page", "/api/categories", { as: c });
  assert.equal((await categories()).status, 200);
  await tell("member c no");
  refused(await categories(), 403); // at once
  await tell("member c yes");
  await tell("session c revoked");
  const from = Date.now();
  let last;
  do {
    await wait(500);
    last = await categories();
  } while (last.status === 200);
  refused(last, 401);
  const took = Date.now() - from;
  t.diagnostic(`an open page lost access ${took} ms after Clerk said so`);
  assert.ok(took < 12_000);

  await tell("session c active");
  assert.equal((await categories()).status, 200);
  await tell("session c revoked");
  refused(await ask("page", "/api/session", { as: c }), 401); // which always asks
  refused(await categories(), 401); // and then the earlier yes is gone
  await tell("session c active");
  assert.equal((await categories()).status, 200);
  await tell("clerk down");
  refused(await ask("page", "/api/session", { as: c }), 503); // from the API, and passed on as it is
  refused(await categories(), 503);
  await tell("clerk up");
  assert.equal((await categories()).status, 200);
  await tell("member c no");
});

// --- What may start the container again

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
/** One case, with a Worker of its own. When it fails it leaves no run, held start or missing member to the next. */
async function alone(work) {
  await another();
  try {
    await work();
    assert.deepEqual(await unfinished(), []);
  } catch (error) {
    const tidy = async () => {
      if (await tell("held")) await tell("fail commit");
      for (const line of ["hang nothing", "member a yes", "later", "stop", "start"]) await tell(line); // which cuts off what hangs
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
/** The container of a run that waits for beta is lost. The next look, and nobody's visit, starts it again, once. */
async function goesOnOnce(run, before, was) {
  await until(async () => (await found()).every((now, n) => now > was[n]));
  await tell("stop");
  stopContainer();
  await tell("hang nothing");
  for (const as of ["a", "b", "stranger"]) refused(await ask("page", `/api/runs/${run}`, { as }), 503);
  refused(await ask("page", `/api/runs/${run}`), 401);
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
  refused(await ask("page", `/api/runs/${run}`, { as: "b" }), 404);
  for (let looks = 0; await look(); looks++) assert.ok(looks < 5);
  assert.equal(looking(), undefined); // so it may sleep
  assert.equal(world.api.starts.length, 2);
}

test("a start that was saved and then refused is never a reason to start the API again", async () => {
  for (const stopped of ["after every look", "before the first look"])
    await alone(async () => {
      const { runs, ...before } = await work();
      await tell("refuse start");
      refused(await post("page", "/api/runs", start_, { as: "a" }), 503);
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

// What A is told when the start ends in each way, and when that answer gets lost.
const ENDS = {
  fail: [503, "The run could not be started. Try again."],
  refuse: [403, undefined],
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
        const starting = post("page", "/api/runs", start_, { as: "a" });
        starting.catch(() => {}); // if this fails before it is awaited
        await until(() => tell("held"));
        await look(); // meanwhile
        assert.deepEqual([asked(), looking().failures, looking().owed], [1, 1, undefined]);
        const pending = await ask("api", "/api/unfinished-runs"); // this is what it was told, not a 500
        assert.deepEqual([pending.status, pending.json], [503, { detail: "A run may be about to start. Ask again." }]);
        if (ends === "refuse") await tell("member a no"); // while it is being saved
        await tell(`${ends === "fail" ? "fail" : "let"} commit`);
        const answer = await starting;
        await tell("member a yes");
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

test("the page's own code starts research once, reads it once for each Resume, and stops when the API sleeps", () =>
  alone(() => browser(async ({ clock, open, pass }) => {
    const before = await work();
    await tell("hang beta");
    const page = await open();
    const { flow, session } = page;
    await flow.readProject(`A Postgres app ${CANARY}`);
    // Compare waits for a check when the page is hidden, so nothing went. Resume does not send it.
    clock.now += 31_000;
    void flow.startRun();
    session.hide("hidden");
    await session.open();
    await until(() => !flow.get().starting);
    await wait(300);
    assert.deepEqual([page.why(), flow.get().step, flow.get().unsure, (await work()).runs], ["open", "setup", false, before.runs]);

    void flow.startRun();
    await until(() => flow.get().run);
    const reads = () => world.api.sent.filter(({ url }) => url.includes("/api/runs/")).length;
    session.hide("hidden");
    await wait(1500); // the next check would have been by now
    let was = reads();
    await session.open();
    await wait(500);
    assert.deepEqual([page.why(), flow.get().step, reads()], ["open", "running", was + 1]);

    // Clerk cannot be asked, as the API itself says. That is no lack of capacity.
    session.hide("hidden");
    await tell("clerk down");
    await session.open();
    assert.equal(page.why(), "unchecked");
    await tell("clerk up");
    await session.open();
    assert.equal(page.why(), "open");

    stopContainer(); // the page finds out by its next check of the run, not of the session
    await until(() => session.get().state === "paused");
    was = arrived;
    await wait(2500);
    pass(3_600_000);
    assert.deepEqual([page.why(), arrived], ["capacity", was]);
    await session.open();
    assert.deepEqual([page.why(), arrived, world.api.starts.length], ["capacity", was + 1, 1]);

    // Our own look starts it again, not Resume.
    for (const line of ["stop", "hang nothing", "start"]) await tell(line);
    await look();
    assert.equal(world.api.starts.length, 2);
    await session.open();
    await until(() => flow.get().step === "report");
    assert.deepEqual([page.why(), page.sees(), (await work()).runs], ["open", true, before.runs + 1]);

    // The API says the same report in the same words, so the page keeps it, and the edits with it.
    const kept = flow.get();
    session.hide("hidden");
    await session.open();
    assert.deepEqual([page.why(), flow.get() === kept], ["open", true]);

    // The Worker sends no start on when nothing runs. So it is sure that none began.
    flow.back();
    const { length } = world.api.sent;
    stopContainer();
    void flow.startRun();
    await until(() => session.get().state === "paused");
    assert.deepEqual([page.why(), world.api.sent.length], ["capacity", length]);
    await another();
    await session.open();
    await until(() => !flow.get().starting);
    const { step, unsure, error } = flow.get();
    assert.deepEqual([step, !!unsure, /did not start/.test(error), (await work()).runs], ["setup", false, true, before.runs + 1]);
  })));

test("a run that did begin starts the API again after it stopped, and is not paid for twice", async () => {
  for (const reply of ["202", "lost"])
    await alone(async () => {
      const before = await work();
      const was = await found();
      await tell("hang beta");
      if (reply === "lost") loseOne();
      const started = await post("page", "/api/runs", start_, { as: "a" });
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

const again = (key, { as = "a", hop = "page", body = start_, headers } = {}) =>
  post(hop, "/api/runs", body, { as, headers: { "idempotency-key": key, ...headers } });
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
    // Nor is it anything of B's: the same key is a start of B's own.
    const made = (await post("page", "/api/projects", { kind: "description", text: "Another Postgres app" }, { as: "b" })).json;
    const other = await again(one, { as: "b", body: { ...start_, project_id: made.id } });
    assert.ok(other.status === 202 && other.json.id !== run);
    assert.equal((await finished(other.json.id, "b")).status, "done");
    assert.deepEqual(slots(), [2, 1, 1]);

    const second = await again(two);
    assert.equal(second.status, 202);
    await finished(second.json.id);
    const full = await work();
    refused(await again(randomUUID()), 429);
    for (const key of [one, one]) {
      const { status, json } = await again(key);
      assert.deepEqual([status, json.id, json.status], [200, run, "done"]);
    }
    assert.deepEqual([await work(), slots()], [full, [3, 2, 1]]);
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
    const owner = "0".repeat(31) + "a"; // A's own, as api/tests/people.py makes it
    for (const hop of ["page", "worker"]) {
      const sent = world.api.sent.length;
      for (const bad of [undefined, "", key.toUpperCase(), key.replaceAll("-", ""), `${key}, ${key}`, "0f8fad5b-d9cb-169f-a165-70867728950e"])
        refused(await again(bad, { hop }), 400);
      assert.equal(world.api.sent.length, sent);
    }
    // The first is A's own start. What a browser adds to it is dropped, and so is not believed.
    const headers = { "x-stack-reservation": `prior:${owner}:${"0".repeat(64)}`, "x-stack-owner": "user_b" };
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
    // The API itself does not believe the Worker about anyone else, or about another request.
    refused(await again(randomUUID(), { hop: "api", headers }), 400);
    assert.equal((await work()).runs, before.runs + 1);
  }));

test("a sleeping or closed service stays that way, whoever asks", async () => {
  const before = await work();
  for (const why of ["asleep", "closed"]) {
    world = start({ open: why !== "closed" });
    for (const as of ["a", "b", "stranger"])
      for (const [method, path, body] of [["GET", `/api/reports/${id}`], ["GET", "/api/session"], ["POST", "/api/runs", start_]]) {
        const answer = await ask("page", path, { method, body, as });
        refused(answer, 503, why);
        assert.ok(!answer.text.includes(id));
      }
    refused(await ask("page", "/api/session"), 401);
    if (why === "closed") {
      await world.scheduled(); // the daily job
      await world.api.ring({ late: true });
    }
    assert.deepEqual([world.api.events, world.api.sent, world.reader.events, world.api.alarmAt], [[], [], [], null]);
  }
  assert.deepEqual(await work(), before);
});

test("an answer that is not the API's is 502, and too many questions are 429", async () => {
  await another();
  await tell("stop"); // the container still counts as running, but nobody answers
  refused(await ask("page", "/api/session", { as: "a" }), 503); // the Worker's own words
  await tell("start");
  const { fetch: real } = world;
  world.fetch = async () => new Response(CANARY, { headers: { "content-type": "text/html" } });
  refused(await ask("page", "/api/session", { as: "a" }), 502); // the page's
  world.fetch = real;
  const stranger = await tell("token stranger");
  const got = new Set();
  const someone = async (n) => {
    for (; n < 130; n += 10) got.add((await ask("page", "/api/categories", { as: stranger })).status);
  };
  await Promise.all(Array.from({ length: 10 }, (_, n) => someone(n)));
  assert.deepEqual([...got].sort(), [403, 429]);
});

test("121 questions at once from two tabs are 120 answers and one 429, and our own calls go on", async (t) => {
  await another();
  const first = await tell("token b");
  const [head, claims] = first.split(".").map((part) => part && Buffer.from(part, "base64url"));
  const other = { ...JSON.parse(claims), sid: "sess_b_2" };
  const tabs = [first, await tell(`sign ${head.toString("base64url")}.${Buffer.from(JSON.stringify(other)).toString("base64url")}`)];
  const wanted = { "/api/categories": 200, "/api/session": 200, "/api/products": 200, [`/api/reports/${id}`]: 404 };
  const paths = Object.keys(wanted);
  for (const hop in HOPS) {
    await tell("forget");
    const began = performance.now();
    const all = Promise.all(Array.from({ length: 121 }, (_, n) => ask(hop, paths[n % 4], { as: tabs[(n >> 2) % 2] })));
    const ours = [];
    for (let n = 0; n < 5; n++) for (const path of ["/api/health", "/api/unfinished-runs"]) ours.push((await ask("api", path)).status);
    const got = await all; // each was also seen to be no-store
    t.diagnostic(`${hop}: ${Math.round(performance.now() - began)} ms`);
    const tooMany = got.filter(({ status }) => status === 429);
    assert.equal(tooMany.length, 1, hop);
    for (const answer of got) if (answer !== tooMany[0]) assert.equal(answer.status, wanted[answer.path], `${hop} ${answer.path}`);
    assert.deepEqual(ours, Array(10).fill(200), hop);
    for (const as of tabs) refused(await ask(hop, "/api/session", { as }), 429);
  }
});

test("the operator deletes A while two tabs show a report and an edit, and B notices nothing", (t) =>
  browser(async ({ jar, open, pass }) => {
    await tell("forget");
    const made = (await post("page", "/api/projects", { kind: "description", text: "Another Postgres app" }, { as: "b" })).json;
    const b = (await post("page", "/api/runs", { ...start_, project_id: made.id }, { as: "b" })).json.id;
    const readB = async () => (await ask("page", `/api/runs/${b}`, { as: "b" })).json;
    const ofB = await until(async () => ((found) => found.status === "done" && found)(await readB()));
    const key = randomUUID();
    await finished((await again(key)).json.id);
    const [one, two] = [await open(id), await open(id)];
    await one.api.decide(id, { ...report.decision.inputs, size: report.sizes.at(-1) });
    two.flow.reset();
    two.flow.write(`Another app ${CANARY}`);
    two.session.hide("hidden");
    assert.ok(one.sees() && two.sees());
    const before = await work();

    const began = performance.now();
    const said = await tell("delete a"); // the real command, while the API runs
    t.diagnostic(`the command took ${Math.round(performance.now() - began)} ms, and A was out after ${Math.round(said.seconds_until_kept_out * 1000)} ms of it`);
    assert.equal(said.did, "deleted");
    const { deleted } = said;
    assert.ok(deleted.reports && deleted.checkpoints && deleted.checkpoint_blobs && deleted.members === 1);
    const after = await work();
    for (const what in before) assert.equal(after[what], before[what] && before[what] - (deleted[what] ?? 0), what);

    for (const hop in HOPS)
      for (const path of ["/api/session", `/api/runs/${id}`, `/api/reports/${id}`, "/api/reports/demo"]) refused(await ask(hop, path, { as: "a" }), 403);
    pass(30_000); // the next check that is due anyway
    await until(() => one.session.get().state === "paused");
    assert.deepEqual([one.why(), one.sees(), two.why(), two.sees()], ["not a member", false, "changed", false]);
    await two.session.open(); // a Resume
    assert.deepEqual([two.why(), two.sees()], ["not a member", false]);
    assert.equal(await tell("member a yes"), "refused");
    assert.equal((await tell("delete a")).did, "nothing, it was done before");

    // Nor may A start anything, also not with the key of the run that is gone. That takes no run of the day.
    const used = slots();
    for (const start of [key, randomUUID()]) refused(await again(start), 403);
    assert.deepEqual(slots(), used);
    // Only this test calls what makes the Worker forget A. The total of the day stays.
    const object = await world.api.object();
    const kept = () => [...world.api.data.keys()].filter((name) => name.startsWith("capacity:start:")).length;
    const starts = kept();
    for (let times = 0; times < 2; times++) await object.forget("0".repeat(31) + "a");
    assert.deepEqual([kept(), slots()], [starts - 1, [2, 1]]);
    refused(await again(key), 403);

    refused(await ask("page", `/api/runs/${id}`, { as: "b" }), 404); // as for a link to nothing
    assert.deepEqual(await readB(), ofB);
    assert.equal((await post("page", "/api/decide", { report_id: b, size: start_.size }, { as: "b" })).status, 200);
    assert.deepEqual((await ask("api", "/api/unfinished-runs")).json, []);
    assert.deepEqual(await work(), after);
    const newer = await again(key, { as: "b", body: { ...start_, project_id: made.id } });
    assert.equal(newer.status, 202);
    assert.equal((await finished(newer.json.id, "b")).status, "done");
    jar.token = await tell("token b");
    const page = await open(b);
    assert.ok(page.why() === "open" && page.flow.get().step === "report" && !page.sees());
  }));

test("no secret and nothing of A's is anywhere it should not be, and everything stops", async (t) => {
  // What any browser can load without signing in.
  const page = await ask("page", "/", { as: "a" });
  const files = [...new Set(page.text.match(/\/_next\/static\/[^"\\]+/g))];
  assert.ok(files.length > 3);
  const loaded = await Promise.all(files.map(async (path) => (await fetch(PAGE + path)).text()));

  await stop();
  assert.equal(await python.ended, 0); // it has dropped its database

  const secrets = [...Object.keys(names).filter((secret) => secret !== CANARY), "PUBLIC KEY"];
  const has = (text, words) => words.filter((word) => text.includes(word)).map((word) => names[word] ?? "something private");
  for (const { hop, path, text, headers } of answers) assert.deepEqual(has(text + JSON.stringify(headers), secrets), [], `${hop} ${path}`);
  for (const { hop, as, text, path } of answers) if (as !== "a") assert.deepEqual(has(text, [CANARY, id, project.id]), [], `${hop} ${path}`);
  // Names of settings that hold no secret: the public key's, and two that Clerk's own code looks for.
  const open_ = /NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY|CLERK_TELEMETRY_(DISABLED|DEBUG)/g;
  for (const text of loaded) assert.deepEqual(has(text.replace(open_, ""), [...secrets, "API_TOKEN", "CLERK_", CANARY]), []);
  const log = noise.join("\n");
  assert.deepEqual(has(log, [...secrets, CANARY, id, project.id, "eyJ", "user_", "sess_"]), []);
  // Nor in what a failure prints.
  const all = [...secrets, env.CLERK_JWT_KEY, API, PAGE, worker.url, CANARY, id, project.id, `eyJ${"a".repeat(50)}.b-_c.d`];
  let failure;
  await safely(() => assert.deepEqual(all, [])).catch((error) => (failure = inspect(error)));
  assert.match(failure, /<API_TOKEN>[^]*<token>/);
  assert.deepEqual(has(failure, [...all.slice(0, -1), "eyJ", "b-_c", "127.0.0.1"].filter((word) => word !== "PUBLIC KEY")), []);
  // Also when only the beginning of an id is left, as at the end of a text that was cut.
  for (const whole of [id, project.id]) {
    const cut = `/api/reports/${whole}`.slice(0, 40);
    await safely(() => assert.deepEqual([cut], [], cut)).catch((error) => (failure = inspect(error)));
    assert.match(failure, /\/api\/reports\/<id>/);
    assert.ok(!failure.includes(whole.slice(0, 12)));
  }
  t.diagnostic(`${answers.length} answers, ${files.length} open files and ${log.length} characters of log were looked through`);
});
