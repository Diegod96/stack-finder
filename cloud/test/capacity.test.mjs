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
// What a refusal must leave alone: the keys, the day's count, the leases and all that was spent.
// It may keep a newer approval, newer metering and the time.
function taken({ disk }) {
  const { leases = {}, members = {}, periods = [] } = disk.get("capacity") ?? {};
  const spent = periods.map((one) => ({ from: one.from, spent: one.spent }));
  const some = spent.filter((one) => Object.values(one.spent).some(({ api, reader }) => api || reader));
  return structuredClone([[...disk].filter(([key]) => key !== "capacity"), leases, members, some]);
}
async function denied(storage, answer, reason, about) {
  const before = taken(storage);
  assert.deepEqual(await answer(), { ok: false, reason, ...(about && { about }) });
  assert.deepEqual(taken(storage), before);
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
      const storage = new Storage();
      await denied(storage, () => ask(storage, NOW, { api: 8 }, { periods, ...more }), reason, about);
    }
  }
  await granted(ask(new Storage(), NOW, { api: 8 }, { periods: [period(NOW, { meteredAt: NOW - DAY })] }));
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
  let revision = 1;
  const both = (a, b) => () => {
    revision += 1; // the limits differ each time
    return ask(storage, now, need, { periods: [period(now, { revision, ...a }), next(now, { revision, ...b })] });
  };
  await denied(storage, () => ask(storage, now, need), "no_approval");
  await denied(storage, () => ask(storage, now, need, { periods: [next(now)] }), "no_approval");
  await denied(storage, both({}, { from: END + 1, to: END + 30 * DAY }), "period_changed");
  await denied(storage, both({}, { limits: NONE }), "over_limit", "gib");
  await denied(storage, both({ limits: NONE }, {}), "over_limit", "gib");
  await granted(both({}, {})());
  const [before, after] = storage.book.periods.map(({ spent }) => spent.other);
  assert.deepEqual(before, { api: 3 * MINUTE + 1, reader: 3 * MINUTE + 1 });
  assert.deepEqual(after, { api: 60 * MINUTE - 1, reader: 59 * MINUTE - 1 });

  // Up to the last moment one period is enough, and from then on only the next will do.
  const edge = new Storage();
  const start = END - 8 * MINUTE;
  await granted(ask(edge, start, { api: 8 }, { periods: [period(start), next(start, { limits: NONE })] }));
  const second = { periods: [next(END, { revision: 2 })] };
  await denied(edge, () => ask(edge, END, { api: 8 }, second), "not_stopped", "api");
  stopped(edge, { now: END, instance: "api", epoch: 1 });
  await denied(edge, () => ask(edge, END, { api: 8 }), "no_approval");
  const none = period(END, { revision: 2, limits: NONE });
  await granted(ask(edge, END, { api: 8 }, { periods: [none, ...second.periods] }));
  assert.deepEqual(edge.book.periods.map(({ spent }) => spent.other.api / MINUTE), [8, 8]);
  // An approval for a period that is not needed yet does not get in the way.
  const early = new Storage();
  await granted(ask(early, NOW, { api: 8 }, { periods: [period(NOW), next(NOW, { limits: NONE })] }));
  assert.equal(early.book.periods[1].spent.other.api, 0);
  // Sums of long ago are cleared away.
  stopped(early, { now: NOW + 8 * MINUTE, instance: "api", epoch: 1 });
  for (const [days, left] of [[371, 3], [399, 4], [427, 4]]) {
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
  assert.deepEqual(stopped(storage.again(), { now: late, instance: "reader", epoch: 1 }), { ok: true });

  // While it does not fit, it stays owed. Refused calls do not make it go away.
  const tight = (now) => ({ periods: [period(now, { revision: 2, limits: { ...ALL, vcpu: 43 } })] });
  const wide = (now) => ({ periods: [period(now, { revision: 3 })] });
  for (let i = 0; i < 3; i++) {
    await denied(storage, () => ask(storage.again(), late, { api: 8 }, tight(late)), "over_limit", "vcpu");
  }
  await granted(ask(storage, late, { api: 8 }, wide(late)));
  assert.deepEqual(minutes(storage).other, { api: 16, reader: 28 });
  await granted(ask(storage, late, { api: 8, reader: 8 }, wide(late)));
  assert.deepEqual(minutes(storage).other, { api: 16, reader: 36 });
});

test("time that ran over a period's end is charged on both sides, and none of it is lost", async () => {
  const END = FROM + 30 * DAY;
  const old = (now) => period(now, { to: END });
  // Five minutes paid, twelve owed: five in the old period and seven in the new one.
  const make = async (gap = 0) => {
    const storage = new Storage();
    await granted(ask(storage, END - 10 * MINUTE, { reader: 5 }, { periods: [old(END - 10 * MINUTE)] }));
    stopped(storage, { now: END + gap + 7 * MINUTE, instance: "reader", epoch: 1 });
    return storage;
  };
  const now = END + 7 * MINUTE;
  const next = (more) => period(now, { from: END, to: END + 30 * DAY, ...more });
  const tight = (vcpu) => ({ revision: 2, limits: { ...ALL, vcpu } });
  const settled = [
    { api: 0, reader: 10 * MINUTE },
    { api: 8 * MINUTE, reader: 7 * MINUTE },
  ];
  const storage = await make();
  await granted(ask(storage, now, { api: 8 }, { periods: [next()] }));
  assert.deepEqual(storage.book.periods.map(({ spent }) => spent.other), settled);

  // Each period must be able to pay for its own part, whoever asks. Until then nothing starts.
  for (const [a, b, ...why] of [
    [tight(5), {}, "over_limit", "vcpu"],
    [tight(9), {}, "over_limit", "vcpu"],
    [{}, tight(14), "over_limit", "vcpu"],
    [tight(9), tight(14), "over_limit", "vcpu"],
    [{ meteredAt: now - DAY - 1 }, {}, "stale_metering"],
  ]) {
    const poor = await make();
    for (const use of ["other", "price"]) {
      const more = { use, periods: [period(now, { to: END, ...a }), next({ price: { api: 8, reader: 0 }, ...b })] };
      const go = () => ask(poor.again(), now, { api: 8 }, more);
      if (why[0] === "stale_metering") poor.disk.get("capacity").periods[0].meteredAt = a.meteredAt;
      await denied(poor, go, ...why);
      const alone = { ...more, periods: more.periods.slice(1) };
      // With old figures, a call that no longer names the old period settles it. See the end of the file.
      if (why[0] !== "stale_metering") await denied(poor, () => ask(poor.again(), now, { api: 8 }, alone), ...why);
      const withRun = { ...more, use: "other", start: run(1, 1) };
      await denied(poor, () => ask(poor.again(), now, { api: 8 }, withRun), ...why);
    }
    assert.equal(poor.book.leases.reader.stoppedAt, now);
    // When both can, it is paid where it belongs.
    const rich = { revision: 3, limits: ALL };
    const periods = [period(now, { to: END, ...rich }), next(rich)];
    await granted(ask(poor, now, { api: 8 }, { periods }));
    assert.deepEqual(poor.book.periods.map(({ spent }) => spent.other), settled);
    assert.equal(poor.book.leases.reader.stoppedAt, undefined);
  }

  // The daily job's share is kept from it in both periods, until an approval gives that up.
  for (const [a, b] of [[10, 0], [0, 15], [10, 15]]) {
    const share = await make();
    const kept = (vcpu, api, revision) => ({ revision, limits: { ...ALL, vcpu }, price: { api, reader: 0 } });
    const both = (one, two, revision) => [
      period(now, { to: END, ...kept(19, one, revision) }),
      next(kept(21, two, revision)),
    ];
    for (const use of ["other", "price"]) {
      const more = { use, periods: both(a, b, 2) };
      await denied(share, () => ask(share.again(), now, { api: 8 }, more), "over_limit", "vcpu");
      assert.equal(share.book.leases.reader.stoppedAt, now);
    }
    await granted(ask(share, now, { api: 8 }, { periods: both(0, 0, 3) }));
    assert.deepEqual(share.book.periods.map(({ spent }) => spent.other), settled);
  }

  // Time in a period that nobody approved is not moved to another one.
  const unknown = await make(2 * DAY);
  const later = END + 2 * DAY + 7 * MINUTE;
  const from = END + 2 * DAY;
  for (const use of ["other", "price"]) {
    const more = { use, periods: [period(later, { from, to: from + 30 * DAY, price: { api: 60, reader: 0 } })] };
    await denied(unknown, () => ask(unknown.again(), later, { api: 8 }, more), "not_paid", "reader");
  }
  assert.equal(unknown.book.leases.reader.stoppedAt, later);
});

test("time that ran into a month nobody approved is still owed the month after, and to that month", async () => {
  const [B, C] = [FROM + 30 * DAY, FROM + 60 * DAY];
  const storage = new Storage();
  const begin = B - 5 * MINUTE;
  await granted(ask(storage, begin, { api: 5 }, { periods: [period(begin, { to: B })] }));
  stopped(storage, { now: B + 7 * MINUTE, instance: "api", epoch: 1 });
  const now = C + 5 * DAY;
  const month = (from, more) => period(now, { from, to: from + 30 * DAY, ...more });
  const go = (periods) => ask(storage.again(), now, { api: 8 }, { periods });
  await denied(storage, () => go([month(C)]), "not_paid", "api");
  await denied(storage, () => go([month(B, { limits: { ...ALL, vcpu: 6 } }), month(C)]), "over_limit", "vcpu");
  await granted(go([month(B, { revision: 2 }), month(C)]));
  const spent = [FROM, B, C].map((from) => storage.book.periods.find((one) => one.from === from).spent.other.api);
  assert.deepEqual(spent, [5 * MINUTE, 7 * MINUTE, 8 * MINUTE]);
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
  await granted(ask(storage, now, { api: 63, reader: 62 }, { start: run(1, 1) }));
  const kept = taken(storage);
  for (const [later, more] of [
    [now, {}],
    [midnight, {}],
    [midnight + 5 * MINUTE, { periods: undefined }],
    [midnight + 5 * MINUTE, { until: undefined }],
  ]) {
    const answer = await ask(storage.again(), later, { api: 63 }, { start: run(1, 1), ...more });
    assert.deepEqual(answer, { ok: true, replayed: true, leases: {} });
  }
  const after = midnight + 5 * MINUTE;
  await denied(storage, () => ask(storage, after, { api: 8 }, { start: run(1, 1, "b") }), "key_conflict");
  // Someone else's key is their own.
  const others = storage.again();
  others.disk = structuredClone(storage.disk);
  assert.equal((await granted(ask(others, after, { api: 8 }, { start: run(2, 1, "b") }))).replayed, false);
  const late = await ask(storage.again(), now + 30 * DAY, { api: 63 }, { start: run(1, 1) });
  assert.deepEqual(late, { ok: true, replayed: true, leases: {} });
  assert.deepEqual(taken(storage), kept);
});

test("a run that does not fit takes no slot", async () => {
  const storage = new Storage();
  const periods = [period(NOW, { limits: { ...ALL, vcpu: 124 } })];
  const more = { start: run(1, 1), periods };
  await denied(storage, () => ask(storage, NOW, { api: 63, reader: 62 }, more), "over_limit", "vcpu");
  assert.deepEqual([...storage.disk.keys()], ["capacity"]);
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
  assert.deepEqual(await go(storage.again()), { ok: true, replayed: true, leases: {} });
  // The time is still reserved, so asking for it without the run costs nothing.
  assert.deepEqual(await ask(storage.again(), now, { api: 63, reader: 62 }), answer);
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
  const slipped = midnight - MINUTE / 2;
  await granted(ask(storage, slipped, { api: 8.5 }, { start: run(1, 2), periods: [period(midnight)] }));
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

test("a clock that runs back cannot undo an answer", async () => {
  const at = (storage, minute) => check(storage.again(), { now: NOW + minute * MINUTE, instance: "api", epoch: 1 });
  const storage = new Storage();
  await granted(ask(storage, NOW, { api: 8 }));
  assert.equal(at(storage, 6.9).ok, true);
  assert.equal(at(storage, 7).reason, "expired");
  assert.equal(at(storage, 6.8).reason, "expired");
  assert.equal(at(storage, 5).reason, "clock");
  // Also when no answer was a no, it never gets back a whole minute.
  const quiet = new Storage();
  await granted(ask(quiet, NOW, { api: 60 }));
  for (let t = 0; t < 40; t += 0.25) {
    assert.equal(at(quiet, t).ok, true);
    if (t >= 1) assert.equal(at(quiet, t - 1).reason, "clock");
  }
});

// --- What is not up to date allows nothing

const VERSIONS = [
  ["revision", "limits", "stale_approval"],
  ["revision", "price", "stale_approval"],
  ["meteredAt", "used", "stale_metering"],
  ["meteredAt", "others", "stale_metering"],
];
for (const [version, part, stale] of VERSIONS) {
  test(`a refusal keeps newer ${part}, so that a delayed older one opens nothing`, async () => {
    const storage = new Storage();
    const now = NOW + MINUTE;
    const old = period(now, { meteredAt: NOW });
    const strict = { limits: { ...ALL, vcpu: 7 }, price: { api: 1793, reader: 0 } };
    strict.used = strict.others = { ...NONE, vcpu: 1793 };
    const newer = { ...old, [version]: old[version] + 1, [part]: strict[part] };
    const { leases } = await granted(ask(storage, NOW, { api: 8 }, { periods: [old] }));
    const until = { api: leases.api.until };
    const go = (one, more) => () => reserve(storage.again(), { now, use: "other", until, periods: [one], ...more });
    await denied(storage, go(newer), "over_limit", "vcpu");
    await denied(storage, go(old), stale);
    await denied(storage, go(old, { until: { api: until.api + MINUTE } }), stale);
    await denied(storage, go(old, { start: run(1, 1) }), stale);
    // What runs already must stop as well.
    assert.equal(check(storage.again(), { now, instance: "api", epoch: 1 }).reason, "over_limit");
    // The same version with other numbers is refused, whichever way they differ.
    await denied(storage, go({ ...newer, [part]: old[part] }), "approval_conflict", version);
    // A later one that allows it again makes the same lease good, for free.
    const again = { ...newer, [version]: newer[version] + 1, [part]: old[part] };
    assert.deepEqual((await granted(go(again)())).leases, leases);
    assert.equal(check(storage.again(), { now, instance: "api", epoch: 1 }).ok, true);
    assert.equal(total(storage).api, 8);
  });
}

test("news of one period is kept, whatever is wrong with the other or with the rest of it", async () => {
  const END = FROM + 31 * DAY;
  const now = END - 10 * MINUTE;
  const later = now + MINUTE;
  const at = (time, a, b) => [period(time, a), period(time, { from: END, to: END + 28 * DAY, ...b })];
  const none = { revision: 2, limits: NONE };
  const [currentNone, nextNone] = at(later, none, none);
  const [current, next] = at(later);
  const bad = { ...current, limits: undefined };
  for (const [name, periods] of Object.entries({
    "only the next": [nextNone],
    "only the current": [currentNone],
    "a malformed current one": [bad, nextNone],
    "a malformed next one": [currentNone, { ...next, used: {} }],
    "no next one": [currentNone, null],
    "no dates": [currentNone, { ...next, to: 0 }],
    "no current one": [null, nextNone],
    "no dates in the current one": [{ ...current, to: 0 }, nextNone],
    "a stale current one": [{ ...current, meteredAt: now - 1 }, nextNone],
    "an older current one": [{ ...current, revision: 0 }, nextNone],
    "other dates": [currentNone, { ...next, from: END + 1 }],
    "the wrong order": [nextNone, current],
    "too many": [current, next, nextNone],
    "bad metering": [{ ...currentNone, used: null }],
    "metering from the future": [current, { ...nextNone, meteredAt: later + 1 }],
    "other prices": [current, { ...next, revision: 2, rates: { ...RATES, gb: 43 } }],
  })) {
    // With a lease over both periods, with only the current one known, and with nothing known at all.
    for (const first of [at(now), at(now).slice(0, 1), undefined]) {
      const storage = new Storage();
      const end = now + 30 * MINUTE;
      if (first) await granted(ask(storage, now, { api: first.length === 2 ? 30 : 8 }, { periods: first }));
      const go = (given, until = end, more) =>
        reserve(storage.again(), { now: later, use: "other", until: { api: until }, periods: given, ...more });
      const before = taken(storage);
      assert.equal((await go(periods)).ok, false, name);
      // A lease that ends before the next period has nothing to do with news of that one.
      const live = check(storage.again(), { now: later, instance: "api", epoch: 1 });
      if (first?.length !== 1) assert.equal(live.ok, false, name);
      for (const until of [end, end + MINUTE]) {
        assert.equal((await go([current, next], until)).reason, "stale_approval", name);
        assert.equal((await go([current, next], until, { start: run(1, 1) })).reason, "stale_approval", name);
      }
      assert.deepEqual(taken(storage), before);
    }
  }
  // The same for newer metering beside a bad approval.
  const storage = new Storage();
  await granted(ask(storage, now, { api: 30 }, { periods: at(now) }));
  const used = { ...next, revision: 0, used: { ...NONE, vcpu: 1800 } };
  await denied(storage, () => ask(storage, later, { api: 29 }, { periods: [current, used] }), "stale_approval");
  assert.equal(check(storage.again(), { now: later, instance: "api", epoch: 1 }).reason, "over_limit");
});

test("news of the next period is kept from the day it can come, with nothing else known", async () => {
  const END = FROM + 31 * DAY;
  const now = END - 10 * MINUTE;
  const at = (time, more) => period(time, { from: END, to: END + 28 * DAY, ...more });
  const used = { ...NONE, vcpu: 1800 };
  for (const early of [FROM, NOW, END - DAY, now - MINUTE, now]) {
    for (const [news, reason] of [
      [{ revision: 2, limits: NONE }, "stale_approval"],
      [{ revision: 2, limits: NONE, used: undefined }, "stale_approval"],
      [{ revision: 2, rates: { ...RATES, gib: 1501 } }, "stale_approval"],
      [{ used }, "stale_metering"],
      [{ used, limits: undefined }, "stale_metering"],
    ]) {
      const storage = new Storage();
      const go = (periods, more) =>
        ask(storage.again(), now, { api: 30 }, { periods, start: run(1, 1), ...more });
      await denied(storage, () => ask(storage, early, { api: 8 }, { periods: [at(early, news)] }), ...refusal(news));
      // The older one is a moment behind in what it counted, or in what was approved.
      const old = at(now, reason === "stale_metering" ? { meteredAt: early - 1 } : {});
      await denied(storage, () => go([period(now), old]), reason);
      await denied(storage, () => go([period(now), old], { start: undefined }), reason);
      assert.equal(today(storage), undefined);
      // What is really newer opens it again, whatever came between.
      const after = now + 1;
      const periods = [period(after), at(after, { revision: 3 })];
      await granted(ask(storage.again(), after, { api: 30 }, { periods, start: run(1, 1) }));
    }
  }
  function refusal(news) {
    if ("used" in news && news.used === undefined) return ["bad_approval", "used"];
    return "limits" in news && news.limits === undefined ? ["bad_approval", "limits"] : ["no_approval"];
  }
});

test("dates that came with nothing valid do not keep out the right ones", async () => {
  const wrong = { from: FROM + DAY / 2, to: FROM + DAY / 2 + 30 * DAY };
  const { rates, limits, ...rest } = period(NOW);
  for (const [name, bad] of Object.entries({
    "only dates": wrong,
    "nothing valid": { ...period(NOW), ...wrong, limits: null, used: null },
    "no versions": { ...period(NOW), ...wrong, revision: undefined, meteredAt: undefined },
    "metering from the future": { ...rest, ...wrong, meteredAt: NOW + 1 },
  })) {
    const storage = new Storage();
    for (const periods of [[bad], [bad, bad], [null, bad]]) {
      assert.equal((await ask(storage, NOW, { api: 8 }, { periods })).ok, false, name);
      assert.deepEqual(storage.book.periods, [], name);
    }
    await granted(ask(storage.again(), NOW, { api: 8 }));
  }
});

test("half an approval opens nothing, and nothing that is sent makes it throw", async () => {
  const { limits, price, rates, revision, ...metering } = period(NOW);
  const { used, others, meteredAt, ...approval } = period(NOW);
  for (const [half, reason] of [[metering, "bad_approval"], [approval, "bad_approval"]]) {
    const storage = new Storage();
    for (const more of [{}, { use: "price" }, { start: run(1, 1) }]) {
      const answer = await ask(storage.again(), NOW, { api: 8 }, { periods: [half], ...more });
      assert.equal(answer.reason, reason);
    }
    assert.deepEqual(taken(storage), taken(new Storage()));
    assert.equal(storage.book.periods.length, 1);
    // Both halves, each valid by itself, are as good as one that is whole.
    await granted(ask(storage.again(), NOW, { api: 8 }));
  }
  const none = { from: 1n, to: Symbol("x"), revision: 1n, meteredAt: {}, limits: 1n, used: [], price: "x", rates: 1 };
  for (const key of Object.keys(none)) {
    const storage = new Storage();
    const next = period(NOW, { from: FROM + 31 * DAY, to: FROM + 59 * DAY, revision: 2 });
    const answer = await ask(storage, NOW, { api: 8 }, { periods: [{ ...period(NOW), [key]: none[key] }, next] });
    assert.equal(answer.reason, "bad_approval", key);
    assert.equal(storage.book.periods.at(-1).revision, 2, key);
  }
});

test("the daily job cannot pay for other work that ran on, from its own share", async () => {
  const at = (now, more) => [period(now, { limits: { ...ALL, vcpu: 10 }, price: { api: 8, reader: 0 }, ...more })];
  for (const instance of ["api", "reader"]) {
    const storage = new Storage();
    await granted(ask(storage, NOW, { [instance]: 2 }, { periods: at(NOW) }));
    const now = NOW + 3 * MINUTE;
    stopped(storage, { now, instance, epoch: 1 });
    const kept = taken(storage);
    for (const more of [{ use: "price" }, { use: "other" }, { start: run(1, 1) }]) {
      for (const need of [{ api: 2 }, { reader: 2 }, { api: 2, reader: 2 }]) {
        const go = () => ask(storage.again(), now, need, { periods: at(now), ...more });
        await denied(storage, go, "over_limit", "vcpu");
      }
    }
    assert.deepEqual(taken(storage), kept);
    assert.equal(storage.book.leases[instance].stoppedAt, now);
    // One more minute, and the whole share is there for the daily job.
    const enough = { use: "price", periods: at(now, { revision: 2, limits: { ...ALL, vcpu: 11 } }) };
    await granted(ask(storage, now, { api: 8 }, enough));
    assert.deepEqual(minutes(storage).price, { api: 8, reader: 0 });
    assert.equal(minutes(storage).other[instance], 3);
  }
});

test("both containers run on over a period's end, and each period pays its own part", async () => {
  const END = FROM + 31 * DAY;
  const begin = END - 10 * MINUTE;
  const now = END + 6 * MINUTE;
  const at = (time, a, b) => [period(time, a), period(time, { from: END, to: END + 28 * DAY, ...b })];
  const share = { api: 5, reader: 4 };
  // The daily job pays 5 + 4. Then 5 + 6 are owed in the old period, and 6 + 5 in the new one.
  for (const [a, b, isEnough] of [
    [20, 20, true],
    [19, 20, false],
    [20, 19, false],
  ]) {
    const storage = new Storage();
    const first = { use: "price", periods: at(begin, { price: share }, { price: share }) };
    const { leases } = await granted(ask(storage, begin, share, first));
    stopped(storage, { now: END + 5 * MINUTE, instance: "reader", epoch: leases.reader.epoch });
    stopped(storage, { now, instance: "api", epoch: leases.api.epoch });
    const terms = (vcpu) => ({ revision: 2, price: share, limits: { ...ALL, vcpu } });
    const more = { use: "price", periods: at(now, terms(a), terms(b)) };
    if (!isEnough) {
      for (const use of ["price", "other"]) {
        await denied(storage, () => ask(storage.again(), now, share, { ...more, use }), "over_limit", "vcpu");
      }
      continue;
    }
    const answer = await granted(ask(storage, now, share, more));
    for (const [instance, { epoch }] of Object.entries(answer.leases)) {
      assert.equal(check(storage.again(), { now, instance, epoch }).ok, true);
    }
    assert.deepEqual(storage.book.periods.map(({ spent }) => spent), [
      { price: { api: 5 * MINUTE, reader: 4 * MINUTE }, other: { api: 5 * MINUTE, reader: 6 * MINUTE } },
      { price: { api: 5 * MINUTE, reader: 4 * MINUTE }, other: { api: 6 * MINUTE, reader: 5 * MINUTE } },
    ]);
  }
});

test("time that was paid for one use can be used up by the other, when that one is allowed now", async () => {
  for (const [first, second, bad, ...why] of [
    ["price", "other", { price: { api: 1793, reader: 0 } }, "over_limit", "vcpu"],
    ["other", "price", { price: { api: 0, reader: 0 }, limits: { ...ALL, vcpu: 7 } }, "over_limit", "vcpu"],
  ]) {
    const storage = new Storage();
    const at = (more) => [period(NOW, { price: { api: 8, reader: 0 }, ...more })];
    const { leases } = await granted(ask(storage, NOW, { api: 8 }, { use: first, periods: at() }));
    stopAll(storage, NOW, leases);
    const strict = { use: second, periods: at({ revision: 2, ...bad }) };
    if (first === "price") strict.periods[0].limits = { ...ALL, vcpu: 1792 };
    await denied(storage, () => ask(storage.again(), NOW, { api: 5 }, strict), ...why);
    const good = { use: second, periods: at({ revision: 3 }) };
    const { api } = (await granted(ask(storage, NOW, { api: 5 }, good))).leases;
    assert.equal(check(storage, { now: NOW, instance: "api", epoch: api.epoch }).ok, true);
    assert.equal(total(storage).api, 8);
  }
});

test("a period far from now is not remembered, however often it is sent", async () => {
  const storage = new Storage();
  for (let i = 1; i < 50; i++) {
    const from = FROM + i * 31 * DAY;
    const two = [0, 31 * DAY].map((more) => period(NOW, { from: from + more, to: from + more + 31 * DAY }));
    await denied(storage, () => ask(storage, NOW, { api: 8 }, { periods: two }), "no_approval");
  }
  assert.equal(storage.book.periods.length, 1); // only the very next one
  await granted(ask(storage, NOW, { api: 8 }));
  for (let i = 1; i < 50; i++) {
    const from = FROM + i * 31 * DAY;
    const one = [period(NOW, { from, to: from + 31 * DAY })];
    await denied(storage, () => ask(storage, NOW, { api: 8 }, { periods: one }), "no_approval");
  }
  assert.equal(storage.book.periods.length, 2);
});

test("a run inside a lease for the other use must be good for both, or it takes no slot", async () => {
  // Opened for the daily job, whose share is then taken away.
  const price = new Storage();
  const periods = [period(NOW, { price: { api: 8, reader: 0 } })];
  await granted(ask(price, NOW, { api: 8 }, { use: "price", periods }));
  const gone = [period(NOW, { revision: 2 })];
  for (const minute of [5, 8]) {
    const more = { periods: gone, start: run(1, 1) };
    await denied(price, () => ask(price.again(), NOW, { api: minute }, more), "price_limit", "api");
  }
  assert.equal(today(price), undefined);
  // Opened for a run, and then the daily job gets all that is left.
  const other = new Storage();
  await granted(ask(other, NOW, { api: 8 }));
  const share = [period(NOW, { revision: 2, price: { api: 1793, reader: 0 } })];
  for (const minute of [5, 8]) {
    const more = { use: "price", periods: share };
    await denied(other, () => ask(other.again(), NOW, { api: minute }, more), "over_limit", "vcpu");
  }
});

test("whatever is granted passes the check at the same moment, for each container", async () => {
  let seed = 11;
  const random = (n) => (seed = (seed * 48_271) % 2_147_483_647) % n;
  const seen = { granted: 0, inside: 0, mixed: 0, both: 0, refused: 0, crossing: 0 };
  for (let round = 0; round < 150; round++) {
    const storage = new Storage();
    const END = FROM + 31 * DAY;
    let now = END - (5 + random(40)) * MINUTE;
    let revision = 1;
    let terms = [];
    const newTerms = () => {
      terms = [0, 1].map(() => ({
        limits: { ...ALL, vcpu: 20 + random(150) },
        price: { api: random(40), reader: random(40) },
      }));
    };
    newTerms();
    for (let i = 0; i < 25; i++) {
      now += random(5) * MINUTE;
      if (random(6) === 0) {
        revision += 1;
        newTerms();
      }
      const periods = [
        period(now, { revision, ...terms[0] }),
        period(now, { from: END, to: END + 28 * DAY, revision, ...terms[1] }),
      ];
      const open = storage.book?.leases ?? {};
      for (const [instance, { epoch, open: isOpen, until }] of Object.entries(open)) {
        if (isOpen && (now >= until || random(5) === 0)) stopped(storage, { now, instance, epoch });
      }
      const before = storage.book?.leases ?? {};
      const use = random(2) ? "price" : "other";
      const [api, reader] = [2 + random(20), 2 + random(20)];
      const need = [{ api }, { reader }, { api, reader }];
      const kept = taken(storage);
      const more = { use, periods, ...(use === "other" && random(2) && { start: run(i, i) }) };
      const answer = await ask(storage, now, need[random(3)], more);
      if (!answer.ok) {
        seen.refused += 1;
        assert.deepEqual(taken(storage), kept);
        continue;
      }
      const given = Object.entries(answer.leases);
      seen.granted += 1;
      seen.both += given.length === 2;
      for (const [instance, lease] of given) {
        assert.deepEqual(check(storage.again(), { now, instance, epoch: lease.epoch }), { ok: true, ...lease });
        seen.inside += before[instance]?.epoch === lease.epoch;
        seen.mixed += before[instance]?.epoch === lease.epoch && before[instance].use !== use;
        seen.crossing += now < END && lease.until > END;
      }
    }
  }
  for (const [name, count] of Object.entries(seen)) assert.ok(count > 50, `${name}: ${count}`);
});

test("a newer approval is kept whatever else is wrong with the call", async () => {
  const later = NOW + MINUTE;
  const none = { revision: 2, limits: NONE };
  const calls = {
    until: { until: {} },
    start: { start: null },
    use: { use: "free" },
    replay: { start: run(1, 1) },
    conflict: { start: run(1, 1, "b") },
    gone: { start: run(2, 1) },
    "stale metering": { periods: [period(NOW, { ...none, meteredAt: NOW - 1 })] },
    "too short": { periods: [period(later, none)], until: { reader: FROM + 32 * DAY } },
  };
  for (const [name, more] of Object.entries(calls)) {
    const storage = new Storage();
    await granted(ask(storage, NOW, { api: 8 }, { start: run(1, 1) }));
    await forget(storage, { now: NOW, owner: id(2) });
    await ask(storage.again(), later, { api: 8 }, { periods: [period(later, none)], ...more });
    await denied(storage, () => ask(storage.again(), later, { api: 8 }), "stale_approval");
    assert.equal(check(storage, { now: later, instance: "api", epoch: 1 }).ok, false, name);
  }
});

test("a known key gives nobody a lease, whoever runs now", async () => {
  for (const next of [{ start: run(2, 2) }, { use: "price" }]) {
    const storage = new Storage();
    const periods = [period(NOW, { price: { api: 60, reader: 60 } })];
    const { leases } = await granted(ask(storage, NOW, { api: 8, reader: 2 }, { start: run(1, 1), periods }));
    stopAll(storage, NOW, leases);
    await granted(ask(storage, NOW, { api: 9, reader: 2 }, { periods, ...next }));
    const kept = taken(storage);
    // Also with other metering, none at all, or while the reader is overdue.
    for (const [minute, given] of [[0, periods], [1, undefined], [1, [period(NOW + MINUTE)]], [3, periods]]) {
      const more = { start: run(1, 1), periods: given };
      const answer = await ask(storage.again(), NOW + minute * MINUTE, { api: 8 }, more);
      assert.deepEqual(answer, { ok: true, replayed: true, leases: {} });
    }
    assert.deepEqual(taken(storage), kept);
  }
});

test("one that stopped early starts again only for the time that is approved now", async () => {
  const END = FROM + 31 * DAY;
  const now = END - 10 * MINUTE;
  const next = (more) => period(now, { from: END, to: END + 28 * DAY, ...more });
  const make = async () => {
    const storage = new Storage();
    const { leases } = await granted(ask(storage, now, { api: 30 }, { periods: [period(now), next()] }));
    stopAll(storage, now, leases);
    return storage;
  };
  const storage = await make();
  const spent = structuredClone(storage.book.periods.map((one) => one.spent));
  const short = await granted(ask(storage, now, { api: 5 }));
  assert.deepEqual(short.leases.api, { until: now + 5 * MINUTE, stopBy: now + 4 * MINUTE, epoch: 2 });
  assert.equal(check(storage, { now: now + 4 * MINUTE, instance: "api", epoch: 2 }).reason, "expired");
  // It outlives that, but not what was paid. So nothing is owed, and longer costs nothing.
  await denied(storage, () => ask(storage, now + 6 * MINUTE, { api: 3 }), "not_stopped", "api");
  stopped(storage, { now: now + 6 * MINUTE, instance: "api", epoch: 2 });
  assert.equal(storage.book.leases.api.stoppedAt, undefined);
  const later = now + 6 * MINUTE;
  await granted(ask(storage, later, { api: 24 }, { periods: [period(later), next({ meteredAt: later })] }));
  assert.deepEqual(storage.book.periods.map((one) => one.spent), spent);

  for (const [periods, ...why] of [
    [[period(now)], "no_approval"],
    [[period(now), next({ revision: 2, limits: NONE })], "over_limit", "gib"],
    [[period(now), next({ meteredAt: now - 1 })], "stale_metering"],
    [[period(now), next({ revision: 0 })], "stale_approval"],
  ]) {
    const other = await make();
    await denied(other, () => ask(other, now, { api: 20 }, { periods }), ...why);
  }

  // One that is still open keeps its end, so a shorter question needs both approvals too.
  const open = new Storage();
  await granted(ask(open, now, { api: 30 }, { periods: [period(now), next()] }));
  await denied(open, () => ask(open, now, { api: 5 }), "no_approval");
});

test("a container may not go on while the other is overdue, or its extra time is not paid", async () => {
  const storage = new Storage();
  await granted(ask(storage, NOW, { api: 20, reader: 2 }));
  const api = (minute) => check(storage.again(), { now: NOW + minute * MINUTE, instance: "api", epoch: 1 });
  assert.equal(api(1.9).ok, true);
  assert.deepEqual(api(2), { ok: false, reason: "not_stopped", about: "reader" });
  stopped(storage, { now: NOW + 5 * MINUTE, instance: "reader", epoch: 1 });
  assert.deepEqual(api(5), { ok: false, reason: "not_paid", about: "reader" });
  const now = NOW + 5 * MINUTE;
  await granted(reserve(storage, { now, use: "other", until: { api: NOW + 20 * MINUTE }, periods: [period(now)] }));
  assert.equal(api(5).ok, true);
  assert.deepEqual(minutes(storage).other, { api: 20, reader: 5 });
});

test("a lease ends early when its metering gets too old, until there is a newer one", async () => {
  const storage = new Storage();
  const periods = [period(NOW, { meteredAt: NOW - DAY + 5 * MINUTE })];
  const { leases } = await granted(ask(storage, NOW, { api: 20 }, { periods }));
  const at = (now) => check(storage.again(), { now, instance: "api", epoch: 1 });
  assert.equal(at(NOW + 5 * MINUTE).ok, true);
  assert.equal(at(NOW + 5 * MINUTE + 1).reason, "stale_metering");
  const now = NOW + 6 * MINUTE;
  const until = { api: leases.api.until };
  await granted(reserve(storage, { now, use: "other", until, periods: [period(now)] }));
  assert.equal(at(now).ok, true);
  assert.equal(total(storage).api, 20);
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
  assert.deepEqual(Object.keys(storage.book).sort(), ["cleaned", "day", "leases", "members", "periods", "seen"]);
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

test("deleted members are cleared away without any run, and none costs a look at all the keys", async (t) => {
  const storage = new Storage();
  for (let i = 0; i < 20; i++) await ask(storage, NOW, { api: 8 }, { start: run(i, i) });
  const most = { keys: 0, bytes: 0, reads: 0, writes: 0, daily: 0 };
  for (let d = 0; d < 100; d++) {
    for (let i = 0; i < 50; i++) {
      Object.assign(storage, { reads: 0, writes: 0 });
      await forget(storage, { now: NOW + d * DAY + i * MINUTE, owner: id(10_000 + d * 50 + i) });
      if (i) {
        most.reads = Math.max(most.reads, storage.reads);
        most.writes = Math.max(most.writes, storage.writes);
      } else most.daily = Math.max(most.daily, storage.reads + storage.writes);
    }
    most.keys = Math.max(most.keys, storage.disk.size);
    most.bytes = Math.max(most.bytes, JSON.stringify([...storage.disk]).length);
  }
  t.diagnostic(JSON.stringify(most));
  assert.ok(most.keys <= 2 + 20 + 36 * 50, `${most.keys} keys`);
  assert.deepEqual([most.reads, most.writes], [2, 2]);
  assert.ok(![...storage.disk.keys()].some((key) => key.startsWith("capacity:start:")));
  // Again for the same member: nothing more.
  Object.assign(storage, { reads: 0, writes: 0 });
  await forget(storage, { now: NOW + 99 * DAY + 49 * MINUTE, owner: id(10_000 + 99 * 50 + 49) });
  assert.deepEqual([storage.reads, storage.writes], [2, 0]);
  // A refused call clears them too, and so does a look at a lease.
  for (const [days, call] of [
    [200, (now) => ask(storage, now, {}, { periods: undefined })],
    [300, (now) => check(storage, { now, instance: "api", epoch: 1 })],
  ]) {
    await forget(storage, { now: NOW + (days - 60) * DAY, owner: id(days) });
    assert.equal((await call(NOW + days * DAY)).ok, false);
    assert.deepEqual([...storage.disk.keys()].sort(), ["capacity", "today"]);
  }
});

test("looking at a lease every five seconds for an hour writes at most twice a minute", async () => {
  const storage = new Storage();
  await granted(ask(storage, NOW, { api: 63 }));
  Object.assign(storage, { reads: 0, writes: 0 });
  for (let s = 5; s <= 3600; s += 5) {
    assert.equal(check(storage, { now: NOW + s * 1000, instance: "api", epoch: 1 }).ok, true);
  }
  assert.deepEqual([storage.reads, storage.writes], [720, 120]);
});

test("400 full days stay small, and each call touches a few entries", async (t) => {
  const storage = new Storage();
  const most = { keys: 0, bytes: 0, book: 0, reads: 0, writes: 0, daily: 0 };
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
      } else most.daily = Math.max(most.daily, storage.reads + storage.writes);
      if (!i && d % 50 === 0) await forget(storage, { now, owner: id(5000 + d) });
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

// An alarm that comes after the end of a billing period leaves a debt in the one that is over, whose
// figures are never new again. `from24th(n)` is as approved.js gives them: metered at the start of each day.
const END = Date.UTC(2027, 0, 24);
const from24th = (n, more = {}) => ({
  ...period(0),
  from: Date.UTC(2026, 11 + n, 24),
  to: Date.UTC(2026, 12 + n, 24),
  price: { api: 31 * 16, reader: 31 * 15 },
  ...more,
});
const at = (storage, now, n, old = {}) => {
  const meteredAt = now - (now % DAY);
  const periods = [from24th(n, { meteredAt, ...old }), from24th(n + 1, { meteredAt })];
  return reserve(storage, { now, use: "other", until: { api: now + 8 * MINUTE, reader: now + 7 * MINUTE }, periods });
};
/** Both were to be gone by 23:59:59, and the alarm that stops them comes `late` after that. */
async function lateAlarm(late, old) {
  const storage = new Storage();
  await granted(at(storage, END - 8 * MINUTE - 1000, 0, old));
  const until = { api: END - 1000, reader: END - MINUTE - 1000 };
  const stoppedAt = END - 1000 + late;
  for (const instance of ["api", "reader"]) {
    const { epoch } = storage.book.leases[instance];
    // The alarm comes twice.
    for (const now of [stoppedAt, stoppedAt + 1]) assert.ok(stopped(storage, { now, instance, epoch }).ok);
    assert.equal(storage.book.leases[instance].paid, until[instance]);
  }
  return { storage, now: stoppedAt + 1000, debt: { api: late, reader: stoppedAt - until.reader } };
}
/** The milliseconds of other work in each period. */
const counted = (storage, name) => storage.book.periods.map(({ spent }) => spent.other[name]);

test("a debt that a late alarm left in the period that is over is paid there, once", async () => {
  const { storage, now, debt } = await lateAlarm(2000);
  const before = { api: counted(storage, "api"), reader: counted(storage, "reader") };
  await granted(at(storage, now, 1));
  for (const [name, minutes] of [["api", 8], ["reader", 7]]) {
    // All but the last second of each debt was before midnight.
    assert.deepEqual(counted(storage, name), [
      before[name][0] + debt[name] - 1000,
      before[name][1] + 1000 + minutes * MINUTE,
      0,
    ]);
  }
  const after = structuredClone(storage.book.periods);
  await granted(at(storage, now, 1));
  assert.deepEqual(storage.book.periods, after, "not twice");
});

test("what the old period cannot pay is counted in the new one, in full and once", async () => {
  // Room in the old period for the two leases and not a millisecond more.
  const cost = 8 * 13_668 + 7 * 16_836;
  const full = { used: { ...NONE, cost: 30_000_000 - cost }, price: { api: 0, reader: 0 } };
  const { storage, now, debt } = await lateAlarm(2000, full);
  const old = storage.book.periods[0].spent;
  await granted(at(storage, now, 1));
  assert.deepEqual(storage.book.periods[0].spent, old, "not a millisecond more than the limit");
  assert.deepEqual(
    [counted(storage, "api")[1], counted(storage, "reader")[1]],
    [debt.api + 8 * MINUTE, debt.reader + 7 * MINUTE],
  );
  await granted(at(storage, now + 1, 1));
  assert.equal(counted(storage, "reader")[1], debt.reader + 7 * MINUTE + 1);
});

test("a debt that no period could hold closes the one that it is counted in, and not the next", async () => {
  const { storage, debt } = await lateAlarm(40 * 60 * MINUTE);
  const later = END + 2 * DAY;
  for (const now of [later, later + 1]) {
    assert.deepEqual(await at(storage, now, 1), { ok: false, reason: "over_limit", about: "gib" });
    assert.deepEqual([counted(storage, "api").at(-2), counted(storage, "reader").at(-2)], [debt.api, debt.reader]);
  }
  await granted(at(storage, Date.UTC(2027, 1, 24, 1), 2));
  assert.equal(storage.book.periods.at(-2).spent.other.api, 8 * MINUTE);
});
