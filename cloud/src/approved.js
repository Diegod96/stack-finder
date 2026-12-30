// The container time that was approved, as capacity.js wants it: at most $3 in a billing period.
//
// ponytail: this counts what we reserve ourselves, in the book of capacity.js, which is never less
// than what runs. It does not read Cloudflare's bill. Compare the two by hand now and then.

const DAY = 24 * 60 * 60_000;
const LIMITS = { gib: 3600, vcpu: 1800, gb: 12_000, cost: 30_000_000 }; // as MOST there
const PRICE = { api: 31 * 16, reader: 31 * 15 }; // the daily job on each day, as FOR_PRICES in worker.js
const RATES = { gib: 1500, vcpu: 12_000, gb: 42 };
const NONE = { gib: 0, vcpu: 0, gb: 0, cost: 0 };

// Both come from Cloudflare's own page. Without them nothing can start. The book keeps what it was told:
// a correction of `BEFORE` counts from the next UTC day, and all is refused until then.
const STARTS_ON = 24; // the day of the month on which Cloudflare's billing period begins, 1 to 28
// What the version before this one used in the period in which this one opens. `from` is its first
// moment. In minutes, and `cost` in units of 0.0000001 dollars. Read on 2026-12-30: 369, 21 and 1325
// minutes. A fifth is added for what the page did not show yet, and 30 minutes of both containers for
// the trial of that day, which was the most it could use.
const BEFORE = { from: Date.UTC(2026, 11, 24), used: { gib: 570, vcpu: 90, gb: 1960, cost: 2_017_320 } };

/** This billing period and the next one. */
export function approved(now = Date.now(), startsOn = STARTS_ON, before = BEFORE) {
  if (!(Number.isInteger(startsOn) && startsOn >= 1 && startsOn <= 28) || !before) return [];
  const date = new Date(now);
  const month = date.getUTCMonth() - (date.getUTCDate() < startsOn ? 1 : 0);
  const [from, to, end] = [0, 1, 2].map((more) => Date.UTC(date.getUTCFullYear(), month + more, startsOn));
  const first = new Date(before.from); // a wrong day here would quietly count as nothing used
  if (first.getUTCDate() !== startsOn || before.from % DAY || from < before.from) return [];
  const meteredAt = now - (now % DAY); // new each day, because the book itself is always up to date
  const rest = { revision: 1, limits: LIMITS, price: PRICE, rates: RATES, meteredAt, others: NONE };
  return [
    { from, to, ...rest, used: from === before.from ? before.used : NONE },
    { from: to, to: end, ...rest, used: NONE },
  ];
}
