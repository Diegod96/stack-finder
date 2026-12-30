// Counts what the two containers may cost, and how many runs may start.
//
// It only keeps the books, in the storage of the one API object. Whoever starts a container, keeps
// one awake or stops one must ask here first and obey the answer. All input comes from our own code,
// never from a request. Without an approval that says otherwise, everything is refused.
//
// Each change is one synchronous transaction, so calls cannot get between each other, and a crash
// leaves all of it or none. Time that was reserved is never given back. A refusal spends nothing, but
// it does keep what makes us stricter: a newer approval, newer metering and the latest time.

const MINUTE = 60_000;
const DAY = 24 * 60 * MINUTE;

const RUNS_PER_DAY = 20; // for everyone together, and in the same counter as worker.js
const RUNS_PER_MEMBER = 2; // a day
const MOST_AHEAD = 63 * MINUTE; // what one call may reserve
const STOP_BEFORE = MINUTE; // stopping takes time too, and that time must already be paid for
// A clock may run back this much, and then we use the latest time we stored. That one is at most as
// much behind the latest time we saw, so together a clock never gets back a whole minute.
const CLOCK_SLIP = MINUTE / 2;
const METERING_LASTS = DAY;
const KEEP_STARTS = 35 * DAY; // after this only the API still knows a start key or a deleted member
const KEEP_PERIODS = 400 * DAY;
const LONGEST = 31 * DAY; // a billing period, so the next one never begins later than this from now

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
const START = "capacity:start:"; // one for each start key, sorted by member
const GONE = "capacity:gone:"; // one for each deleted member

// Reserves time before a container starts or stays awake longer, and with `start` also one of the
// day's runs. All of it or nothing. Asking again for time that is reserved already costs nothing, and
// is the way to go on under a newer approval.
//
//   until    { api, reader }: when each must be gone, with starting, idling and stopping included.
//            Leave out the one that is not needed.
//   use      "price" for the daily job, which has its own share. "other" for everything else.
//   periods  the approvals for the billing periods that the time falls in, one or two:
//            { from, to, revision, limits, price, meteredAt, used, others, rates }
//            `limits` is for this account and `price` the share of the daily job, as minutes of
//            { api, reader }. They and `rates` may not change without a higher `revision`.
//            `used` is what this project used and is not counted here, `others` is what anything else
//            used or may still use. Neither may change without a later `meteredAt`.
//            `limits`, `used` and `others` are { gib, vcpu, gb, cost }.
//            `from` and `to` never change. What is new is remembered also when the call is refused,
//            but not for a period that begins more than 31 days from now.
//   start    { owner, key, digest } of a run that the API has allowed. The same key again says
//            `replayed`, takes nothing and allows nothing: to start a container, ask without `start`.
export async function reserve(storage, { now, use, until, periods, start }) {
  const isWrong = start !== undefined && !(isStart(start) && use === "other");
  if (isWrong) start = undefined;
  // Only hashes are stored. Ids and keys are random, so without the list of members they say nothing.
  const owner = start && (await hash(start.owner));
  const key = start && `${START}${owner}:${await hash(start.key)}`;
  const digest = start && (await hash(start.owner, start.key, start.digest));

  return change(storage, now, (kv, stored, time) => {
    const problem = learn(stored, periods, time);
    if (isWrong) return no("invalid", "start");
    if (start) {
      if (kv.get(GONE + owner)) return no("owner_gone");
      const known = kv.get(key);
      if (known && known.digest !== digest) return no("key_conflict");
      if (known) return { ok: true, replayed: true, leases: {} };
    }
    if (problem) return problem;

    if (!["price", "other"].includes(use)) return no("invalid", "use");
    const names = isObject(until) ? Object.keys(until) : [];
    const isTime = (name) =>
      Object.hasOwn(SIZES, name) &&
      isCount(until[name]) &&
      until[name] > time + STOP_BEFORE &&
      until[name] <= time + MOST_AHEAD;
    if (!names.length || !names.every(isTime)) return no("invalid", "until");

    settleOld(stored, periods, time);

    // From here on we work on a copy, and a refusal throws it away.
    const book = structuredClone(stored);
    for (const name of names) book.leases[name] ??= { epoch: 0, until: 0, paid: 0, open: false };
    // One that is still open keeps its later end, so that end must be approved as well.
    const ends = names.map((name) => {
      const lease = book.leases[name];
      return lease.open ? Math.max(lease.until, until[name]) : until[name];
    });
    const last = Math.max(...ends);
    if (!covering(periods, time, last)) return no("no_approval");
    const needed = covering(book.periods, time, last);

    for (const [name, lease] of Object.entries(book.leases)) {
      if (!lease.stoppedAt) continue;
      // It ran on after its time. Each period that it did so in must be known, and must be able to pay
      // for it as other work, whoever asks now. Only then does this call count.
      const owing = covering(book.periods, lease.paid, lease.stoppedAt);
      if (!owing) return no("not_paid", name);
      charge(book, name, "other", lease.paid, lease.stoppedAt);
      const debt = unfunded(owing, time, "other");
      if (debt) return debt;
      delete lease.stoppedAt;
    }
    const loose = exposed(book, time);
    if (loose) return loose;

    let count;
    const day = new Date(time).toISOString().slice(0, 10);
    if (start) {
      const today = kv.get("today");
      if (today !== undefined && !isToday(today)) return no("bad_state", "today");
      if (today?.day > day) return no("clock");
      if (book.day !== day) Object.assign(book, { day, members: {} });
      count = today?.day === day ? today.count : 0;
      if (count >= RUNS_PER_DAY) return no("day_limit");
      const own = book.members[owner] ?? 0;
      if (own >= RUNS_PER_MEMBER) return no("member_limit");
      book.members[owner] = own + 1;
    }

    names.forEach((name, i) => {
      const lease = book.leases[name];
      if (lease.open && ends[i] === lease.until) return;
      charge(book, name, use, Math.max(time, lease.paid), ends[i]);
      // A stopped one that starts again may have paid for longer than it is now allowed to run.
      const paid = Math.max(lease.paid, ends[i]);
      Object.assign(lease, { epoch: lease.epoch + 1, until: ends[i], paid, open: true, use });
    });
    // A lease that was open already may be for the other use, and must be good for that one too.
    const refusal =
      unfunded(needed, time, use) ?? names.map((name) => barred(book, time, book.leases[name])).find(Boolean);
    if (refusal) return refusal;

    if (start) {
      kv.put("today", { day, count: count + 1 });
      kv.put(key, { digest, at: time });
    }
    Object.assign(stored, book);
    const leases = Object.fromEntries(names.map((name) => [name, deadline(book.leases[name])]));
    return { ok: true, replayed: false, leases };
  });
}

// May this container start, or go on, right now? Ask just before, with the epoch from the lease.
// It must be gone by `until`, so begin to stop it at `stopBy`, or at once when the answer is no.
export function check(storage, { now, instance, epoch }) {
  return change(storage, now, (kv, book, time) => {
    const lease = leaseOf(book, instance);
    if (!lease) return no("no_lease");
    if (lease.epoch !== epoch) return no("old_epoch");
    if (!lease.open) return no("stopped");
    if (time >= lease.until - STOP_BEFORE) return no("expired");
    return barred(book, time, lease) ?? { ok: true, ...deadline(lease) };
  });
}

// The container is certainly gone. Only say so when it is. Until then its time runs on, and once
// that is over nothing more is granted. An answer that belongs to an older lease changes nothing.
export function stopped(storage, { now, instance, epoch }) {
  return change(storage, now, (kv, book, time) => {
    const lease = leaseOf(book, instance);
    if (!lease) return no("no_lease");
    if (lease.epoch !== epoch) return no("old_epoch");
    if (lease.open) {
      lease.open = false;
      if (time > lease.paid) lease.stoppedAt = time; // the next grant pays for this
    }
    return { ok: true };
  });
}

// A member was deleted. Late calls and old start keys of theirs are refused from now on. What their
// runs took stays counted, without saying whose it was.
export async function forget(storage, { now, owner }) {
  if (!isId(owner)) return no("invalid", "owner");
  const who = await hash(owner);
  return change(storage, now, (kv, book, time) => {
    if (!kv.get(GONE + who)) {
      kv.put(GONE + who, { at: time });
      for (const [key] of [...kv.list({ prefix: `${START}${who}:` })]) kv.delete(key);
      delete book.members[who];
    }
    return { ok: true };
  });
}

const no = (reason, about) => ({ ok: false, reason, ...(about && { about }) });
const isObject = (value) => typeof value === "object" && value !== null && !Array.isArray(value);
const isCount = (value) => Number.isSafeInteger(value) && value >= 0;
const isId = (value) => typeof value === "string" && /^[A-Za-z0-9_-]{1,128}$/.test(value);
const hasAll = (value, names) => isObject(value) && names.every((name) => isCount(value[name]));
const leaseOf = (book, name) => (Object.hasOwn(SIZES, name) ? book.leases[name] : undefined);
const deadline = ({ until, epoch }) => ({ until, stopBy: until - STOP_BEFORE, epoch });

// A key must be long enough that nobody makes the same one twice.
function isStart(start) {
  if (!isObject(start) || !isId(start.owner) || !isId(start.key) || start.key.length < 22) return false;
  return typeof start.digest === "string" && /^[0-9a-f]{64}$/.test(start.digest);
}

function isToday(today) {
  return isObject(today) && /^\d{4}-\d\d-\d\d$/.test(today.day) && isCount(today.count);
}

// Every call goes through here. The book is stored when it changed. The time is stored with it, with
// every refusal, and when it moved enough, so that a clock that runs back cannot undo an answer.
function change(storage, now, work) {
  return storage.transactionSync(() => {
    const { kv } = storage;
    const book = kv.get(BOOK) ?? { seen: 0, cleaned: 0, leases: {}, periods: [], day: "", members: {} };
    if (!isCount(now) || now < book.seen - CLOCK_SLIP || now >= Date.UTC(9999, 0)) return no("clock");
    const time = Math.max(now, book.seen);
    const before = JSON.stringify(book);
    if (time - book.cleaned >= DAY) clean(kv, book, time);
    const answer = work(kv, book, time);
    const moved = time - book.seen;
    if (JSON.stringify(book) !== before || moved >= CLOCK_SLIP || (moved && !answer.ok)) {
      kv.put(BOOK, { ...book, seen: time });
    }
    return answer;
  });
}

// Once a day, whoever calls and whatever the answer is.
// ponytail: reads every key of the last 35 days. Sort them by day if there are ever many thousands.
function clean(kv, book, time) {
  book.cleaned = time;
  book.periods = book.periods.filter(({ to }) => to > time - KEEP_PERIODS);
  for (const prefix of [START, GONE]) {
    for (const [key, { at }] of [...kv.list({ prefix })]) {
      if (at < time - KEEP_STARTS) kv.delete(key);
    }
  }
}

// Remembers what is new in the approvals, also when the call is then refused. Each period, and in it
// the approval and the metering, stands by itself: what is wrong with one does not hide another.
function learn(book, periods, time) {
  if (!Array.isArray(periods) || !periods.length) return no("no_approval");
  let problem;
  for (const period of periods) {
    if (!isObject(period)) {
      problem ??= no("bad_approval", "periods");
      continue;
    }
    const { from, to } = period;
    if (!isCount(from) || !isCount(to) || to - from < 28 * DAY || to - from > LONGEST) {
      problem ??= no("bad_approval", "dates");
      continue;
    }
    let known = book.periods.find((one) => one.from === from && one.to === to);
    if (!known) {
      if (book.periods.some((one) => overlap(one, from, to))) {
        problem ??= no("period_changed");
        continue;
      }
      // Only this period and its neighbours, so that there are never many.
      if (!overlap(period, time - LONGEST, time + LONGEST + 1)) continue;
      const spent = { price: { api: 0, reader: 0 }, other: { api: 0, reader: 0 } };
      known = { from, to, spent, revision: -1, meteredAt: -1 };
    }
    const approval = { limits: RESOURCES, price: Object.keys(SIZES), rates: Object.keys(RATES) };
    const refused = update(known, period, "revision", approval);
    const unmetered = update(known, period, "meteredAt", { used: RESOURCES, others: RESOURCES }, time);
    problem ??= refused ?? unmetered;
    // Dates that came with nothing valid are not remembered, or they could keep out the right ones.
    if (!book.periods.includes(known) && !(refused && unmetered)) book.periods.push(known);
  }
  if (periods.length > 2 || (periods.length === 2 && periods[0]?.to !== periods[1]?.from)) {
    problem ??= no("bad_approval", "periods");
  }
  return problem;
}

// Takes over one version of these parts. It only ever goes forward.
function update(known, period, version, parts, latest = Infinity) {
  if (!isCount(period[version]) || period[version] > latest) return no("bad_approval", version);
  const news = { [version]: period[version] };
  for (const [part, names] of Object.entries(parts)) {
    if (!hasAll(period[part], names)) return no("bad_approval", part);
    news[part] = Object.fromEntries(names.map((name) => [name, period[part][name]]));
  }
  if (news[version] < known[version]) return no(version === "revision" ? "stale_approval" : "stale_metering");
  const isOther = (part) => JSON.stringify(news[part]) !== JSON.stringify(known[part]);
  if (news[version] === known[version] && Object.keys(parts).some(isOther)) {
    return no("approval_conflict", version);
  }
  Object.assign(known, news);
  return undefined;
}

// How much of the time between these two moments falls in this period.
const overlap = (period, from, to) => Math.max(0, Math.min(to, period.to) - Math.max(from, period.from));

// The periods that this time falls in. Nothing if a part of it falls in none.
function covering(periods, from, to) {
  const found = periods.filter((period) => overlap(period, from, to));
  const sum = found.reduce((all, period) => all + overlap(period, from, to), 0);
  return sum === to - from ? found : undefined;
}

// Adds the time to each period it falls in.
function charge(book, name, use, from, to) {
  for (const period of book.periods) period.spent[use][name] += overlap(period, from, to);
}

// Time that ran over and began in a period that is over, whose figures are old and which the approvals
// no longer name. No newer figures come for it, so it is settled here, once and for good: where it belongs if the limit of each
// period still holds it, and if not, all of it in the period that it is now. It stays counted also when
// the call is refused, so even a debt that is too large closes only this period, and not the next.
function settleOld(book, approvals, time) {
  const current = book.periods.find((one) => one.from <= time && time < one.to);
  for (const [name, { paid, stoppedAt }] of Object.entries(book.leases)) {
    if (!stoppedAt || !current || paid >= current.from) continue;
    const old = book.periods.find((one) => one.from <= paid && paid < one.to);
    if (!old || time - old.meteredAt <= METERING_LASTS) continue;
    if (approvals.some(({ from }) => from === old.from)) continue;
    const periods = structuredClone(book.periods);
    const owing = covering(periods, paid, stoppedAt);
    if (!owing) continue;
    charge({ periods }, name, "other", paid, stoppedAt);
    const fits = !unfunded(owing, time, "other", true);
    if (fits) charge(book, name, "other", paid, stoppedAt);
    else current.spent.other[name] += stoppedAt - paid;
    delete book.leases[name].stoppedAt;
  }
}

// Why this lease may not be used now, if so. Nothing is granted that this would refuse at once.
function barred(book, time, lease) {
  const needed = covering(book.periods, time, lease.until);
  return exposed(book, time) ?? (needed ? unfunded(needed, time, lease.use) : no("no_approval"));
}

// While one may still run after its time, or did and that is not paid, neither of them may work.
function exposed(book, time) {
  for (const [name, lease] of Object.entries(book.leases)) {
    if (lease.open && time >= lease.until) return no("not_stopped", name);
    if (lease.stoppedAt) return no("not_paid", name);
  }
  return undefined;
}

// Is what is spent in these periods still allowed, by numbers that are fresh?
// All sums are whole numbers, far below what a number can hold exactly. Compared so that anything
// that is not a number is refused too.
// `isSettling` is for what ran over in periods that are over, see `settleOld`.
function unfunded(periods, time, use, isSettling = false) {
  for (const { to, spent, rates, limits, used, others, price, meteredAt } of periods) {
    const isOver = isSettling && to <= time; // no newer figures come, and the daily job can use no more
    if (Object.keys(RATES).some((name) => rates?.[name] !== RATES[name])) return no("bad_approval", "rates");
    if (!isOver && !(time - meteredAt <= METERING_LASTS)) return no("stale_metering");
    if (use === "price") {
      for (const name of Object.keys(SIZES)) {
        if (!(spent.price[name] <= price[name] * MINUTE)) return no("price_limit", name);
      }
    }
    for (const resource of RESOURCES) {
      let sum = 0;
      for (const [name, size] of Object.entries(SIZES)) {
        // Other work must leave alone what the daily job may still need.
        const kept = use === "price" || isOver ? 0 : Math.max(0, price[name] * MINUTE - spent.price[name]);
        sum += (spent.price[name] + spent.other[name] + kept) * size[resource];
      }
      const room = Math.min(MOST[resource], limits[resource] - others[resource]) - used[resource];
      if (!(sum <= room * MINUTE)) return no("over_limit", resource);
    }
  }
  return undefined;
}

async function hash(...parts) {
  const bytes = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(JSON.stringify(parts)));
  return Array.from(new Uint8Array(bytes), (byte) => byte.toString(16).padStart(2, "0")).join("");
}
