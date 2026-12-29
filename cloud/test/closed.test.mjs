// The operator's command on a shut gate. Without a network, port or container.
// node --test-reporter=tap cloud/test/closed.test.mjs
import assert from "node:assert/strict";
import { register } from "node:module";
import { beforeEach, mock, test } from "node:test";
import { create } from "../src/worker.js";
import { DurableObject, offline, settings, token, WorkerEntrypoint } from "./harness.mjs";

const START = Date.parse("2026-12-28T12:00:00Z");
const MINUTE = 60_000;
const TRY_AGAIN = 30_000;
const PROOF = "canary-proof"; // made up. Who the operator really is, is for the integration to decide
const KEY = "3b241101-e2bb-4255-8caf-4136c566a962";
const RUN = "0f8fad5bd9cb469fa16570867728950e";
const COMMANDS = ["status", "export", "stop"];
const NAMES = ["api", "reader"];
const DENIED = { ok: false, reason: "denied" };
const said = mock.method(console, "error", () => {});
const logged = mock.method(console, "log", () => {});

beforeEach(() => {
  mock.timers.reset();
  mock.timers.enable({ apis: ["Date"], now: START });
  globalThis.scheduler = { wait: async () => {} };
});
const settled = () => new Promise(setImmediate);

const post = (path, body = "{}") =>
  new Request(`https://worker.test${path}`, {
    method: "POST",
    body,
    headers: {
      authorization: "Bearer from-next",
      "x-stack-user-token": token(),
      origin: settings.APP_ORIGIN,
      "content-type": "application/json",
      "idempotency-key": KEY,
    },
  });
const scrape = () =>
  new Request("http://reader.internal/v2/scrape", {
    method: "POST",
    body: "{}",
    headers: { authorization: "Bearer for-reader" },
  });

// Both containers run on paid time, for a run and one of its pages.
async function funded() {
  const world = offline();
  await world.prepare();
  assert.equal((await world.fetch(post("/api/runs"))).status, 202);
  world.unfinished = [RUN];
  assert.equal((await world.gateway(scrape())).status, 200);
  assert.ok(NAMES.every((name) => world[name].container.running && world[name].alarmAt));
  return world;
}

// The next release: the same storage and containers, new objects and a gate that is shut.
const operator = (call, proof) => proof === PROOF;
const gateWith = (operator) => create(DurableObject, WorkerEntrypoint, { open: false, operator });
function shut(world, made = gateWith(operator)) {
  world.api.Class = made.Api;
  world.reader.Class = made.Reader;
  world.fetch = (request) => made.handlers.fetch(request, world.env);
  world.scheduled = () => made.handlers.scheduled({}, world.env);
  world.gateway = (request) => new made.ReaderGateway({}, world.env).fetch(request);
  for (const name of NAMES) world[name].lose();
  world.before = work(world);
  return world;
}
const ask = async (place, command, ...proof) =>
  (await place.object()).operate(command, ...(proof.length ? proof : [PROOF]));

// Everything that a start, a probe, a question, an extension or a piece of work would leave behind.
const work = (world) =>
  NAMES.map((name) => {
    const { events, sent, starts, execs, inspections } = world[name];
    return [events.filter((one) => one !== "destroy"), sent.length, starts.length, execs.length, inspections];
  });
const noWork = (world) => assert.deepEqual(work(world), world.before);
const isOurs = (key) => key === "closed" || key.startsWith("operator");
const records = (place) => structuredClone([...place.data].filter(([key]) => !isOurs(key)));
const audit = (place) => [...place.data].filter(([key]) => key.startsWith("operator:")).map(([, row]) => row);
const refusals = (place) => place.data.get("operator")?.refused ?? {};
const destroys = (place) => place.events.filter((one) => one === "destroy").length;

function byHand(t) {
  const all = [];
  t.mock.method(AbortSignal, "timeout", (ms) => {
    const one = new AbortController();
    all.push(() => one.abort(new DOMException("too long", "TimeoutError")));
    assert.equal(ms, 10_000);
    return one.signal;
  });
  return () => all.splice(0).forEach((end) => end());
}

async function realIndex() {
  const source = `export const DurableObject = globalThis.standIns.DurableObject;
    export const WorkerEntrypoint = globalThis.standIns.WorkerEntrypoint;`;
  globalThis.standIns = { DurableObject, WorkerEntrypoint };
  const hook = `export const resolve = (name, context, next) => name === "cloudflare:workers"
    ? { url: ${JSON.stringify(`data:text/javascript,${encodeURIComponent(source)}`)}, shortCircuit: true }
    : next(name, context);`;
  register(`data:text/javascript,${encodeURIComponent(hook)}`);
  const { default: handlers, ...classes } = await import("../src/index.js");
  return { handlers, ...classes };
}

// Users, the reader's gateway and the daily job, and the two objects behind them.
async function allRefused(world) {
  for (const request of [
    post("/api/runs"),
    ...["operate", "status", "stop", "export"].map((name) => post(`/api/${name}`)),
    new Request("https://worker.test/api/session"), // nobody
  ]) {
    assert.equal((await world.fetch(request)).status, 503);
  }
  assert.equal((await world.gateway(scrape())).status, 403);
  await world.scheduled(); // it does nothing, and says so to nobody
  assert.equal((await (await world.api.object()).fetch(post("/api/runs"))).status, 503);
  await assert.rejects((await world.api.object()).updatePrices());
  await assert.rejects(world.prepare());
  assert.deepEqual(await (await world.api.object()).lend("other", false), { status: 403 });
  assert.equal((await (await world.reader.object()).fetch(scrape())).status, 403);
  noWork(world);
}

// --- Who may

test("what Cloudflare runs has no operator, no queue and no way in, and refuses the command", async () => {
  const real = await realIndex();
  assert.deepEqual(Object.keys(real.handlers).sort(), ["fetch", "scheduled"]);
  const world = shut(await funded(), real);
  for (const name of NAMES) {
    const [was, { alarmAt }] = [records(world[name]), world[name]];
    for (const command of COMMANDS) assert.deepEqual(await ask(world[name], command), DENIED);
    assert.deepEqual([records(world[name]), world[name].alarmAt, destroys(world[name])], [was, alarmAt, 0]);
    assert.deepEqual(
      Object.keys(refusals(world[name])),
      COMMANDS.map((command) => `${command} no_authority`),
    );
  }
  await allRefused(world);
});

test("only a plain yes in time from the operator's own check lets a call through", async (t) => {
  const yes = () => true;
  for (const [why, gate, command, proof] of [
    ["no_authority", { operator: undefined }, "stop", PROOF],
    ["no_authority", { operator: true }, "stop", PROOF],
    ["no_authority", { operator: yes }, "stop", undefined],
    ["no_authority", { operator: yes }, "stop", null],
    ["not_allowed", { operator }, "stop", "canary-wrong"],
    ["not_allowed", { operator: () => "true" }, "stop", PROOF],
    ["not_allowed", { operator: async () => 1 }, "stop", PROOF],
    ["authority_failed", { operator: () => assert.fail("canary-words") }, "stop", PROOF],
    ["authority_failed", { operator: async () => assert.fail("canary-words") }, "stop", PROOF],
    ["no_command", { operator: yes }, "start", PROOF],
    ["no_command", { operator: yes }, "canary-command", PROOF],
    ["no_command", { operator: yes }, { toString: () => "stop" }, PROOF],
    ["no_command", { operator: yes }, undefined, PROOF],
    ["gate_open", { open: true, operator: yes }, "stop", PROOF],
  ]) {
    const made = create(DurableObject, WorkerEntrypoint, { open: false, ...gate });
    const world = shut(await funded(), made);
    for (const name of NAMES) {
      const [was, { alarmAt }] = [records(world[name]), world[name]];
      for (let times = 1; times <= 2; times++) {
        assert.deepEqual(await (await world[name].object()).operate(command, proof), DENIED, why);
        const kind = `${command === "stop" ? command : "unknown"} ${why}`;
        assert.deepEqual(refusals(world[name]), { [kind]: { times, first: START, last: START } });
      }
      assert.deepEqual([records(world[name]), world[name].alarmAt, destroys(world[name])], [was, alarmAt, 0]);
      assert.ok(!world[name].data.has("closed"));
    }
    noWork(world);
  }

  // One that says yes too late.
  let answer;
  const slow = () => new Promise((yes) => (answer = yes));
  const world = shut(await funded(), gateWith(slow));
  const timeIsUp = byHand(t);
  const asked = ask(world.api, "stop");
  await settled();
  timeIsUp();
  assert.deepEqual(await asked, DENIED);
  answer(true);
  await settled();
  assert.deepEqual([destroys(world.api), world.api.data.has("closed")], [0, false]);
  assert.deepEqual(Object.keys(refusals(world.api)), ["stop authority_failed"]);
});

test("the operator's check hears which object and command, for each call anew", async () => {
  const heard = [];
  const some = (call, proof) => {
    heard.push({ ...call, proof });
    return call.object === "api" && call.command === "status";
  };
  const world = shut(await funded(), gateWith(some));
  assert.equal((await ask(world.api, "status")).ok, true);
  assert.deepEqual(await ask(world.api, "stop"), DENIED);
  assert.deepEqual(await ask(world.reader, "status"), DENIED);
  assert.deepEqual(heard, [
    { object: "api", command: "status", proof: PROOF },
    { object: "api", command: "stop", proof: PROOF },
    { object: "reader", command: "status", proof: PROOF },
  ]);
});

test("nobody else gets in before, while and after it stops", async () => {
  const world = shut(await funded());
  await allRefused(world);
  world.destroyFails = true;
  for (const name of NAMES) assert.equal((await ask(world[name], "stop")).ok, false);
  await allRefused(world);
  world.destroyFails = false;
  for (const name of NAMES) assert.equal((await ask(world[name], "stop")).ok, true);
  await allRefused(world);
  for (const name of NAMES) assert.equal(world[name].alarmAt, null);
});

// --- What is written down

test("each call has one row, a refusal only a count, and neither holds a word that was given", async () => {
  const world = shut(await funded());
  for (const name of NAMES) {
    for (const command of ["status", "stop", "stop", "export"]) {
      assert.equal((await ask(world[name], command)).ok, true);
    }
    for (let i = 0; i < 50; i++) await ask(world[name], `canary-${i}`, `canary-${i}`);
    const row = (command) => ({ command, at: START, outcome: "answered", ended: START });
    assert.deepEqual(audit(world[name]), ["status", "stop", "stop", "export"].map(row));
    const refused = { "unknown no_command": { times: 50, first: START, last: START } };
    assert.deepEqual(world[name].data.get("operator"), { calls: 4, refused });
    assert.deepEqual((await ask(world[name], "export")).audit, { calls: 5, refused: 50 });
  }
});

test("without a trustworthy audit nothing is done", async () => {
  const spoil = {
    "it cannot write": ({ storage }) => (storage.kv.put = () => assert.fail("canary-words")),
    "it does not keep what is written": ({ storage }) => (storage.kv.put = () => {}),
    "it keeps something else": ({ storage }) => {
      const { put } = storage.kv;
      storage.kv.put = (key, value) => put(key, value.command ? { ...value, command: "other" } : value);
    },
    "the count is gone": ({ data }) => data.delete("operator"),
    "the last row is gone": ({ data }) => data.delete("operator:000001"),
    "the next row is there": ({ data }) => data.set("operator:000002", {}),
    "it is not what was written": ({ data }) => data.set("operator", { calls: "1", refused: {} }),
    "its refusals are not": ({ data }) =>
      data.set("operator", { calls: 1, refused: { a: { times: "canary" } } }),
  };
  for (const [what, how] of Object.entries(spoil)) {
    const world = shut(await funded());
    for (const name of NAMES) {
      assert.equal((await ask(world[name], "status")).ok, true);
      how(world[name]);
      const [was, { alarmAt }] = [structuredClone(world[name].data), world[name]];
      for (const command of COMMANDS) {
        assert.deepEqual(await ask(world[name], command), { ok: false, reason: "audit" }, what);
      }
      assert.deepEqual(world[name].data, was, what);
      assert.deepEqual([world[name].alarmAt, destroys(world[name])], [alarmAt, 0], what);
      // Whoever may not ask still hears nothing else.
      assert.deepEqual(await ask(world[name], "stop", "canary-wrong"), DENIED);
    }
  }
});

test("a call whose end cannot be written down is no success, and stays there as begun", async () => {
  const world = shut(await funded());
  for (const name of NAMES) {
    const { kv } = world[name].storage;
    const { put } = kv;
    kv.put = (key, value) => (value.ended ? assert.fail("canary-words") : put(key, value));
    for (const command of COMMANDS) {
      assert.deepEqual(await ask(world[name], command), { ok: false, reason: "audit" });
    }
    kv.put = put;
    assert.deepEqual(audit(world[name]).map(({ outcome }) => outcome), ["begun", "begun", "begun"]);
    assert.equal((await ask(world[name], "status")).shutdown, "drained"); // it did stop
  }
});

test("asking can fill the audit up, but not for stops", async () => {
  const world = shut(await funded());
  const { data } = world.api;
  const last = (calls) => {
    data.set("operator", { calls, refused: {} });
    data.set(`operator:${String(calls).padStart(6, "0")}`, { command: "status", at: START });
  };
  last(8999);
  assert.equal((await ask(world.api, "status")).ok, true);
  assert.deepEqual(await ask(world.api, "status"), { ok: false, reason: "audit" });
  assert.deepEqual(await ask(world.api, "export"), { ok: false, reason: "audit" });
  assert.equal((await ask(world.api, "stop")).ok, true);
  last(9999);
  assert.equal((await ask(world.api, "stop")).ok, true);
  assert.deepEqual(await ask(world.api, "stop"), { ok: false, reason: "audit" });
});

// --- Looking

test("status and export tell the state, alarms and counters, and change nothing", async () => {
  const world = shut(await funded());
  for (const name of NAMES) {
    const [was, { alarmAt }] = [records(world[name]), world[name]];
    for (const command of ["status", "export"]) {
      const answer = await ask(world[name], command);
      const { ok, object, gate, at, running, shutdown, closed, alarms } = answer;
      assert.deepEqual(
        { ok, object, gate, at, running, shutdown, closed, alarms },
        {
          ok: true,
          object: name,
          gate: { open: false, revision: 1 },
          at: START,
          running: true,
          shutdown: "not_asked",
          closed: null,
          alarms: { set: alarmAt, isRetry: false, saved: null },
        },
      );
    }
    assert.deepEqual([records(world[name]), world[name].alarmAt, destroys(world[name])], [was, alarmAt, 0]);
    assert.ok(!world[name].data.has("closed"));
  }
  noWork(world);

  const kept = world.api.data.get("capacity");
  const { counters } = await ask(world.api, "status");
  assert.deepEqual(counters.today, world.api.data.get("today") ?? null);
  for (const name of NAMES) {
    const { epoch, until, paid, open, use, stoppedAt = null } = kept.leases[name];
    assert.deepEqual(counters.book.leases[name], { epoch, until, paid, open, use, stoppedAt });
  }
  assert.deepEqual(counters.book.periods.map(({ spent }) => spent), kept.periods.map(({ spent }) => spent));
  assert.equal(counters.looking.at, world.api.data.get("looking").at);
  const whole = await ask(world.api, "export");
  assert.deepEqual(whole.counters.book.periods, kept.periods);
  assert.deepEqual(whole.withheld, { members: 1, starts: 1, deletedMembers: 0 });
  const { epoch, until, stopBy } = world.reader.data.get("lease");
  assert.deepEqual((await ask(world.reader, "status")).counters.lease, { epoch, until, stopBy, over: null });
});

test("no answer, row or log holds a person, key, digest, build, password or proof", async () => {
  said.mock.resetCalls();
  logged.mock.resetCalls();
  const world = await funded();
  const { members } = world.api.data.get("capacity");
  const secrets = [
    ...[PROOF, KEY, RUN, world.owner, "canary", "user_a", "capacity:start"],
    ...Object.values(settings),
    ...Object.keys(members),
    ...[...world.api.data.keys()].flatMap((key) => key.split(":").slice(2)),
  ];
  // Also when something put them where a count belongs.
  const book = world.api.data.get("capacity");
  book.leases.api.use = "canary-use";
  book.periods[0].spent.other = "canary-spent";
  world.api.data.set("capacity", book);
  world.api.data.set("today", { day: "canary-day", count: 1, extra: "canary-extra" });
  world.api.data.set("lent", ["canary-lent"]);
  world.reader.data.set("lease", { epoch: "canary-epoch", until: 1, stopBy: 1, by: "canary-id" });
  shut(world);
  world.destroyFails = true;
  const answers = [];
  for (const name of NAMES) {
    for (const command of [...COMMANDS, "canary-command"]) answers.push(await ask(world[name], command));
  }
  assert.equal(answers[0].counters.today.day, "unavailable");
  assert.equal(answers[0].counters.lent, "unavailable");
  assert.equal(answers[4].counters.lease.epoch, "unavailable");
  const ours = NAMES.flatMap((name) => [...world[name].data].filter(([key]) => isOurs(key)));
  const logs = [said, logged].flatMap(({ mock }) => mock.calls.map((call) => call.arguments));
  const all = JSON.stringify([answers, ours, logs]);
  for (const secret of secrets) assert.ok(!all.includes(secret), secret);
});

test("what cannot be read is called unavailable, never drained", async () => {
  for (const name of NAMES) {
    const world = shut(await funded());
    const place = world[name];
    assert.equal((await ask(place, "stop")).shutdown, "drained");
    const look = async () => (await ask(place, "status")).shutdown;

    const { getAlarm } = place.storage;
    place.storage.getAlarm = async () => assert.fail("canary-words");
    assert.equal(await look(), "unavailable");
    place.storage.getAlarm = getAlarm;

    place.container.running = undefined;
    assert.equal(await look(), "unavailable");
    assert.equal((await ask(place, "status")).running, "unavailable");
    place.container.running = true; // whatever was confirmed before
    assert.equal(await look(), "not_confirmed");
    place.container.running = false;

    const closed = place.data.get("closed");
    for (const bad of ["canary", null, { ...closed, confirmed: "yes" }, { ...closed, saved: undefined }]) {
      place.data.set("closed", bad);
      assert.equal(await look(), "unavailable");
    }
    place.data.set("closed", { ...closed, revision: 2 });
    assert.equal(await look(), "not_confirmed");
    place.data.set("closed", closed);
    assert.equal(await look(), "drained");

    const { get } = place.storage.kv;
    place.storage.kv.get = (key) => (isOurs(key) ? get(key) : assert.fail("canary-words"));
    assert.deepEqual(await ask(place, "export"), { ok: false, reason: "failed" });
    assert.equal(audit(place).at(-1).outcome, "failed");
  }
});

// --- Stopping

test("a stop saves and cancels the alarm, and leaves every record of time and runs as it was", async () => {
  const world = shut(await funded());
  for (const name of NAMES) {
    const [was, { alarmAt }] = [records(world[name]), world[name]];
    const answer = await ask(world[name], "stop");
    assert.deepEqual([answer.ok, answer.shutdown, answer.running], [true, "drained", false]);
    assert.deepEqual(answer.closed, { revision: 1, since: START, tries: 1, confirmed: START });
    assert.deepEqual(answer.alarms, { set: null, isRetry: false, saved: [alarmAt] });
    assert.deepEqual([records(world[name]), world[name].alarmAt, destroys(world[name])], [was, null, 1]);
  }
  noWork(world);
});

test("an old alarm and its repeats do nothing after a stop, also for a new object and release", async () => {
  const real = await realIndex();
  const world = shut(await funded());
  const due = Math.max(...NAMES.map((name) => world[name].alarmAt));
  for (const name of NAMES) assert.equal((await ask(world[name], "stop")).ok, true);
  const was = NAMES.map((name) => structuredClone(world[name].data));
  for (const release of [undefined, real]) {
    shut(world, release);
    for (const later of [0, MINUTE, 2 * MINUTE, 24 * 60 * MINUTE]) {
      mock.timers.setTime(due + later);
      for (const name of NAMES) {
        await world[name].ring({ late: true });
        await world[name].ring({ late: true }); // its repeat
        world[name].lose();
        await world[name].ring({ late: true });
        assert.equal(await world[name].ring(), false);
      }
    }
  }
  assert.deepEqual(NAMES.map((name) => world[name].data), was);
  for (const name of NAMES) assert.deepEqual([world[name].alarmAt, destroys(world[name])], [null, 1]);
});

test("before a stop is asked for, the shut gate does what it always did", async () => {
  const world = shut(await funded());
  mock.timers.setTime(world.reader.alarmAt);
  for (const name of NAMES) await ask(world[name], "status");
  await world.reader.ring();
  assert.deepEqual([world.reader.container.running, world.reader.data.has("lease")], [false, false]);
  mock.timers.setTime(world.api.data.get("capacity").leases.api.until);
  await world.api.ring();
  assert.equal(world.api.container.running, false);
  assert.equal(world.api.data.get("capacity").leases.api.open, false);
  assert.ok(NAMES.every((name) => !world[name].data.has("closed")));
});

test("a stop that fails, hangs or says too little is not drained, and is tried until it is", async (t) => {
  for (const name of NAMES) {
    for (const how of ["fails", "hangs", "says it did", "ends late"]) {
      mock.timers.setTime(START);
      const world = shut(await funded());
      const place = world[name];
      const { container } = place;
      const { destroy } = container;
      const [was, { alarmAt }] = [records(place), place];
      let finish;
      container.destroy = () => {
        place.events.push("destroy");
        if (how === "fails") return Promise.reject(new Error("canary-words"));
        return how === "says it did" ? Promise.resolve() : new Promise((done) => (finish = done));
      };
      const timeIsUp = byHand(t);
      const inTime = async (asked) => {
        await settled();
        timeIsUp();
        return asked;
      };

      const answer = await inTime(ask(place, "stop"));
      assert.deepEqual([answer.ok, answer.shutdown], [false, "not_confirmed"], how);
      assert.equal(answer.closed.confirmed, null);
      const retry = START + TRY_AGAIN;
      assert.deepEqual(answer.alarms, { set: retry, isRetry: true, saved: [alarmAt] });
      assert.equal(audit(place)[0].outcome, "not_confirmed");

      // The duty outlives the object, and a release that knows no operator.
      shut(world, gateWith(undefined));
      mock.timers.setTime(retry);
      await inTime(place.ring());
      assert.deepEqual([place.alarmAt, destroys(place)], [retry + TRY_AGAIN, 2]);
      shut(world);
      const again = await inTime(ask(place, "stop"));
      assert.deepEqual([again.shutdown, again.closed.tries], ["not_confirmed", 3]);
      assert.deepEqual(again.alarms.saved, [alarmAt]);

      if (how === "ends late") {
        // It is gone, but nobody heard that in time, so it takes one more try to say so.
        container.running = false;
        finish();
        await settled();
        assert.equal((await ask(place, "status")).shutdown, "not_confirmed");
      }
      container.destroy = destroy;
      mock.timers.setTime(place.alarmAt);
      const confirmed = Date.now();
      await place.ring();
      const done = await ask(place, "status");
      assert.deepEqual([done.shutdown, done.closed.confirmed, done.alarms.set], ["drained", confirmed, null]);
      assert.deepEqual([records(place), done.alarms.saved], [was, [alarmAt]]);
      noWork(world);
      t.mock.restoreAll();
    }
  }
});

test("a repeated stop, and one of a cold or new object, starts nothing and writes only its row", async () => {
  const world = shut(offline());
  for (const name of NAMES) {
    const place = world[name];
    const first = await ask(place, "stop");
    assert.deepEqual([first.ok, first.shutdown, first.alarms.saved], [true, "drained", []]);
    const closed = structuredClone(place.data.get("closed"));
    for (let i = 1; i <= 3; i++) {
      mock.timers.setTime(START + i * MINUTE);
      place.lose();
      assert.deepEqual((await ask(place, "stop")).closed, first.closed);
    }
    assert.deepEqual([place.data.get("closed"), place.alarmAt, destroys(place)], [closed, null, 0]);
    assert.equal(audit(place).length, 4);
    assert.deepEqual(records(place), []);
    mock.timers.setTime(START);
  }
  noWork(world);
});

test("one that runs after all, or gets a new alarm, is stopped and saved again", async () => {
  const world = shut(await funded());
  for (const name of NAMES) {
    const place = world[name];
    const { alarmAt } = place;
    await ask(place, "stop");
    // A release from before this one knows nothing of the procedure.
    place.container.running = true;
    place.alarmAt = START + 5 * MINUTE;
    assert.equal((await ask(place, "status")).shutdown, "not_confirmed");
    mock.timers.setTime(START + MINUTE);
    const answer = await ask(place, "stop");
    assert.deepEqual([answer.shutdown, answer.closed.confirmed], ["drained", START + MINUTE]);
    assert.deepEqual(answer.alarms.saved, [alarmAt, START + 5 * MINUTE]);

    place.container.running = true;
    await place.ring({ late: true });
    assert.deepEqual([place.container.running, place.alarmAt], [false, null]);
    mock.timers.setTime(START);
  }
});

test("stops that come together share one try, and each has its row", async () => {
  const world = shut(await funded());
  for (const name of NAMES) {
    const { container } = world[name];
    const { destroy } = container;
    container.destroy = async () => {
      await settled();
      await destroy.call(container);
    };
    const answers = await Promise.all([1, 2, 3].map(() => ask(world[name], "stop")));
    assert.deepEqual(answers.map(({ shutdown }) => shutdown), ["drained", "drained", "drained"]);
    assert.deepEqual([destroys(world[name]), audit(world[name]).length], [1, 3]);
  }
});

test("when the procedure cannot be written down it still stops, and does not say drained", async () => {
  const spoil = {
    "an unreadable record": (place) => place.data.set("closed", "canary"),
    "more alarms than it can keep": (place) => {
      const saved = Array.from({ length: 100 }, (_, i) => i);
      place.data.set("closed", { revision: 1, since: 1, tries: 1, saved, retry: null, confirmed: null });
    },
    "no alarm can be read": (place) => (place.storage.getAlarm = async () => assert.fail("canary-words")),
    "it is not kept": (place) => {
      const { put } = place.storage.kv;
      place.storage.kv.put = (key, value) => (key === "closed" ? assert.fail("no") : put(key, value));
    },
  };
  for (const [what, how] of Object.entries(spoil)) {
    for (const name of NAMES) {
      const world = shut(await funded());
      const place = world[name];
      const { alarmAt } = place;
      how(place);
      const was = structuredClone(place.data.get("closed"));
      const answer = await ask(place, "stop");
      assert.deepEqual([answer.ok, place.container.running, place.alarmAt], [false, false, alarmAt], what);
      assert.notEqual(answer.shutdown, "drained", what);
      assert.deepEqual(place.data.get("closed"), was, what);
    }
  }
});

test("while it may still run there is an alarm, whatever cannot be written or read", async () => {
  for (const name of NAMES) {
    const world = shut(await funded());
    const place = world[name];
    place.data.set("closed", "canary");
    world.destroyFails = true;
    mock.timers.setTime(place.alarmAt);
    for (let tries = 1; tries <= 10; tries++) {
      await place.ring();
      assert.deepEqual([place.alarmAt, destroys(place)], [Date.now() + TRY_AGAIN, tries]);
      mock.timers.setTime(place.alarmAt);
    }
    // Without an alarm either, the one that rings must fail, so that Cloudflare repeats it.
    const { setAlarm } = place.storage;
    place.storage.setAlarm = async () => assert.fail("canary-words");
    await assert.rejects(place.ring());
    place.storage.setAlarm = setAlarm;
    world.destroyFails = false;
    await place.ring({ late: true });
    assert.deepEqual([place.container.running, place.alarmAt], [false, null]);
    assert.equal(place.data.get("closed"), "canary");
    mock.timers.setTime(START);
  }
});

test("an alarm that cannot be set or cancelled leaves it for the next try", async () => {
  for (const name of NAMES) {
    for (const broken of ["setAlarm", "deleteAlarm"]) {
      const world = shut(await funded());
      const place = world[name];
      const { alarmAt } = place;
      const works = place.storage[broken];
      place.storage[broken] = async () => assert.fail("canary-words");
      assert.equal((await ask(place, "stop")).ok, false);
      assert.equal(place.container.running, false);
      assert.equal((await ask(place, "status")).shutdown, "not_confirmed");
      place.storage[broken] = works;
      const answer = await ask(place, "stop");
      assert.equal(answer.shutdown, "drained");
      assert.deepEqual(answer.alarms, { set: null, isRetry: false, saved: [alarmAt] });
    }
  }
});

test("old work that was already stopping sets no alarm again, and what it did set is saved", async (t) => {
  for (const name of NAMES) {
    mock.timers.setTime(START);
    const world = shut(await funded());
    const place = world[name];
    const { container } = place;
    const { destroy } = container;
    const lease = world.api.data.get("capacity").leases[name];
    const was = records(world.reader);
    mock.timers.setTime(lease.until);
    // The old alarm begins, and hangs in the middle of its own stop.
    const timeIsUp = byHand(t);
    container.destroy = () => new Promise(() => {});
    const old = place.ring();
    await settled();
    const asked = ask(place, "stop");
    await settled();
    assert.equal((await ask(place, "status")).shutdown, "not_confirmed");
    timeIsUp();
    await old;
    assert.equal((await asked).shutdown, "not_confirmed");
    assert.equal(place.alarmAt, lease.until + TRY_AGAIN);
    if (name === "reader") assert.deepEqual(records(place), was);
    container.destroy = destroy;
    await place.ring({ late: true });
    assert.deepEqual([container.running, place.alarmAt], [false, null]);
    assert.equal((await ask(place, "status")).shutdown, "drained");
    t.mock.restoreAll();
  }

  // The old alarm of the API's object still waits for the reader when its own container is gone.
  mock.timers.setTime(START);
  const waiting = shut(await funded());
  waiting.reader.container.destroy = () => new Promise(() => {});
  mock.timers.setTime(waiting.api.data.get("capacity").leases.reader.until);
  const timeIsUp = byHand(t);
  const old = waiting.api.ring();
  await settled();
  const answer = await ask(waiting.api, "stop");
  assert.deepEqual([answer.ok, answer.running, answer.shutdown], [false, false, "not_confirmed"]);
  timeIsUp();
  await old;
  assert.deepEqual(waiting.api.data.get("stopping").names, ["reader"]); // still known, for later
  assert.equal(waiting.api.alarmAt, null);
  assert.equal((await ask(waiting.api, "stop")).shutdown, "drained");
  t.mock.restoreAll();
  mock.timers.setTime(START);

  // One that was set after the first look at the alarm.
  const world = shut(await funded());
  const { alarmAt } = world.api;
  const { destroy } = world.api.container;
  world.api.container.destroy = async function () {
    world.api.alarmAt = START + 7 * MINUTE;
    return destroy.call(this);
  };
  assert.deepEqual((await ask(world.api, "stop")).alarms.saved, [alarmAt, START + 7 * MINUTE]);
});

test("the API's object can still stop the reader, which then keeps to its own procedure", async () => {
  const world = shut(await funded());
  const was = records(world.reader);
  world.destroyFails = "READER";
  assert.equal((await ask(world.reader, "stop")).ok, false);
  const reader = world.env.READER.getByName("one");
  assert.equal(await reader.halt(1), false);
  assert.ok(!world.api.data.has("stopping"));
  world.destroyFails = false;
  assert.equal(await reader.halt(1), true);
  assert.deepEqual([records(world.reader), world.reader.alarmAt], [was, null]);
});

test("an open gate never reads, or keeps to, anything of this", async () => {
  const world = offline();
  const keys = [];
  for (const name of NAMES) {
    const { kv } = world[name].storage;
    const { get } = kv;
    kv.get = (key) => keys.push(key) && get(key);
    world[name].data.set("closed", "canary");
  }
  await world.prepare();
  assert.equal((await world.fetch(post("/api/runs"))).status, 202);
  assert.equal((await world.gateway(scrape())).status, 200);
  for (const later of [0.5, 1, 30, 90]) {
    mock.timers.setTime(START + later * MINUTE);
    for (const name of NAMES) await world[name].ring();
  }
  assert.ok(keys.length > 20);
  assert.ok(!keys.some(isOurs));
});
