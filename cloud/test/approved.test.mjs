// node --test cloud/test/approved.test.mjs
import assert from "node:assert/strict";
import { register } from "node:module";
import { mock, test } from "node:test";
import { approved } from "../src/approved.js";
import { create } from "../src/worker.js";
import { DurableObject, offline, settings, token, WorkerEntrypoint } from "./harness.mjs";

const NONE = { gib: 0, vcpu: 0, gb: 0, cost: 0 };
const OLD = { gib: 40, vcpu: 20, gb: 160, cost: 300_000 };
const BEFORE = { from: Date.UTC(2026, 11, 9), used: OLD };
const HOUR = 60 * 60_000;
const DAY = 24 * HOUR;

test("a billing period begins on its day, and its old use counts only in the one it opens in", () => {
  for (const [now, from, to, end, used] of [
    ["2026-12-09T00:00:00Z", "2026-12-09", "2027-01-09", "2027-02-09", OLD],
    ["2027-01-08T23:59:59Z", "2026-12-09", "2027-01-09", "2027-02-09", OLD],
    ["2027-01-09T00:00:00Z", "2027-01-09", "2027-02-09", "2027-03-09", NONE],
  ]) {
    const periods = approved(Date.parse(now), 9, BEFORE);
    assert.deepEqual(
      periods.map(({ from, to, used }) => [from, to, used]),
      [[Date.parse(from), Date.parse(to), used], [Date.parse(to), Date.parse(end), NONE]],
      now,
    );
    const { meteredAt } = periods[0];
    assert.ok(meteredAt <= Date.parse(now) && Date.parse(now) - meteredAt < DAY);
  }
});

test("without both, and before the period they are for, nothing is approved", () => {
  const now = Date.UTC(2026, 11, 20);
  for (const day of [undefined, 0, 29, 1.5, "9"]) assert.deepEqual(approved(now, day, BEFORE), []);
  assert.deepEqual(approved(now, 9, undefined), []);
  assert.deepEqual(approved(BEFORE.from - 1, 9, BEFORE), []);
  // Another day than the period's own, or not its first moment.
  for (const from of [Date.UTC(2026, 11, 8), BEFORE.from + 60_000]) {
    assert.deepEqual(approved(Date.UTC(2026, 11, 29), 9, { ...BEFORE, from }), []);
  }
});

const ask = () => {
  const headers = { authorization: `Bearer ${settings.API_TOKEN}`, "x-stack-user-token": token() };
  return new Request("https://worker.test/api/session", { headers });
};

test("with these the daily job runs and the pilot member gets in, on each day of a year", async () => {
  mock.timers.enable({ apis: ["Date"], now: BEFORE.from });
  mock.method(console, "log", () => {});
  globalThis.scheduler = { wait: async () => {} };
  const periods = () => approved(Date.now(), 9, BEFORE);
  const made = create(DurableObject, WorkerEntrypoint, { open: true, periods });
  const world = offline({ env: { PILOT_SUBJECT: "user_a" } });
  world.api.Class = made.Api;
  world.reader.Class = made.Reader;
  // Both go to sleep, and each alarm comes when it is due.
  const rest = async () => {
    for (const place of [world.api, world.reader]) place.container.running = false;
    while (world.api.alarmAt !== null) {
      mock.timers.setTime(Math.max(Date.now(), world.api.alarmAt));
      await world.api.ring();
    }
  };
  for (let day = 0; day < 366; day++) {
    mock.timers.setTime(BEFORE.from + day * DAY + 10 * HOUR);
    await world.scheduled();
    await rest();
    mock.timers.setTime(BEFORE.from + day * DAY + 20 * HOUR);
    const { status, headers } = await world.fetch(ask());
    assert.deepEqual([status, headers.has("retry-after")], [503, true], `day ${day}`);
    while (world.api.live.starting) await world.api.live.starting;
    assert.equal((await world.fetch(ask())).status, 200, `day ${day}`);
    await rest();
  }
  assert.equal(world.api.starts.length, 2 * 366);
  mock.timers.reset();
});

test("index.js, which is what Cloudflare runs, is open, but only from the approved period on", async () => {
  mock.method(console, "error", () => {});
  mock.timers.enable({ apis: ["Date"], now: Date.UTC(2026, 11, 23, 23) });
  const source = `export const DurableObject = globalThis.standIns.DurableObject;
    export const WorkerEntrypoint = globalThis.standIns.WorkerEntrypoint;`;
  globalThis.standIns = { DurableObject, WorkerEntrypoint };
  const hook = `export const resolve = (name, context, next) => name === "cloudflare:workers"
    ? { url: ${JSON.stringify(`data:text/javascript,${encodeURIComponent(source)}`)}, shortCircuit: true }
    : next(name, context);`;
  register(`data:text/javascript,${encodeURIComponent(hook)}`);
  const real = await import("../src/index.js");
  assert.deepEqual(Object.keys(real).sort(), ["Api", "Reader", "ReaderGateway", "default"]);
  const world = offline({ env: { PILOT_SUBJECT: "user_a" } });
  world.api.Class = real.Api;
  world.reader.Class = real.Reader;
  const wrong = new Request(ask(), { headers: { authorization: `Bearer ${settings.API_TOKEN}` } });
  assert.equal((await real.default.fetch(wrong, world.env)).status, 401); // so it is open
  assert.equal((await real.default.fetch(ask(), world.env)).status, 503);
  await assert.rejects(real.default.scheduled({}, world.env));
  assert.deepEqual([world.api.events, world.reader.events], [[], []]);
  mock.timers.setTime(Date.UTC(2026, 11, 30));
  await world.prepare();
  assert.equal((await real.default.fetch(ask(), world.env)).status, 200);
  assert.equal(world.api.starts.length, 1);
  mock.timers.reset();
});

test("an alarm that comes after the billing period ends does not close the site", async () => {
  mock.timers.enable({ apis: ["Date"], now: Date.parse("2027-01-23T23:51:59Z") });
  mock.method(console, "log", () => {});
  mock.method(console, "error", () => {});
  globalThis.scheduler = { wait: async () => {} };
  const made = create(DurableObject, WorkerEntrypoint, { open: true, periods: () => approved() });
  const world = offline({ env: { PILOT_SUBJECT: "user_a" } });
  world.api.Class = made.Api;
  world.reader.Class = made.Reader;
  const visit = async () => {
    await world.fetch(ask());
    while (world.api.live.starting) await world.api.live.starting;
    return (await world.fetch(ask())).status;
  };
  const headers = { authorization: `Bearer ${settings.READER_TOKEN}` };
  const page = () => world.gateway(new Request("http://reader.internal/v2/scrape", { method: "POST", body: "{}", headers }));
  const asleep = () => {
    for (const place of [world.api, world.reader]) place.container.running = false;
  };
  assert.equal(await visit(), 200);
  assert.equal((await page()).status, 200);

  // Both go to sleep, and their alarms come only after midnight, when the next period has begun.
  asleep();
  mock.timers.setTime(Date.parse("2027-01-24T00:00:01Z"));
  await world.reader.ring();
  await world.api.ring();
  assert.equal(await visit(), 200);
  assert.equal((await page()).status, 200);

  // From here on each alarm comes when it is due.
  asleep();
  while (world.api.alarmAt !== null) {
    mock.timers.setTime(Math.max(Date.now(), world.api.alarmAt));
    await world.reader.ring();
    await world.api.ring();
  }
  mock.timers.setTime(Date.parse("2027-01-24T10:15:00Z"));
  await world.scheduled();
  assert.equal(world.api.execs.length, 1);
  const { periods, leases } = world.api.data.get("capacity");
  assert.deepEqual([leases.api.stoppedAt, leases.reader.stoppedAt], [undefined, undefined]);
  assert.ok(periods.at(-2).spent.other.api > 0);
  mock.timers.reset();
});
