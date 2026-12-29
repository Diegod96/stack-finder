// Counts what the two containers may cost, and how many runs may start. Not used by anything yet.
//
// It only keeps the books, in the storage of the one API object. Whoever starts a container, keeps
// one awake or stops one must ask here first and obey the answer. All input comes from our own code,
// never from a request. Without an approval that says otherwise, everything is refused.
//
// Each change is one synchronous transaction, so calls cannot get between each other, and a crash
// leaves all of it or none. Time that was reserved is never given back.

const MINUTE = 60_000;
const DAY = 24 * 60 * MINUTE;

const RUNS_PER_DAY = 20; // for everyone together, and in the same counter as worker.js
const RUNS_PER_MEMBER = 2; // a day
const MOST_AHEAD = 63 * MINUTE; // what one call may reserve: a run of an hour, with its start and end
const STOP_BEFORE = MINUTE; // stopping takes time too, and that time must already be paid for
const CLOCK_SLIP = MINUTE; // a clock may run back this much. We then use the latest time we saw
const METERING_LASTS = DAY;
const KEEP_STARTS = 35 * DAY; // after this only the API still knows a start key or a deleted member
const KEEP_PERIODS = 400 * DAY;

// Money is in units of 0.0000001 dollars, so that every price is a whole number.
// These are the prices in the plan: $0.009 for a GiB-hour of memory, $0.0012 for a vCPU-minute and
// $0.000252 for a GB-hour of disk. An approval must name the same ones, or the sums would be wrong.
const RATES = { gib: 1500, vcpu: 12_000, gb: 42 }; // for a minute
const RESOURCES = ["gib", "vcpu", "gb", "cost"];
const SIZES = { api: { gib: 1, vcpu: 1, gb: 4 }, reader: { gib: 3, vcpu: 1, gb: 8 } }; // as in worker.js
for (const size of Object.values(SIZES)) {
  size.cost = Object.keys(RATES).reduce((sum, name) => sum + size[name] * RATES[name], 0);
}
// The most this project may use in a billing period, whatever an approval says:
// 60 GiB-hours, 1,800 vCPU-minutes, 200 GB-hours and $3. In minutes, like all amounts here.
const MOST = { gib: 3600, vcpu: 1800, gb: 12_000, cost: 30_000_000 };

const BOOK = "capacity"; // the times, the periods and today's members
const START = "capacity:start:"; // one for each start key
const GONE = "capacity:gone:"; // one for each deleted member

// Reserves time before a container starts or stays awake longer, and with `start` also one of the
// day's runs. All of it or nothing.
//
//   until    { api, reader }: when each must be gone, with starting, idling and stopping included.
//            Leave out the one that is not needed. Time that is already reserved costs nothing more.
//   use      "price" for the daily job, which has its own share. "other" for everything else.
//   periods  the approvals for the billing periods that the time falls in, one or two:
//            { from, to, revision, meteredAt, rates, limits, used, others, price }
//            `limits` is for this account. `used` is what this project used and is not counted here,
//            `others` is what anything else used or may still use. All three as { gib, vcpu, gb, cost }.
//            `price` is the share of the daily job, as minutes of { api, reader }.
//   start    { owner, key, digest } of a run that the API has allowed. The same key again gives the
//            same run, takes nothing and reserves nothing. No lease in the answer means: do not start.
export async function reserve(storage, { now, use, until, periods, start }) {
  if (start !== undefined && !(isStart(start) && use === "other")) return no("invalid", "start");
  // Only hashes are stored. Ids and keys are random, so without the list of members they say nothing.
  const owner = start && (await hash(start.owner));
  const key = start && START + (await hash(start.owner, start.key));
  const digest = start && (await hash(start.owner, start.key, start.digest));

  return storage.transactionSync(() => {
    const { kv } = storage;
    const book = open(kv);
    const time = timeOf(book, now);
    if (!time) return no("clock");
    if (start) {
      if (kv.get(GONE + owner)) return no("owner_gone");
      const known = kv.get(key);
      if (known) {
        if (known.digest !== digest) return no("key_conflict");
        return { ok: true, replayed: true, leases: usable(book, time) };
      }
    }

    // Is it a fair question, and is it approved?
    if (!["price", "other"].includes(use)) return no("invalid", "use");
    const names = isObject(until) ? Object.keys(until) : [];
    const isTime = (name) =>
      Object.hasOwn(SIZES, name) &&
      isCount(until[name]) &&
      until[name] > time + STOP_BEFORE &&
      until[name] <= time + MOST_AHEAD;
    if (!names.length || !names.every(isTime)) return no("invalid", "until");
    const problem = badPeriods(book, periods, time);
    if (problem) return problem;
    const last = Math.max(...names.map((name) => until[name]));
    const needed = periods.filter(({ from, to }) => from < last && time < to);
    // Two of them always touch, so nothing between these moments is left out.
    if (!needed.length || needed[0].from > time || needed.at(-1).to < last) return no("no_approval");
    // One that outlived its time may still run, and nobody knows for how long.
    for (const [name, lease] of Object.entries(book.leases)) {
      if (lease.open && time >= lease.until) return no("not_stopped", name);
    }

    // The run. `book` is a copy, so until the end nothing is stored.
    const before = JSON.stringify(book);
    const day = new Date(time).toISOString().slice(0, 10);
    const isNewDay = book.day !== day;
    let count;
    if (start) {
      const today = kv.get("today");
      if (today !== undefined && !isToday(today)) return no("bad_state", "today");
      if (today?.day > day) return no("clock");
      if (isNewDay) Object.assign(book, { day, members: {} });
      count = today?.day === day ? today.count : 0;
      if (count >= RUNS_PER_DAY) return no("day_limit");
      const own = book.members[owner] ?? 0;
      if (own >= RUNS_PER_MEMBER) return no("member_limit");
      book.members[owner] = own + 1;
    }

    // The time.
    for (const { from, to, revision, meteredAt } of needed) {
      let period = book.periods.find((one) => one.from === from);
      if (!period) {
        period = { from, to, spent: { price: { api: 0, reader: 0 }, other: { api: 0, reader: 0 } } };
        book.periods.push(period);
      }
      Object.assign(period, { revision, meteredAt });
    }
    const spentIn = ({ from }) => book.periods.find((one) => one.from === from).spent;
    for (const [name, lease] of Object.entries(book.leases)) {
      if (!lease.stoppedAt) continue;
      // It ran on after its time. That is charged here. What fell between known periods goes to this one.
      const lost = charge(book, name, "other", lease.until, lease.stoppedAt);
      spentIn(needed[0]).other[name] += lost;
      delete lease.stoppedAt;
    }
    for (const name of names) {
      const lease = (book.leases[name] ??= { epoch: 0, until: 0, open: false });
      if (lease.open && until[name] <= lease.until) continue;
      charge(book, name, use, Math.max(time, lease.until), until[name]);
      lease.until = Math.max(lease.until, until[name]);
      lease.open = true;
      lease.epoch += 1;
    }
    for (const approval of needed) {
      const over = tooMuch(spentIn(approval), approval, use);
      if (over) return over;
    }

    if (start) {
      kv.put("today", { day, count: count + 1 });
      kv.put(key, { owner, digest, at: time });
      if (isNewDay) prune(kv, time);
    }
    if (JSON.stringify(book) !== before) save(kv, book, time);
    const leases = usable(book, time);
    return {
      ok: true,
      replayed: false,
      leases: Object.fromEntries(names.map((name) => [name, leases[name]])),
    };
  });
}

// May this container start, or go on, right now? Ask just before, with the epoch from the lease.
// It must be gone by `until`, so begin to stop it at `stopBy`.
export function check(storage, { now, instance, epoch }) {
  const book = open(storage.kv);
  const time = timeOf(book, now);
  if (!time) return no("clock");
  const lease = Object.hasOwn(SIZES, instance) ? book.leases[instance] : undefined;
  if (!lease) return no("no_lease");
  if (lease.epoch !== epoch) return no("old_epoch");
  if (!lease.open) return no("stopped");
  const live = usable(book, time)[instance];
  return live ? { ok: true, ...live } : no("expired");
}

// The container is certainly gone. Only say so when it is. Until then its time runs on, and once
// that is over nothing more is granted. An answer that belongs to an older lease changes nothing.
export function stopped(storage, { now, instance, epoch }) {
  return storage.transactionSync(() => {
    const book = open(storage.kv);
    const time = timeOf(book, now);
    if (!time) return no("clock");
    const lease = Object.hasOwn(SIZES, instance) ? book.leases[instance] : undefined;
    if (!lease) return no("no_lease");
    if (lease.epoch !== epoch) return no("old_epoch");
    if (lease.open) {
      lease.open = false;
      if (time > lease.until) lease.stoppedAt = time; // the next grant pays for this
      save(storage.kv, book, time);
    }
    return { ok: true };
  });
}

// A member was deleted. Late calls and old start keys of theirs are refused from now on. What their
// runs took stays counted, without saying whose it was.
export async function forget(storage, { now, owner }) {
  if (!isId(owner)) return no("invalid", "owner");
  const who = await hash(owner);
  return storage.transactionSync(() => {
    const { kv } = storage;
    const book = open(kv);
    const time = timeOf(book, now);
    if (!time) return no("clock");
    if (!kv.get(GONE + who)) kv.put(GONE + who, { at: time });
    for (const [key, known] of [...kv.list({ prefix: START })]) {
      if (known.owner === who) kv.delete(key);
    }
    if (book.members[who]) {
      delete book.members[who];
      save(kv, book, time);
    }
    return { ok: true };
  });
}

const no = (reason, about) => ({ ok: false, reason, ...(about && { about }) });
const isObject = (value) => typeof value === "object" && value !== null && !Array.isArray(value);
const isCount = (value) => Number.isSafeInteger(value) && value >= 0;
const isId = (value) => typeof value === "string" && /^[A-Za-z0-9_-]{1,128}$/.test(value);
const hasAll = (value, names) => isObject(value) && names.every((name) => isCount(value[name]));

// A key must be long enough that nobody makes the same one twice.
function isStart(start) {
  if (!isObject(start) || !isId(start.owner) || !isId(start.key) || start.key.length < 22) return false;
  return typeof start.digest === "string" && /^[0-9a-f]{64}$/.test(start.digest);
}

function isToday(today) {
  return isObject(today) && /^\d{4}-\d\d-\d\d$/.test(today.day) && isCount(today.count);
}

function open(kv) {
  return kv.get(BOOK) ?? { seen: 0, leases: {}, periods: [], day: "", members: {} };
}

function save(kv, book, time) {
  book.seen = time;
  book.periods = book.periods.filter(({ to }) => to > time - KEEP_PERIODS);
  kv.put(BOOK, book);
}

function prune(kv, time) {
  for (const prefix of [START, GONE]) {
    for (const [key, { at }] of [...kv.list({ prefix })]) {
      if (at < time - KEEP_STARTS) kv.delete(key);
    }
  }
}

// The time to use. Never earlier than one we used before. Nothing if the clock cannot be right.
function timeOf({ seen }, now) {
  if (!isCount(now) || now < seen - CLOCK_SLIP || now >= Date.UTC(9999, 0)) return undefined;
  return Math.max(now, seen);
}

// The leases that still allow work.
function usable({ leases }, time) {
  const live = Object.entries(leases).filter(([, one]) => one.open && time < one.until - STOP_BEFORE);
  return Object.fromEntries(
    live.map(([name, { until, epoch }]) => [name, { until, stopBy: until - STOP_BEFORE, epoch }]),
  );
}

function badPeriods(book, periods, time) {
  if (!Array.isArray(periods) || !periods.length) return no("no_approval");
  if (periods.length > 2) return no("bad_approval", "periods");
  for (const period of periods) {
    if (!isObject(period)) return no("bad_approval", "periods");
    const { from, to, revision, meteredAt, rates } = period;
    const days = (to - from) / DAY;
    if (!isCount(from) || !isCount(to) || days < 28 || days > 31) return no("bad_approval", "dates");
    if (!isCount(revision)) return no("bad_approval", "revision");
    if (!isCount(meteredAt) || meteredAt > time) return no("bad_approval", "meteredAt");
    if (time - meteredAt > METERING_LASTS) return no("stale_metering");
    for (const name of ["limits", "used", "others"]) {
      if (!hasAll(period[name], RESOURCES)) return no("bad_approval", name);
    }
    if (!hasAll(period.price, Object.keys(SIZES))) return no("bad_approval", "price");
    if (!isObject(rates) || Object.keys(RATES).some((name) => rates[name] !== RATES[name])) {
      return no("bad_approval", "rates");
    }
    for (const known of book.periods) {
      if (known.from === from && known.to === to) {
        if (revision < known.revision) return no("stale_approval");
        if (meteredAt < known.meteredAt) return no("stale_metering");
      } else if (known.from < to && from < known.to) return no("period_changed");
    }
  }
  if (periods.length === 2 && periods[0].to !== periods[1].from) return no("bad_approval", "periods");
  return undefined;
}

// Adds the time to each period it falls in. Gives back what fell in none.
function charge(book, name, use, from, to) {
  let left = Math.max(0, to - from);
  for (const period of book.periods) {
    const inside = Math.max(0, Math.min(to, period.to) - Math.max(from, period.from));
    period.spent[use][name] += inside;
    left -= inside;
  }
  return left;
}

// All sums are whole numbers, far below what a number can hold exactly. Compared so that anything
// that is not a number is refused too.
function tooMuch(spent, { limits, used, others, price }, use) {
  if (use === "price") {
    for (const name of Object.keys(SIZES)) {
      if (!(spent.price[name] <= price[name] * MINUTE)) return no("price_limit", name);
    }
  }
  for (const resource of RESOURCES) {
    let sum = 0;
    for (const [name, size] of Object.entries(SIZES)) {
      // Other work must leave alone what the daily job may still need.
      const kept = use === "price" ? 0 : Math.max(0, price[name] * MINUTE - spent.price[name]);
      sum += (spent.price[name] + spent.other[name] + kept) * size[resource];
    }
    const room = Math.min(MOST[resource], limits[resource] - others[resource]) - used[resource];
    if (!(sum <= room * MINUTE)) return no("over_limit", resource);
  }
  return undefined;
}

async function hash(...parts) {
  const bytes = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(JSON.stringify(parts)));
  return Array.from(new Uint8Array(bytes), (byte) => byte.toString(16).padStart(2, "0")).join("");
}
