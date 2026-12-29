// node --test cloud/test/capacity.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";
import { check, forget, reserve, stopped } from "../src/capacity.js";

const MINUTE = 60_000;
const DAY = 24 * 60 * MINUTE;
const FROM = Date.UTC(2026, 11, 7, 9, 30); // a billing period need not begin at midnight
const NOW = FROM + DAY;
const NONE = { gib: 0, vcpu: 0, gb: 0, cost: 0 };
const ALL = { gib: 3600, vcpu: 1800, gb: 12_000, cost: 30_000_000 }; // what the project may use at most
const RATES = { gib: 1500, vcpu: 12_000, gb: 42 };

// Stands in for the storage of an object with SQLite: the synchronous half that Cloudflare gives it.
// `disk` outlives the object. A transaction that throws leaves the disk as it was.
class Storage {
  constructor(disk = new Map()) {
    this.disk = disk;
    this.reads = this.writes = 0;
    this.crashAt = Infinity; // the operation that never happens
    const step = (kind) => {
      if (--this.crashAt < 0) throw new Error("crash");
      this[kind] += 1;
    };
    this.kv = {
      get: (key) => (step("reads"), structuredClone(this.disk.get(key))),
      put: (key, value) => {
        step("writes");
        assert.notEqual(value, undefined);
        this.disk.set(key, structuredClone(value));
      },
      delete: (key) => (step("writes"), this.disk.delete(key)),
      list: ({ prefix }) => {
        const found = [...this.disk].filter(([key]) => key.startsWith(prefix)).sort();
        this.reads += found.length;
        return structuredClone(found).values();
      },
    };
  }

  transactionSync(work) {
    assert.ok(!this.busy, "one inside another");
    const before = new Map(this.disk); // values are only replaced, never changed
    this.busy = true;
    let result;
    try {
      result = work();
      assert.ok(!(result instanceof Promise), "it must not wait inside");
    } catch (error) {
      this.disk.clear();
      for (const [key, value] of before) this.disk.set(key, value);
      throw error;
    } finally {
      this.busy = false;
    }
    if (this.losesAnswer) throw new Error("crash after it was stored");
    return result;
  }

  again() {
    return new Storage(this.disk);
  }
  get book() {
    return this.disk.get("capacity");
  }
}

const period = (now, more = {}) => ({
  from: FROM,
  to: FROM + 31 * DAY,
  revision: 1,
  meteredAt: now,
  rates: RATES,
  limits: ALL,
  used: NONE,
  others: NONE,
  price: { api: 0, reader: 0 },
  ...more,
});
const ask = (storage, now, minutes, more = {}) =>
  reserve(storage, {
    now,
    use: "other",
    until: Object.fromEntries(Object.entries(minutes).map(([name, m]) => [name, now + m * MINUTE])),
    periods: [period(now)],
    ...more,
  });
const id = (n) => `00000000-0000-4000-8000-${String(n).padStart(12, "0")}`;
const run = (owner, key, body = "a") => ({ owner: id(owner), key: id(1000 + key), digest: body.repeat(64) });
const minutes = (storage) => {
  const sum = { price: { api: 0, reader: 0 }, other: { api: 0, reader: 0 } };
  for (const { spent } of storage.book?.periods ?? []) {
    for (const use of ["price", "other"]) {
      for (const name of ["api", "reader"]) sum[use][name] += spent[use][name] / MINUTE;
    }
  }
  return sum;
};
const total = (storage) => {
  const { price, other } = minutes(storage);
  const [api, reader] = [price.api + other.api, price.reader + other.reader];
  const [gib, vcpu, gb] = [api + 3 * reader, api + reader, 4 * api + 8 * reader];
  return { api, reader, gib, vcpu, gb, cost: 1500 * gib + 12_000 * vcpu + 42 * gb };
};
async function granted(answer) {
  const got = await answer;
  assert.equal(got.ok, true, JSON.stringify(got));
  return got;
}
// Refused, and not one thing was stored.
async function denied(storage, answer, reason, about) {
  const before = structuredClone(storage.disk);
  const { writes } = storage;
  assert.deepEqual(await answer(), { ok: false, reason, ...(about && { about }) });
  assert.deepEqual(storage.disk, before);
  assert.equal(storage.writes, writes);
}
const stopAll = (storage, now, leases) => {
  for (const [instance, { epoch }] of Object.entries(leases)) {
    assert.deepEqual(stopped(storage, { now, instance, epoch }), { ok: true });
  }
};

// --- The plan's own numbers

// Every day the price job at 10:15 and a view. A long run on each of the first four days.
async function month(days, runs, { price = { api: 16 * days, reader: 15 * days }, more = {} } = {}) {
  const storage = new Storage();
  const each = async (now, need, use) => {
    const answer = await ask(storage, now, need, { use, periods: [period(now, { price, ...more })] });
    if (answer.ok) {
      const ends = Object.entries(answer.leases).sort(([, a], [, b]) => a.until - b.until);
      for (const [name, lease] of ends) stopAll(storage, lease.until, { [name]: lease });
    }
    return answer;
  };
  const answers = [];
  for (let day = 0; day < days; day++) {
    const midnight = Math.ceil(FROM / DAY) * DAY + (day - 1) * DAY;
    if (day < runs) answers.push(await each(midnight + 20 * 60 * MINUTE, { api: 63, reader: 62 }, "other"));
    answers.push(await each(midnight + (24 + 6) * 60 * MINUTE, { api: 16, reader: 15 }, "price"));
    answers.push(await each(midnight + (24 + 8) * 60 * MINUTE, { api: 8 }, "other"));
  }
  return { storage, refusals: answers.filter(({ ok }) => !ok) };
}

for (const [days, expected] of [
  [30, { api: 972, reader: 698, gib: 3066, vcpu: 1670, gb: 9472 }],
  [31, { api: 996, reader: 713, gib: 3135, vcpu: 1709, gb: 9688 }],
]) {
  const cost = 1500 * expected.gib + 12_000 * expected.vcpu + 42 * expected.gb;

  test(`${days} price jobs, ${days} views and 4 long runs come to exactly the plan's numbers`, async () => {
    const { storage, refusals } = await month(days, 4);
    assert.deepEqual(refusals, []);
    assert.deepEqual(total(storage), { ...expected, cost });
    assert.deepEqual(minutes(storage).price, { api: 16 * days, reader: 15 * days });
  });

  test(`${days} days fit limits of just that much, and not one less of anything`, async () => {
    const limits = { gib: expected.gib, vcpu: expected.vcpu, gb: expected.gb, cost };
    assert.deepEqual((await month(days, 4, { more: { limits } })).refusals, []);
    for (const name of Object.keys(limits)) {
      const less = { limits: { ...limits, [name]: limits[name] - 1 } };
      assert.deepEqual((await month(days, 4, { more: less })).refusals.at(-1), {
        ok: false,
        reason: "over_limit",
        about: name,
      });
    }
  });
}

test("a fifth long run after 31 such days is refused for vCPU alone, and takes nothing", async () => {
  const done = (await month(31, 4)).storage;
  const now = FROM + 31 * DAY - 80 * MINUTE;
  const price = { api: 496, reader: 465 };
  const fifth = () => ask(done, now, { api: 63, reader: 62 }, { periods: [period(now, { price })] });
  await denied(done, fifth, "over_limit", "vcpu");
  const [api, reader] = [996 + 63, 713 + 62];
  assert.deepEqual([api + reader, api + 3 * reader, 4 * api + 8 * reader], [1834, 3384, 10_436]);
  assert.equal(1500 * 3384 + 12_000 * 1834 + 42 * 10_436, 27_522_312); // $2.7522312
  assert.ok(3384 <= ALL.gib && 10_436 <= ALL.gb && 27_522_312 <= ALL.cost);
});

test("a fifth long run early in the month costs the last views their place, never the daily job", async () => {
  const { storage, refusals } = await month(31, 5);
  assert.deepEqual(refusals, Array(5).fill({ ok: false, reason: "over_limit", about: "vcpu" }));
  assert.deepEqual(minutes(storage).price, { api: 496, reader: 465 });
  assert.equal(total(storage).vcpu, 1834 - 5 * 8);
});

// --- Approval

test("nothing is granted without a full, fresh and matching approval", async () => {
  const storage = new Storage();
  const good = period(NOW);
  const cases = [
    [undefined, "no_approval"],
    [null, "no_approval"],
    [[], "no_approval"],
    [{}, "no_approval"],
    [[null], "bad_approval", "periods"],
    [[good, good, good], "bad_approval", "periods"],
    [[good, good], "bad_approval", "periods"],
    [[period(NOW, { limits: NONE })], "over_limit", "gib"],
    [[period(NOW, { meteredAt: NOW + 1 })], "bad_approval", "meteredAt"],
    [[period(NOW, { meteredAt: undefined })], "bad_approval", "meteredAt"],
    [[period(NOW, { meteredAt: NOW - DAY - 1 })], "stale_metering"],
    [[period(NOW, { revision: undefined })], "bad_approval", "revision"],
    [[period(NOW, { from: FROM + 0.5 })], "bad_approval", "dates"],
    [[period(NOW, { to: FROM })], "bad_approval", "dates"],
    [[period(NOW, { to: FROM + 27 * DAY })], "bad_approval", "dates"],
    [[period(NOW, { to: FROM + 31 * DAY + 1 })], "bad_approval", "dates"],
    [[period(NOW, { from: NOW + 1, to: NOW + 1 + 30 * DAY })], "no_approval"],
    [[period(NOW, { from: NOW - 30 * DAY, to: NOW })], "no_approval"],
    [[period(NOW, { rates: undefined })], "bad_approval", "rates"],
    [[period(NOW, { rates: { ...RATES, gb: 43 } })], "bad_approval", "rates"],
    [[period(NOW, { price: { api: 0 } })], "bad_approval", "price"],
    ...["limits", "used", "others"].flatMap((name) => {
      const wrong = [-1, 0.5, NaN, Infinity, "1", null, undefined, 2 ** 53].map((vcpu) => ({ ...ALL, vcpu }));
      const all = [undefined, null, [], {}, ...wrong];
      return all.map((value) => [[period(NOW, { [name]: value })], "bad_approval", name]);
    }),
  ];
  for (const [periods, reason, about] of cases) {
    for (const more of [{}, { start: run(1, 1) }, { use: "price" }]) {
      if (more.use && reason === "over_limit") continue;
      await denied(storage, () => ask(storage, NOW, { api: 8 }, { periods, ...more }), reason, about);
    }
  }
  assert.equal(storage.disk.size, 0);
  await granted(ask(storage, NOW, { api: 8 }, { periods: [period(NOW, { meteredAt: NOW - DAY })] }));
});

test("malformed questions are refused", async () => {
  const storage = new Storage();
  const at = (until) => () => ask(storage, NOW, {}, { until });
  for (const until of [
    undefined,
    null,
    [],
    {},
    { other: NOW + 8 * MINUTE },
    { constructor: NOW + 8 * MINUTE },
    ...[0, NaN, "1", null, NOW - 1, NOW, NOW + MINUTE].map((api) => ({ api })),
    ...[NOW + 63 * MINUTE + 1, NOW + 5 * MINUTE + 0.5].map((api) => ({ api })),
    { api: NOW + 8 * MINUTE, reader: NaN },
  ]) {
    await denied(storage, at(until), "invalid", "until");
  }
  await denied(storage, () => ask(storage, NOW, { api: 8 }, { use: "free" }), "invalid", "use");
  const good = run(1, 1);
  for (const start of [
    null,
    {},
    "x",
    { ...good, owner: "" },
    { ...good, owner: "a@b.c" },
    { ...good, key: "short" },
    { ...good, key: ["x".repeat(30)] },
    { ...good, digest: "A".repeat(64) },
    { ...good, digest: undefined },
  ]) {
    await denied(storage, () => ask(storage, NOW, { api: 8 }, { start }), "invalid", "start");
  }
  await denied(storage, () => ask(storage, NOW, { api: 8 }, { start: good, use: "price" }), "invalid", "start");
  for (const now of [undefined, null, NaN, -1, 1.5, "1", 8.64e15]) {
    await denied(storage, () => ask(storage, NOW, { api: 8 }, { now }), "clock");
    assert.equal(stopped(storage, { now, instance: "api", epoch: 1 }).reason, "clock");
    assert.equal(check(storage, { now, instance: "api", epoch: 1 }).reason, "clock");
    await denied(storage, () => forget(storage, { now, owner: id(1) }), "clock");
  }
  for (const instance of ["api", "other", "constructor", undefined]) {
    assert.equal(check(storage, { now: NOW, instance, epoch: 0 }).reason, "no_lease");
    await denied(storage, async () => stopped(storage, { now: NOW, instance, epoch: 0 }), "no_lease");
  }
  await denied(storage, () => forget(storage, { now: NOW, owner: "" }), "invalid", "owner");
});

test("what others use, and what we used before, comes off", async () => {
  const some = { gib: 0, vcpu: 1000, gb: 0, cost: 0 };
  const fits = async (more, wanted) => {
    const storage = new Storage();
    const answer = await ask(storage, NOW, { api: wanted }, { periods: [period(NOW, more)] });
    return answer.ok || answer.about;
  };
  // Our own earlier use comes off the project's limit too. That of others comes off the account's.
  assert.equal(await fits({ used: { ...some, vcpu: 1790 } }, 10), true);
  assert.equal(await fits({ used: { ...some, vcpu: 1791 } }, 10), "vcpu");
  const large = { ...ALL, vcpu: 5000 };
  assert.equal(await fits({ limits: large, others: { ...some, vcpu: 3200 } }, 10), true);
  assert.equal(await fits({ limits: large, others: { ...some, vcpu: 4990 } }, 10), true);
  assert.equal(await fits({ limits: large, others: { ...some, vcpu: 4991 } }, 10), "vcpu");
  const both = { others: { ...some, vcpu: 4000 }, used: { ...some, vcpu: 991 } };
  assert.equal(await fits({ limits: large, ...both }, 10), "vcpu");
  // A generous approval does not lift the project's own limit.
  const endless = Object.fromEntries(Object.keys(ALL).map((name) => [name, Number.MAX_SAFE_INTEGER]));
  const ten = { gib: 10, vcpu: 10, gb: 40, cost: 136_680 };
  for (const name of Object.keys(ALL)) {
    const used = { ...NONE, [name]: ALL[name] - ten[name] };
    assert.equal(await fits({ limits: endless, used }, 10), true);
    used[name] += 1;
    assert.equal(await fits({ limits: endless, used }, 10), name);
  }
  assert.equal(await fits({ limits: endless, others: endless }, 10), "gib");
});

test("an older approval, older metering or shifted dates are refused, also on a new object", async () => {
  const storage = new Storage();
  await granted(ask(storage, NOW, { api: 8 }, { periods: [period(NOW, { revision: 5 })] }));
  const later = NOW + MINUTE;
  const again = (more) => () => {
    const next = storage.again();
    return ask(next, later, { api: 8 }, { periods: [period(later, { revision: 5, ...more })] });
  };
  await denied(storage, again({ revision: 4 }), "stale_approval");
  await denied(storage, again({ meteredAt: NOW - 1 }), "stale_metering");
  for (const [from, to] of [[-DAY, 29 * DAY], [DAY / 2, 31 * DAY], [0, 30 * DAY]]) {
    await denied(storage, again({ from: FROM + from, to: FROM + to }), "period_changed");
  }
  // A lower limit counts at once, also for time that is paid already.
  await denied(storage, again({ revision: 6, limits: { ...ALL, vcpu: 7 } }), "over_limit", "vcpu");
  await granted(again({ revision: 6 })());
});

// --- Time that is paid once

test("only time that is not covered yet costs anything, for each container by itself", async () => {
  const storage = new Storage();
  const first = await granted(ask(storage, NOW, { api: 16, reader: 15 }));
  assert.deepEqual(first.leases, {
    api: { until: NOW + 16 * MINUTE, stopBy: NOW + 15 * MINUTE, epoch: 1 },
    reader: { until: NOW + 15 * MINUTE, stopBy: NOW + 14 * MINUTE, epoch: 1 },
  });
  // Inside it, over its end, and for one of them only.
  const later = NOW + 10 * MINUTE;
  const inside = await granted(ask(storage, later, { api: 5 }));
  assert.deepEqual(inside.leases, { api: first.leases.api });
  await granted(ask(storage, later, { api: 8 }));
  assert.deepEqual(minutes(storage).other, { api: 18, reader: 15 });
  // Stopped early: nothing comes back, and a new start inside the paid time is free.
  let { epoch } = storage.book.leases.api;
  stopped(storage, { now: later, instance: "api", epoch });
  const woken = await granted(ask(storage, later + MINUTE, { api: 7 }));
  assert.deepEqual(minutes(storage).other, { api: 18, reader: 15 });
  assert.equal(woken.leases.api.epoch, epoch + 1);
  // After a gap in which it was off, only the new time counts.
  ({ epoch } = woken.leases.api);
  stopped(storage, { now: later + 2 * MINUTE, instance: "api", epoch });
  stopped(storage, { now: later + 2 * MINUTE, instance: "reader", epoch: 1 });
  await granted(ask(storage, NOW + 60 * MINUTE, { api: 8 }));
  assert.deepEqual(minutes(storage).other, { api: 26, reader: 15 });
});

test("the daily job's share is kept from other work, and it gets no more than that", async () => {
  const more = { price: { api: 16, reader: 15 }, limits: { ...ALL, vcpu: 50 } };
  const at = (now) => ({ periods: [period(now, more)] });
  const storage = new Storage();
  await denied(storage, () => ask(storage, NOW, { api: 20 }, at(NOW)), "over_limit", "vcpu");
  await granted(ask(storage, NOW, { api: 19 }, at(NOW)));
  const later = NOW + 19 * MINUTE;
  const early = later - 1;
  await granted(ask(storage, early, { api: 16, reader: 15 }, { ...at(early), use: "price" }));
  await denied(storage, () => ask(storage, later, { api: 17 }, { ...at(later), use: "price" }), "price_limit", "api");
  await denied(storage, () => ask(storage, later, { api: 17 }, at(later)), "over_limit", "vcpu");
  const { price, other } = minutes(storage);
  assert.equal(other.api, 19);
  assert.ok(price.api < 16 && price.reader === 15);
});

test("a period's end: both sides are paid, or neither", async () => {
  const END = FROM + 31 * DAY;
  const next = (now, more) => period(now, { from: END, to: END + 28 * DAY, ...more });
  const now = END - 3 * MINUTE - 1;
  const need = { api: 63, reader: 62 };
  const storage = new Storage();
  const both = (a, b) => () => ask(storage, now, need, { periods: [period(now, a), next(now, b)] });
  await denied(storage, () => ask(storage, now, need), "no_approval");
  await denied(storage, () => ask(storage, now, need, { periods: [next(now)] }), "no_approval");
  await denied(storage, both({}, { from: END + 1, to: END + 30 * DAY }), "bad_approval", "periods");
  await denied(storage, both({}, { limits: NONE }), "over_limit", "gib");
  await denied(storage, both({ limits: NONE }, {}), "over_limit", "gib");
  await denied(storage, both({}, { meteredAt: now - DAY - 1 }), "stale_metering");
  await granted(both({}, {})());
  const [before, after] = storage.book.periods.map(({ spent }) => spent.other);
  assert.deepEqual(before, { api: 3 * MINUTE + 1, reader: 3 * MINUTE + 1 });
  assert.deepEqual(after, { api: 60 * MINUTE - 1, reader: 59 * MINUTE - 1 });

  // Up to the last moment one period is enough, and from then on only the next will do.
  const edge = new Storage();
  const start = END - 8 * MINUTE;
  await granted(ask(edge, start, { api: 8 }, { periods: [period(start), next(start, { limits: NONE })] }));
  assert.equal(edge.book.periods.length, 1);
  await denied(edge, () => ask(edge, END, { api: 8 }, { periods: [next(END)] }), "not_stopped", "api");
  stopped(edge, { now: END, instance: "api", epoch: 1 });
  await denied(edge, () => ask(edge, END, { api: 8 }), "no_approval");
  await granted(ask(edge, END, { api: 8 }, { periods: [period(END, { limits: NONE }), next(END)] }));
  assert.deepEqual(edge.book.periods.map(({ spent }) => spent.other.api / MINUTE), [8, 8]);
  // An approval for a period that is not needed yet does not get in the way.
  const early = new Storage();
  await granted(ask(early, NOW, { api: 8 }, { periods: [period(NOW), next(NOW, { limits: NONE })] }));
  assert.equal(early.book.periods.length, 1);
  // Sums of long ago are cleared away.
  stopped(early, { now: NOW + 8 * MINUTE, instance: "api", epoch: 1 });
  for (const [days, left] of [[371, 2], [399, 3], [427, 3]]) {
    const later = END + days * DAY;
    const periods = [period(later, { from: later, to: later + 28 * DAY })];
    const { leases } = await granted(ask(early, later, { api: 8 }, { periods }));
    assert.deepEqual([early.book.periods.length, early.book.periods[0].from === FROM], [left, days < 400]);
    stopAll(early, later + 8 * MINUTE, leases);
  }
});

test("grants at random never pay a minute twice, and never miss one", async () => {
  let seed = 7;
  const random = (n) => (seed = (seed * 48_271) % 2_147_483_647) % n;
  const storage = new Storage();
  const paid = { api: new Set(), reader: new Set() };
  const open = {}; // what a container does until we say that it stopped
  let now = NOW;
  let grants = 0;
  for (let i = 0; i < 1500; i++) {
    now += random(12) * MINUTE;
    const need = {};
    for (const name of ["api", "reader"]) {
      if (open[name] && (random(3) === 0 || now >= open[name].until)) {
        for (let t = open[name].until; t < now; t += MINUTE) paid[name].add(t);
        assert.equal(stopped(storage.again(), { now, instance: name, epoch: open[name].epoch }).ok, true);
        delete open[name];
      }
      if (random(2)) need[name] = 2 + random(12);
    }
    if (!Object.keys(need).length) continue;
    const answer = await ask(storage.again(), now, need);
    if (!answer.ok) {
      assert.equal(answer.reason, "over_limit");
      continue;
    }
    grants += 1;
    for (const [name, lease] of Object.entries(answer.leases)) {
      open[name] = lease;
      for (let t = now; t < now + need[name] * MINUTE; t += MINUTE) paid[name].add(t);
      assert.ok(lease.until >= now + need[name] * MINUTE);
    }
    const sum = total(storage);
    assert.deepEqual([sum.api, sum.reader], [paid.api.size, paid.reader.size]);
    for (const name of Object.keys(ALL)) assert.ok(sum[name] <= ALL[name]);
  }
  assert.ok(grants > 100, `${grants}`);
});

// --- Containers that do not stop

test("one that outlives its time blocks every grant, and is charged for it once", async () => {
  const storage = new Storage();
  const { leases } = await granted(ask(storage, NOW, { api: 8, reader: 8 }));
  const end = NOW + 8 * MINUTE;
  assert.equal(check(storage, { now: end - MINUTE - 1, instance: "reader", epoch: 1 }).ok, true);
  assert.equal(check(storage, { now: end - MINUTE, instance: "reader", epoch: 1 }).reason, "expired");
  stopped(storage, { now: end, instance: "api", epoch: leases.api.epoch });
  assert.equal(check(storage, { now: end, instance: "api", epoch: 1 }).reason, "stopped");

  const late = end + 20 * MINUTE;
  for (const use of ["other", "price"]) {
    await denied(storage.again(), () => ask(storage, late, { api: 8 }, { use }), "not_stopped", "reader");
  }
  assert.deepEqual(stopped(storage.again(), { now: late, instance: "reader", epoch: 1 }), { ok: true });
  // A repeat, or a later one, adds nothing.
  assert.deepEqual(stopped(storage.again(), { now: late + 50 * MINUTE, instance: "reader", epoch: 1 }), { ok: true });

  // While it does not fit, it stays owed. Refused calls do not make it go away.
  const tight = (now) => ({ periods: [period(now, { limits: { ...ALL, vcpu: 43 } })] });
  for (let i = 0; i < 3; i++) {
    await denied(storage, () => ask(storage.again(), late, { api: 8 }, tight(late)), "over_limit", "vcpu");
  }
  await granted(ask(storage, late, { api: 8 }));
  assert.deepEqual(minutes(storage).other, { api: 16, reader: 28 });
  await granted(ask(storage, late, { api: 8, reader: 8 }));
  assert.deepEqual(minutes(storage).other, { api: 16, reader: 36 });
});

test("time that ran over a period's end is charged on both sides, and none of it is lost", async () => {
  const END = FROM + 30 * DAY;
  const old = (now) => period(now, { to: END });
  for (const gap of [0, 2 * DAY]) {
    const storage = new Storage();
    await granted(ask(storage, END - 10 * MINUTE, { reader: 5 }, { periods: [old(END - 10 * MINUTE)] }));
    const now = END + gap + 7 * MINUTE;
    stopped(storage, { now, instance: "reader", epoch: 1 });
    const from = END + gap;
    const periods = [period(now, { from, to: from + 30 * DAY })];
    const answer = await ask(storage, now, { api: 8 }, { periods });
    if (gap) {
      // Two unknown days are more than a whole month's memory.
      assert.deepEqual(answer, { ok: false, reason: "over_limit", about: "gib" });
      continue;
    }
    assert.deepEqual(storage.book.periods.map(({ spent }) => spent.other), [
      { api: 0, reader: 10 * MINUTE },
      { api: 8 * MINUTE, reader: 7 * MINUTE },
    ]);
  }
});

test("a late word about an older lease changes nothing", async () => {
  const storage = new Storage();
  await granted(ask(storage, NOW, { api: 8 }));
  await granted(ask(storage, NOW + MINUTE, { api: 20 })); // it goes on, so there is a new lease
  const old = { now: NOW + 2 * MINUTE, instance: "api", epoch: 1 };
  await denied(storage, async () => stopped(storage, old), "old_epoch");
  assert.equal(check(storage, old).reason, "old_epoch");
  assert.equal(check(storage.again(), { ...old, epoch: 2 }).until, NOW + 21 * MINUTE);
});

// --- Runs in a day

const today = (storage) => storage.disk.get("today");
const day = (now) => new Date(now).toISOString().slice(0, 10);

test("20 runs a day together, counting what the older counter already has", async () => {
  for (const before of [undefined, 0, 18, 19, 20, 25]) {
    const storage = new Storage();
    if (before !== undefined) storage.kv.put("today", { day: day(NOW), count: before });
    const all = [];
    for (let i = 0; i < 24; i++) all.push(await ask(storage.again(), NOW, { api: 8 }, { start: run(i, i) }));
    const free = Math.max(0, 20 - (before ?? 0));
    assert.deepEqual(all.map(({ ok }) => ok), Array.from({ length: 24 }, (_, i) => i < free));
    if (free < 24) assert.equal(all.at(-1).reason, "day_limit");
    assert.deepEqual(today(storage), { day: day(NOW), count: Math.max(before ?? 0, 20) });
  }
  // Yesterday's does not count, and what cannot be read lets nobody through.
  const storage = new Storage();
  storage.kv.put("today", { day: day(NOW - DAY), count: 20 });
  await granted(ask(storage, NOW, { api: 8 }, { start: run(1, 1) }));
  assert.deepEqual(today(storage), { day: day(NOW), count: 1 });
  const counts = ["1", -1, 0.5, undefined].map((count) => ({ day: day(NOW), count }));
  for (const bad of [null, 5, {}, { day: "x", count: 1 }, ...counts]) {
    storage.kv.put("today", bad);
    await denied(storage, () => ask(storage, NOW, { api: 8 }, { start: run(1, 2) }), "bad_state", "today");
  }
  storage.kv.put("today", { day: day(NOW + DAY), count: 1 });
  await denied(storage, () => ask(storage, NOW, { api: 8 }, { start: run(1, 2) }), "clock");
});

test("two runs a day for each member, whoever else is there", async () => {
  const storage = new Storage();
  for (const owner of [1, 2]) {
    for (const key of [1, 2]) await granted(ask(storage, NOW, { api: 8 }, { start: run(owner, key) }));
    await denied(storage, () => ask(storage, NOW, { api: 8 }, { start: run(owner, 3) }), "member_limit");
  }
  assert.equal(today(storage).count, 4);
  stopped(storage, { now: NOW, instance: "api", epoch: 1 });
  await granted(ask(storage, NOW + DAY, { api: 8 }, { start: run(1, 3) }));
  assert.equal(today(storage).count, 1);
});

test("the same key gives the same run, before any day, quota, approval or lease is looked at", async () => {
  const midnight = Math.ceil(NOW / DAY) * DAY;
  const now = midnight - MINUTE;
  const storage = new Storage();
  storage.kv.put("today", { day: day(now), count: 19 });
  const first = await granted(ask(storage, now, { api: 63, reader: 62 }, { start: run(1, 1) }));
  const kept = structuredClone(storage.disk);
  for (const [later, more] of [
    [now, {}],
    [midnight, {}],
    [midnight + 5 * MINUTE, { periods: undefined }],
    [midnight + 5 * MINUTE, { until: undefined }],
  ]) {
    const answer = await ask(storage.again(), later, { api: 63 }, { start: run(1, 1), ...more });
    assert.deepEqual(answer, { ok: true, replayed: true, leases: first.leases });
  }
  // Days later it is still known. It says that nothing may start on it.
  const late = await ask(storage.again(), now + 30 * DAY, { api: 63 }, { start: run(1, 1) });
  assert.deepEqual(late, { ok: true, replayed: true, leases: {} });
  await denied(storage, () => ask(storage, midnight, { api: 8 }, { start: run(1, 1, "b") }), "key_conflict");
  assert.deepEqual(storage.disk, kept);
  // Someone else's key is their own.
  assert.equal((await granted(ask(storage, midnight, { api: 8 }, { start: run(2, 1, "b") }))).replayed, false);
});

test("a run that does not fit takes no slot", async () => {
  const storage = new Storage();
  const periods = [period(NOW, { limits: { ...ALL, vcpu: 124 } })];
  const more = { start: run(1, 1), periods };
  await denied(storage, () => ask(storage, NOW, { api: 63, reader: 62 }, more), "over_limit", "vcpu");
  assert.equal(storage.disk.size, 0);
});

test("calls at the same time: one slot for a key, and never one too many", async () => {
  const storage = new Storage();
  const same = await Promise.all(Array.from({ length: 10 }, () => ask(storage, NOW, { api: 8 }, { start: run(1, 1) })));
  assert.equal(same.filter(({ replayed }) => replayed === false).length, 1);
  assert.equal(today(storage).count, 1);
  assert.equal(minutes(storage).other.api, 8);

  const many = await Promise.all(
    Array.from({ length: 60 }, (_, i) => ask(storage, NOW, { api: 8 }, { start: run(2 + Math.floor(i / 3), i) })),
  );
  assert.equal(many.filter(({ ok }) => ok).length, 19);
  assert.equal(today(storage).count, 20);

  // The last minutes of a budget go to one of them.
  const tight = new Storage();
  const periods = [period(NOW, { limits: { ...ALL, vcpu: 125 } })];
  const race = ["api", "reader"].map((name) => ask(tight, NOW, { [name]: 63 }, { periods }));
  assert.deepEqual((await Promise.all(race)).map(({ ok }) => ok), [true, false]);
});

// --- Crashes

test("a crash at any moment leaves all or nothing, and trying again pays once", async () => {
  // Yesterday's state, with an old key to clear away and an overrun to charge.
  const make = async () => {
    const storage = new Storage();
    await granted(ask(storage, NOW, { api: 8 }, { start: run(9, 9) }));
    stopped(storage, { now: NOW + 9 * MINUTE, instance: "api", epoch: 1 });
    storage.disk.set("capacity:start:old", { owner: "x", digest: "x", at: NOW - 60 * DAY });
    return storage;
  };
  const now = NOW + DAY;
  const go = (storage) => ask(storage, now, { api: 63, reader: 62 }, { start: run(1, 1) });
  const clean = await make();
  const before = structuredClone(clean.disk);
  const answer = await granted(go(clean));
  const after = structuredClone(clean.disk);
  assert.ok(!after.has("capacity:start:old"));

  let crashes = 0;
  for (let at = 0; ; at++) {
    const storage = await make();
    storage.crashAt = at;
    const survived = await go(storage).then(() => true, () => false);
    if (survived) break;
    crashes += 1;
    assert.deepEqual(storage.disk, before);
    assert.deepEqual(await go(storage.again()), answer);
    assert.deepEqual(storage.disk, after);
  }
  assert.ok(crashes >= 7, `${crashes}`);

  // Stored, but the answer was lost.
  const storage = await make();
  storage.losesAnswer = true;
  await assert.rejects(go(storage));
  assert.deepEqual(storage.disk, after);
  assert.deepEqual(await go(storage.again()), { ...answer, replayed: true });
  assert.deepEqual(storage.disk, after);

  // The same for an extension without a run: the same moment asked for again costs nothing.
  const until = { api: now + 63 * MINUTE + 30_000 };
  const longer = (on) => reserve(on, { now: now + MINUTE, use: "other", until, periods: [period(now)] });
  const lost = storage.again();
  lost.losesAnswer = true;
  await assert.rejects(longer(lost));
  const spent = total(storage);
  await granted(longer(storage.again()));
  assert.deepEqual(total(storage), spent);
});

// --- The clock

test("a clock that slips back a little uses the latest time, and one that jumps back is refused", async () => {
  const midnight = Math.ceil(NOW / DAY) * DAY;
  const storage = new Storage();
  const { leases } = await granted(ask(storage, midnight, { api: 8 }, { start: run(1, 1) }));
  // It does not go back to yesterday's quota, and does not pay for time before the lease.
  const slipped = midnight - MINUTE;
  await granted(ask(storage, slipped, { api: 9 }, { start: run(1, 2), periods: [period(midnight)] }));
  assert.deepEqual(today(storage), { day: day(midnight), count: 2 });
  assert.equal(minutes(storage).other.api, 8);
  for (const now of [slipped - 1, midnight - DAY]) {
    await denied(storage, () => ask(storage, now, { api: 8 }, { start: run(1, 1) }), "clock");
    await denied(storage, async () => stopped(storage, { now, instance: "api", epoch: 1 }), "clock");
    assert.equal(check(storage, { now, instance: "api", epoch: leases.api.epoch }).reason, "clock");
  }
  // One that is a day or more ahead finds the metering too old.
  const ahead = midnight + DAY + 1;
  stopped(storage, { now: midnight, instance: "api", epoch: 1 });
  await denied(storage, () => ask(storage, ahead, { api: 8 }, { periods: [period(midnight)] }), "stale_metering");
});

// --- What is stored

test("a deleted member's keys stop working, and what they took stays counted", async () => {
  const storage = new Storage();
  await granted(ask(storage, NOW, { api: 8 }, { start: run(1, 1) }));
  await granted(ask(storage, NOW, { api: 9 }, { start: run(2, 1) }));
  const before = total(storage);
  for (let i = 0; i < 3; i++) assert.deepEqual(await forget(storage.again(), { now: NOW, owner: id(1) }), { ok: true });
  const kept = structuredClone(storage.disk);
  for (const key of [1, 2]) {
    await denied(storage, () => ask(storage.again(), NOW, { api: 8 }, { start: run(1, key) }), "owner_gone");
  }
  assert.deepEqual([total(storage), today(storage).count], [before, 2]);
  assert.equal((await ask(storage, NOW, { api: 9 }, { start: run(2, 1) })).replayed, true);
  assert.deepEqual(storage.disk, kept);
  assert.equal([...storage.disk.keys()].filter((name) => name.startsWith("capacity:")).length, 2);
  // Nobody can be deleted into a free slot for the others.
  storage.kv.put("today", { day: day(NOW), count: 19 });
  await granted(ask(storage, NOW, { api: 9 }, { start: run(3, 1) }));
  await forget(storage, { now: NOW, owner: id(3) });
  await denied(storage, () => ask(storage, NOW, { api: 9 }, { start: run(4, 1) }), "day_limit");
});

test("nothing that was given is stored as it is", async () => {
  const storage = new Storage();
  const start = { owner: "owner-canary", key: "key-canary-0123456789abcdef", digest: "c0ffee".repeat(10) + "abcd" };
  await granted(ask(storage, NOW, { api: 8 }, { start }));
  const text = JSON.stringify([...storage.disk]);
  for (const value of Object.values(start)) assert.ok(!text.includes(value));
  assert.deepEqual(Object.keys(storage.book).sort(), ["day", "leases", "members", "periods", "seen"]);
});

test("asking for the same again and again writes nothing", async () => {
  const storage = new Storage();
  await granted(ask(storage, NOW, { api: 8, reader: 8 }, { start: run(1, 1) }));
  const kept = structuredClone(storage.disk);
  Object.assign(storage, { reads: 0, writes: 0 });
  for (let i = 0; i < 1000; i++) {
    await granted(ask(storage, NOW, { api: 8, reader: 8 }));
    await granted(ask(storage, NOW, { api: 8, reader: 8 }, { start: run(1, 1) }));
  }
  assert.deepEqual([storage.reads, storage.writes], [1000 * (1 + 3), 0]);
  assert.deepEqual(storage.disk, kept);
});

test("400 full days stay small, and each call touches a few entries", async (t) => {
  const storage = new Storage();
  const most = { keys: 0, bytes: 0, book: 0, reads: 0, writes: 0 };
  const FIRST = Math.floor(FROM / DAY) * DAY + DAY;
  const times = [];
  for (let d = 0; d < 400; d++) {
    const from = FROM + Math.floor((FIRST + d * DAY - FROM) / (28 * DAY)) * 28 * DAY;
    for (let i = 0; i < 20; i++) {
      const now = FIRST + d * DAY + i * 10 * MINUTE;
      const periods = [period(now, { from, to: from + 28 * DAY })];
      Object.assign(storage, { reads: 0, writes: 0 });
      const began = performance.now();
      const start = run(i % 10, d * 20 + i);
      const { leases } = await granted(ask(storage, now, { api: 1.5, reader: 1.5 }, { start, periods }));
      times.push(performance.now() - began);
      if (i) {
        most.reads = Math.max(most.reads, storage.reads);
        most.writes = Math.max(most.writes, storage.writes);
      } else if (d % 50 === 0) await forget(storage, { now, owner: id(5000 + d) });
      stopAll(storage, now + 1.5 * MINUTE, leases);
    }
    most.keys = Math.max(most.keys, storage.disk.size);
    most.bytes = Math.max(most.bytes, JSON.stringify([...storage.disk]).length);
    most.book = Math.max(most.book, JSON.stringify(storage.book).length);
  }
  times.sort((a, b) => a - b);
  t.diagnostic(`${JSON.stringify(most)}, median ${times[4000].toFixed(3)} ms, slowest ${times.at(-1).toFixed(1)} ms`);
  assert.deepEqual([most.reads, most.writes], [4, 3]);
  assert.ok(most.keys <= 2 + 36 * 20 + 2, `${most.keys} keys`);
  assert.ok(most.book < 8000, `${most.book} bytes in the book`);
  assert.ok(storage.book.periods.length <= 16);
});
