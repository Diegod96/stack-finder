// How a run's time is paid for as it goes on, by the clock: what is charged, when each container is
// stopped, and what happens at the month's cap. worker.test.mjs has the single steps.
import assert from "node:assert/strict";
import { beforeEach, mock, test } from "node:test";
import { approvals, offline, settings, token } from "./harness.mjs";

const RUN = "0f8fad5bd9cb469fa16570867728950e";
const MINUTE = 60_000;
const START = Date.parse("2026-12-10T12:00:00Z");
const said = mock.method(console, "error", () => {});

beforeEach(() => {
  mock.timers.reset();
  mock.timers.enable({ apis: ["Date"], now: START });
  globalThis.scheduler = { wait: async () => {} };
  said.mock.resetCalls();
});

const begin = (world) =>
  world.fetch(
    new Request("https://worker.test/api/runs", {
      method: "POST",
      body: "{}",
      headers: {
        authorization: "Bearer from-next",
        "x-stack-user-token": token(),
        origin: settings.APP_ORIGIN,
        "content-type": "application/json",
        "idempotency-key": crypto.randomUUID(),
      },
    }),
  );
/** One page that the API's run reads. Gives the status. */
const page = async (world) =>
  (
    await world.gateway(
      new Request("http://reader.internal/v2/scrape", {
        method: "POST",
        body: "{}",
        headers: { authorization: "Bearer for-reader" },
      }),
    )
  ).status;

const now = () => (Date.now() - START) / MINUTE;
const lease = (world, name) => world.api.data.get("capacity").leases[name];
/** The minutes that are charged, of the API and of the reader. */
const spent = (world) =>
  ["api", "reader"].map((name) =>
    world.api.data.get("capacity").periods.reduce((n, p) => n + (p.spent.price[name] + p.spent.other[name]) / MINUTE, 0),
  );
/** When each container was stopped, in minutes. */
function stops(world) {
  const at = { api: [], reader: [] };
  for (const name of ["api", "reader"]) {
    const { container } = world[name];
    const { destroy } = container;
    container.destroy = async function () {
      at[name].push(now());
      return destroy.call(this);
    };
  }
  return at;
}
/** No container may run into the last minute of its time: that minute is for stopping. */
function inTime(world) {
  for (const name of ["api", "reader"]) {
    if (!world[name].container.running) continue;
    const { open, until } = lease(world, name);
    assert.ok(open && Date.now() < until - MINUTE, `the ${name} runs without time, at minute ${now()}`);
  }
}
/**
 * Lets the alarms come when they are due until this minute. With `pages`, the run reads one each minute
 * and `pages` gets the minute and the status. `each` looks on after every step.
 */
async function live(world, minute, { pages, each = () => {} } = {}) {
  const end = START + minute * MINUTE;
  let next = Date.now();
  for (let steps = 0; ; steps++) {
    assert.ok(steps < 2000, `the clock is stuck at minute ${now()}`);
    if (pages && Date.now() >= next && Date.now() < end) {
      pages.push([now(), await page(world)]);
      next = Date.now() + MINUTE;
    }
    inTime(world);
    each();
    if (Date.now() >= end) return;
    const due = [world.api.alarmAt, world.reader.alarmAt, pages ? next : null].filter((at) => at !== null);
    mock.timers.setTime(Math.max(Date.now(), Math.min(end, ...due)));
    for (const place of [world.reader, world.api]) await place.ring();
  }
}
/** A run that was accepted on an API that was awake, and that the API has not finished. */
async function running(change) {
  const world = offline();
  if (change) world.periods = change;
  await world.prepare();
  assert.equal((await begin(world)).status, 202);
  world.unfinished = [RUN];
  return world;
}
/** Nothing is left that would cost anything. */
async function over(world) {
  await live(world, now() + 15);
  assert.deepEqual([world.api.container.running, world.reader.container.running], [false, false]);
  assert.deepEqual([world.api.alarmAt, world.reader.alarmAt], [null, null]);
}

test("a run of under a minute, from cold, pays for one start and both are stopped a minute early", async () => {
  const world = offline({ env: { PILOT_SUBJECT: "user_a" } });
  const at = stops(world);
  assert.equal((await begin(world)).status, 503); // it starts the API
  for (let i = 0; i < 20; i++) await new Promise(setImmediate);
  mock.timers.setTime(START + 6000); // the page asks again
  assert.equal((await begin(world)).status, 202);
  world.unfinished = [RUN];
  assert.equal(await page(world), 200);
  mock.timers.setTime(START + 17_000); // 11 seconds, the middle one of the real runs
  world.unfinished = [];
  await over(world);
  // The 6 seconds that the start took are paid for twice over: the run's 8 minutes count from its own start.
  assert.deepEqual(spent(world), [8.1, 7]);
  assert.deepEqual(at, { api: [7.1], reader: [6.1] });
  assert.deepEqual([world.api.starts.length, world.reader.starts.length], [1, 1]);
  assert.equal(world.api.data.get("looking"), undefined);
});

test("a run that starts on an API with some time left still gets its full time first", async () => {
  const world = offline();
  await world.prepare();
  const { until } = lease(world, "api");
  mock.timers.setTime(until - 5 * MINUTE); // enough for a visit, which adds nothing then
  assert.equal((await begin(world)).status, 202);
  const left = ["api", "reader"].map((name) => (lease(world, name).until - Date.now()) / MINUTE);
  assert.deepEqual(left, [8, 7]);
});

test("a run of a full hour is extended as it goes, never far ahead, and is stopped on time after it", async () => {
  const world = await running();
  const at = stops(world);
  const pages = [];
  const charged = [spent(world)];
  await live(world, 60, {
    pages,
    each() {
      const [api, reader] = spent(world);
      assert.ok(api <= now() + 8 && reader <= now() + 7, `${api} and ${reader} at minute ${now()}`);
      if (api !== charged.at(-1)[0] || reader !== charged.at(-1)[1]) charged.push([api, reader]);
    },
  });
  assert.equal(pages.length, 60);
  assert.ok(pages.every(([, status]) => status === 200));
  assert.ok(charged.length > 20, `${charged.length} steps`);
  assert.deepEqual(at, { api: [], reader: [] });

  world.unfinished = [];
  const ends = ["api", "reader"].map((name) => (lease(world, name).until - START) / MINUTE - 1);
  await over(world);
  assert.deepEqual(at, { api: [ends[0]], reader: [ends[1]] });
  assert.deepEqual([ends, spent(world)], [[65.5, 62], [66.5, 63]]);
  assert.equal(world.api.data.get("looking"), undefined);
});

// The processor minutes that are left to other work, when the price job's share is kept for it.
const roomFor = (minutes) => () => {
  const { api, reader } = approvals()[0].price;
  return approvals({ limits: { gib: 1e6, vcpu: api + reader + minutes, gb: 1e6, cost: 3e7 } });
};

test("a refused extension lets the paid time be used, stops both in time, and the run is taken up again", async () => {
  const world = await running(roomFor(30));
  const at = stops(world);
  const pages = [];
  await live(world, 20, { pages });
  const paid = spent(world);
  assert.ok(paid[0] > 8 && paid[1] > 7, "it was extended before it was refused");
  assert.ok(paid[0] + paid[1] <= 30);
  assert.ok(said.mock.calls.some((c) => c.arguments[0] === "no time for other work: over_limit vcpu"));
  // The API was stopped a minute before the end of what was paid for it, and not before. The reader goes
  // with it, as nothing else can use it, although its own time was a little longer.
  const ends = ["api", "reader"].map((name) => (lease(world, name).until - START) / MINUTE);
  assert.deepEqual([paid, ends], [[12.5, 15], [12.5, 15]]);
  assert.deepEqual(at, { api: [11.5], reader: [11.5] });
  // Pages are served to the last, and refused after it.
  assert.ok(pages.every(([minute, status]) => (minute < 11.5) === (status === 200)));
  assert.ok(world.api.data.get("looking").owed, "the run is still owed");
  assert.equal(world.api.starts.length, 1);

  const asked = world.api.sent.length;
  world.periods = () => approvals({ revision: 2 });
  await live(world, 21);
  assert.equal(world.api.starts.length, 2);
  assert.ok(world.api.sent.slice(asked).some((r) => r.url.endsWith("/api/unfinished-runs")));
  assert.equal(await page(world), 200);
  assert.ok(world.api.data.get("looking").owed);
  assert.equal(world.api.data.get("looking").failures, 0);
});

test("an object that is lost between two extensions changes neither what is charged nor when it stops", async () => {
  const outcome = async (lose, rest) => {
    mock.timers.setTime(START);
    const world = await running();
    const at = stops(world);
    await live(world, 10, { pages: [] });
    const epoch = lease(world, "api").epoch;
    if (lose) (world.api.lose(), world.reader.lose());
    await rest(world);
    assert.ok(rest === ended || lease(world, "api").epoch > epoch, "there was a later extension");
    return { charged: spent(world), at };
  };
  // The run goes on. The new object goes on from the stored end, and pays for no minute twice.
  const goesOn = async (world) => {
    await live(world, 30, { pages: [] });
    world.unfinished = [];
    await over(world);
  };
  // The run is over, and nothing but the stored alarm is left to stop them.
  async function ended(world) {
    world.unfinished = [];
    await over(world);
  }
  const cases = [
    [goesOn, { charged: [35, 35], at: { api: [34], reader: [34] } }],
    [ended, { charged: [17, 15], at: { api: [16], reader: [14] } }],
  ];
  for (const [rest, expected] of cases) {
    for (const lose of [false, true]) assert.deepEqual(await outcome(lose, rest), expected, `lost: ${lose}`);
  }

  // Here the API's container went with its object, as in a deploy.
  mock.timers.setTime(START);
  const world = await running();
  await live(world, 10, { pages: [] });
  assert.equal(lease(world, "api").until, START + 17 * MINUTE);
  world.api.lose();
  world.api.container.running = false;
  await live(world, 11, { pages: [] });
  assert.equal(world.api.starts.length, 2);
  assert.equal(lease(world, "api").until, START + 18.5 * MINUTE);
  assert.equal(spent(world)[0], 18.5, "no gap and nothing twice");
});

// What one run sets aside, 8 minutes of the API and 7 of the reader, in the units of capacity.js.
const ONE_RUN = { gib: 8 + 3 * 7, vcpu: 8 + 7, gb: 4 * 8 + 8 * 7, cost: 8 * 13_668 + 7 * 16_836 };
const SHARE = { gib: 31 * (16 + 3 * 15), vcpu: 31 * (16 + 15), gb: 31 * (4 * 16 + 8 * 15), cost: 31 * (16 * 13_668 + 15 * 16_836) };
const MOST = { gib: 3600, vcpu: 1800, gb: 12_000, cost: 30_000_000 };

for (const resource of Object.keys(MOST)) {
  test(`the month's cap of ${resource} is reached exactly, and one minute or one unit more is refused`, async () => {
    // All but exactly one run's worth is used up. The approval allows far more, so the cap in
    // capacity.js decides, or an approval that says the same or less.
    const left = (short, limit = MOST[resource] * 10) => () => {
      const none = { gib: 0, vcpu: 0, gb: 0, cost: 0 };
      const limits = { gib: 36_000, vcpu: 18_000, gb: 120_000, cost: 300_000_000, [resource]: limit };
      const used = MOST[resource] - SHARE[resource] - ONE_RUN[resource] + short;
      return approvals({ limits, used: { ...none, [resource]: used } });
    };
    for (const limit of [MOST[resource] * 10, MOST[resource]]) {
      mock.timers.setTime(START);
      const world = await running(left(0, limit));
      assert.deepEqual(spent(world), [8, 7], "all of it fits");
      const api = await world.api.object();
      for (const name of ["api", "reader"]) {
        said.mock.resetCalls();
        const rest = lease(world, name).until - Date.now();
        await assert.rejects(api.cover("other", { [name]: rest + MINUTE }, Infinity));
        assert.equal(said.mock.calls.at(-1).arguments[0], `no time for other work: over_limit ${resource}`);
      }
      assert.deepEqual(spent(world), [8, 7]);
    }

    // One unit less room, and the run does not begin and takes nothing.
    mock.timers.setTime(START);
    const short = offline();
    short.periods = left(1);
    await short.prepare();
    said.mock.resetCalls();
    assert.equal((await begin(short)).status, 503);
    assert.equal(said.mock.calls.at(-1).arguments[0], `no time for other work: over_limit ${resource}`);
    assert.deepEqual([spent(short), short.api.data.get("today"), short.reader.starts], [[8, 0], undefined, []]);
  });
}
