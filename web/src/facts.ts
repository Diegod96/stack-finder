// Turns the API's facts into words. Nothing here ranks or prices a plan.
import type {
  Category,
  CellStatus,
  Decision,
  DecisionInputs,
  Evidence,
  FailureReason,
  Metric,
  Money,
  Need,
  Plan,
  PlanResult,
  Price,
  Product,
  Report,
  Story,
} from "./api";
import { ABOUT } from "./categories/index.ts";

/** `many` and `one` follow the number, `box` is beside the box to type in, `per` is in a price. */
export const METRICS: Record<Metric, { name: string; many: string; one?: string; box: string; per: string }> = {
  memory_gb: { name: "Memory", many: "GB", box: "GB", per: "GB of memory" },
  storage_gb: { name: "Storage", many: "GB", box: "GB", per: "GB" },
  transfer_gb: { name: "Data transfer", many: "GB", box: "GB a month", per: "GB" },
  active_hours: { name: "Busy hours", many: "hours", box: "hours a month", per: "busy hour" },
  vcpu: { name: "Processors", many: "processors", one: "processor", box: "", per: "processor" },
  monthly_users: { name: "Monthly users", many: "users", one: "user", box: "users a month", per: "user" },
  teams: { name: "Teams", many: "teams", one: "team", box: "teams", per: "team" },
  sso_connections: { name: "Company sign-in", many: "companies", one: "company", box: "companies", per: "company" },
  sso_users: { name: "People in company sign-in", many: "people", one: "person", box: "people a month", per: "person" },
  payments: { name: "Payments", many: "payments", one: "payment", box: "a month", per: "payment" },
  payment_usd: { name: "Average payment", many: "dollars", box: "", per: "dollar" },
  emails: { name: "Emails", many: "emails", one: "email", box: "a month", per: "email" },
  emails_per_day: { name: "Daily emails", many: "emails", one: "email", box: "a day", per: "email a day" },
  input_mtok: { name: "Input tokens", many: "million input tokens", box: "million a month", per: "million input tokens" },
  output_mtok: { name: "Output tokens", many: "million output tokens", box: "million a month", per: "million output tokens" },
  prompt_ktok: { name: "Longest prompt", many: "thousand tokens", box: "thousand tokens", per: "thousand tokens" },
};
/** How big one thing is. Nothing happens "past" these: a bigger one does not fit. */
export const SIZE_METRICS: Metric[] = ["memory_gb", "vcpu", "prompt_ktok"];
/** Things nobody has half of. */
export const COUNTED: Metric[] = ["monthly_users", "teams", "sso_connections", "sso_users", "payments", "emails", "emails_per_day"];
/** Totals for a month already, so a price's `per` means nothing for them. */
const MONTHLY_TOTALS: Metric[] = ["transfer_gb", "active_hours", "payments", "emails", "input_mtok", "output_mtok"];

export const LEVELS: Record<Need["level"], string> = {
  must: "Must have",
  nice: "Nice to have",
  not_needed: "Not needed",
  unknown: "Not sure",
};
export const STORY_SOURCES: Record<Story["source"], string> = {
  hacker_news: "Hacker News",
  youtube: "YouTube",
  x: "X",
  reddit: "Reddit",
};
export const SOURCES: Record<Need["source"], string> = {
  code: "Found in code",
  site: "Seen on the site",
  guess: "Our guess",
  person: "Set by you",
};
export const RESULTS: Record<PlanResult["status"], string> = {
  fits: "Fits",
  fails: "Does not fit",
  missing_proof: "Missing proof",
  price_too_old: "Price too old",
};
export const STATUSES: Record<CellStatus, string> = {
  verified: "Verified",
  unknown: "Unknown",
  conflict: "Conflict",
  failed: "Failed",
};
const FAILURES: Record<FailureReason, string> = {
  blocked: "The vendor blocked the page.",
  timed_out: "The page took too long to load.",
  empty: "The page was empty.",
  error: "The page had an error.",
};

export function money(amount: number, currency = "USD", maximumFractionDigits = 2): string {
  if (currency === "USD" && maximumFractionDigits === 2 && amount > 0 && amount < 0.005) {
    return "under $0.01";
  }
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency,
    maximumFractionDigits,
  }).format(amount);
}

export function number(value: number, maximumFractionDigits = 4): string {
  return new Intl.NumberFormat("en-US", { maximumFractionDigits }).format(value);
}

const GIB = 1.073741824;
/** Vendor units, by how many of our GB each one holds. */
const UNITS: [number, string][] = [
  [1, "GB"],
  [GIB, "GiB"],
  [1000, "TB"],
  [1024 * GIB, "TiB"],
];
const same = (a: number, b: number) => Math.abs(a - b) < b * 1e-9;

/** 53.6870912 GB is "53.69 GB (50 GiB)", since the vendor wrote 50 GiB. */
export function amount(metric: Metric, value: number): string {
  const gib = Math.round((value / GIB) * 4) / 4;
  if ((metric === "storage_gb" || metric === "transfer_gb") && gib > 0 && same(value / GIB, gib)) {
    return `${number(value, 2)} GB (${number(gib)} GiB)`;
  }
  if (metric === "payment_usd") return money(value);
  if (metric === "prompt_ktok" && value >= 1000) return `${number(value / 1000)} million tokens`;
  const { many, one } = METRICS[metric];
  return `${number(value)} ${value === 1 && one ? one : many}`;
}

/** The busy hours are not used when the project must never sleep: the bill is for all month. */
export const neverSleeps = (inputs: DecisionInputs) => isMust(inputs, "always_on");

/** The number of teams is not used unless the project must have teams. */
export const noTeams = (inputs: DecisionInputs) => !isMust(inputs, "organizations");

function isMust({ needs, category }: DecisionInputs, feature: string): boolean {
  return needs.some(
    (n) =>
      n.level === "must" &&
      n.categories.includes(category) &&
      n.test.type === "feature" &&
      n.test.feature === feature,
  );
}

export function day(iso: string): string {
  return new Intl.DateTimeFormat("en-GB", { dateStyle: "medium", timeZone: "UTC" }).format(
    new Date(iso),
  );
}

/** A vendor's quote as a person reads it, without the page's own code: heading marks, table bars and
 *  backticks. Only for showing. The saved quote, its link and every check use it as it is. */
export function shownQuote(quote: string): string {
  const cells = quote
    .replace(/^[ \t]*#{1,6}[ \t]+/gm, "")
    .replaceAll("`", "")
    .split(/(?:^|\s)\|(?=\s|$)/);
  if (cells.length === 1) return cells[0];
  return cells.map((cell) => cell.trim()).filter((cell) => !/^:?-*:?$/.test(cell)).join(", ");
}

/** Links come from outside, so only web links are ever followed. */
export function webLink(url: string): string | undefined {
  try {
    const link = new URL(url);
    return link.protocol === "https:" || link.protocol === "http:" ? link.href : undefined;
  } catch {
    return undefined;
  }
}

export function findPlan(products: Product[], id: string): { product: Product; plan: Plan } {
  for (const product of products) {
    const plan = product.plans.find((p) => p.id === id);
    if (plan) return { product, plan };
  }
  throw new Error(`The report has no plan called ${id}`);
}

/** The plan's own words, without the tool's name at the front. Sizes sold under one name are told
 *  apart by their id: "Launch (0.25cu)". */
export function planLabel(product: Product, plan: Plan): string {
  const [first, ...rest] = plan.name.split(" ");
  const repeats = first === product.name.split(" ")[0] || first === product.vendor;
  const name = repeats && rest.length ? rest.join(" ") : plan.name;
  if (product.plans.filter((p) => p.name === plan.name).length < 2) return name;
  const id = plan.id.slice(plan.id.indexOf("/") + 1);
  const start = `${plan.name.toLowerCase().replace(/\W+/g, "-")}-`;
  return `${name} (${id.startsWith(start) ? id.slice(start.length) : id})`;
}

export function planName(products: Product[], id: string): string {
  const { product, plan } = findPlan(products, id);
  const label = planLabel(product, plan);
  const repeats = label !== plan.name && !label.startsWith(`${plan.name} (`);
  return `${repeats ? plan.name.split(" ")[0] : product.name} ${label}`;
}

/** What the answer says in a few words, for "before and after" and for each size. */
export function headline(decision: Decision, products: Product[]): string {
  if (decision.outcome === "tie") return "a tie";
  if (!decision.pick) return "no verified fit";
  return headlineForPlan(decision, products, decision.pick);
}

export function changeFeedback(before: Decision, after: Decision, products: Product[]): string {
  if (after.outcome === "tie") {
    return `Tied now: ${after.tied.map((id) => headlineForPlan(after, products, id)).join(" and ")}.`;
  }
  // The answer card says why, so it is not said twice.
  if (!after.pick) {
    const was = before.pick || before.outcome === "tie" ? `Was ${headline(before, products)}. Now` : "Still";
    return `${was} nothing fits.`;
  }
  if (before.pick === after.pick && before.outcome === after.outcome && before.decided_by === after.decided_by) {
    const was = result(before, after.pick).bill.usd;
    const now = result(after, after.pick).bill.usd;
    if (was === null || now === null) return `Now ${headline(after, products)}. Bill unavailable.`;
    if (was === now) return "Same pick, same bill.";
    if (money(was) === money(now)) return "Same pick. The bill changed by less than a cent.";
  }
  return `Was ${headline(before, products)}. Now ${headline(after, products)}.`;
}

function headlineForPlan(decision: Decision, products: Product[], id: string): string {
  const { usd } = result(decision, id).bill;
  return planName(products, id) + (usd === null ? "" : `, ${money(usd)}`);
}

export function result(decision: Decision, planId: string): PlanResult {
  const found = decision.results.find((r) => r.plan_id === planId);
  if (!found) throw new Error(`The answer has no result for ${planId}`);
  return found;
}

/** The AI wrote its words for the first answer only. Don't show them for a different one. With no
 *  pick, the tip is about what blocked the plans, so it goes with the first inputs too. */
export function explanationFor(report: Report, decision: Decision) {
  const explanation = report.explanation;
  if (!explanation || decision.outcome === "tie" || decision.pick !== report.decision.pick) return null;
  const unchanged = JSON.stringify(decision.inputs) === JSON.stringify(report.decision.inputs);
  // Code writes only a tip. Older reports hold an AI's guess at what to do, with a `why`.
  if (!decision.pick && (!unchanged || explanation.why)) return null;
  return { ...explanation, why: unchanged ? explanation.why : null };
}

// --- Table cells -------------------------------------------------------------

type Quote = { about: string; evidence: Evidence; price?: string };
export type Cell = {
  /** null: this is about the project, so no vendor fact is involved. */
  status: CellStatus | null;
  text: string;
  quotes: Quote[];
  /** Plain reasons for anything not verified. */
  notes: string[];
};
type AnyFact = {
  status: CellStatus;
  evidence: Evidence[];
  failure?: FailureReason | null;
  note?: string | null;
};

function notes(fact: AnyFact): string[] {
  return [fact.note, fact.failure && FAILURES[fact.failure]].filter((n) => !!n) as string[];
}

function worst(statuses: CellStatus[]): CellStatus {
  const order: CellStatus[] = ["failed", "conflict", "unknown", "verified"];
  return order.find((s) => statuses.includes(s)) ?? "unknown";
}

function unique(list: string[]): string[] {
  return [...new Set(list)];
}

/** The vendor's own price, with dollars beside it when the currency differs. */
export function vendorPrice(value: Money, per: string): string {
  const own = `${money(value.amount, value.currency, 20)} ${per}`;
  if (value.currency === "USD") return own;
  if (value.usd === null || !value.usd_rate || !value.usd_rate_date) {
    return `${own}, no exchange rate`;
  }
  return `${own}, about ${money(value.usd)} at ${value.usd_rate} on ${day(value.usd_rate_date)}`;
}

/** What the vendor counts in: "GB", "GiB", "TB". Undefined when it is something else. */
function vendorUnit(price: Price): { name: string; holds: number } | undefined {
  if (price.metric !== "storage_gb" && price.metric !== "transfer_gb") return undefined;
  const holds = (price.sold_in?.value ?? 1) / price.units;
  const name = UNITS.find(([size]) => same(holds, size))?.[1];
  return name ? { name, holds } : undefined;
}

/** ", sold 5 GB at a time, or just 1 GB". */
function stepWords(price: Price, unit?: { name: string; holds: number }): string {
  if (!price.sold_in) return "";
  if (price.sold_in.value == null) return ", sold in steps of an unknown size";
  const words = (value: number) =>
    unit ? `${number(value / unit.holds)} ${unit.name}` : amount(price.metric!, value);
  const smallest = price.smallest_step ? `, or just ${words(price.smallest_step)}` : "";
  return `, sold ${words(price.sold_in.value)} at a time${smallest}`;
}

const PERIOD = { hour: "an hour", month: "a month", year: "a year" };

/** ", past 50,000 users", ", up to 50,000 users" or both. */
function bandWords({ metric, above, up_to }: Price): string {
  const end = (fact: Price["above"]) => (fact?.value == null ? "an unknown amount" : amount(metric!, fact.value));
  return (above ? `, past ${end(above)}` : "") + (up_to ? `, up to ${end(up_to)}` : "");
}

/** What the price is for: "per GB a month", "a month, for each process". */
function perWords(price: Price): string {
  const total = !!price.metric && MONTHLY_TOTALS.includes(price.metric);
  const unit = vendorUnit(price);
  // Without a unit we know the name of, say how much one vendor unit buys.
  const many = !!price.metric && COUNTED.includes(price.metric) && price.units < 1;
  const buys = price.sold_in?.value ? price.sold_in.value / price.units : many ? Math.round(1 / price.units) : null;
  const block = !unit && buys && !same(buys, 1) ? amount(price.metric!, buys) : null;
  const per = price.metric ? `per ${unit?.name ?? block ?? METRICS[price.metric].per}` : "";
  return (
    [per, total ? "" : PERIOD[price.per]].filter(Boolean).join(" ") +
    (unit || buys || price.units === 1 ? "" : `, times ${number(price.units, 20)} vendor units`) +
    stepWords(price, unit) +
    bandWords(price) +
    (price.per_process ? ", for each process" : "")
  );
}

/** "2.9% + ", or nothing for a price without a percentage. */
const shareWords = (price: Price) => (price.percent?.value == null ? "" : `${number(price.percent.value)}% + `);
const justShare = (price: Price) =>
  price.percent?.value == null ? undefined : `${number(price.percent.value)}% of each payment${bandWords(price)}`;

/** "$0.00 per email a day": however much is used, this price adds nothing. */
const freeToUse = (price: Price) => !!price.metric && !price.percent && price.price?.value?.amount === 0;

/** "€6.00 a month, about $7.02 at ...", or nothing when the price is not verified. */
export function priceWords(price: Price): string | undefined {
  if (!price.price) return justShare(price);
  if (!price.price.value || (price.percent && price.percent.value == null)) return undefined;
  if (freeToUse(price)) return `No charge${bandWords(price)}`;
  return shareWords(price) + vendorPrice(price.price.value, perWords(price));
}

function priceQuotes(price: Price): Quote[] {
  const words = priceWords(price);
  return [
    // The amount is said once, next to the first quote. The others back a part of it or its note.
    ...[price.price, price.percent]
      .flatMap((fact) => fact?.evidence ?? [])
      .map((evidence, i) =>
        i ? { about: `${price.label}, more from the vendor`, evidence } : { about: price.label, evidence, price: words },
      ),
    ...(price.above?.evidence ?? []).map((evidence) => ({ about: `${price.label}, where it starts`, evidence })),
    ...(price.up_to?.evidence ?? []).map((evidence) => ({ about: `${price.label}, where it ends`, evidence })),
    ...(price.sold_in?.evidence ?? []).map((evidence) => ({ about: `${price.label}, sold in steps`, evidence })),
  ];
}

function priceFacts(price: Price): AnyFact[] {
  return [price.price, price.percent, price.above, price.up_to, price.sold_in].filter((fact) => !!fact);
}

/** "The whole bill is $0 up to $5.00 a month. Past that, all of it is charged." */
function freeWords(plan: Plan): string | undefined {
  const free = plan.free_up_to?.value;
  return free
    ? `The whole bill is $0 up to ${vendorPrice(free, "a month")}. Past that, all of it is charged.`
    : undefined;
}

export function needCell(row: PlanResult, plan: Plan, need: Need): Cell {
  const check = row.checks.find((c) => c.need_id === need.id);
  if (!check) return { status: null, text: "Not checked", quotes: [], notes: [] };
  const fact = need.test.type === "feature" ? plan.features[need.test.feature] : undefined;
  const status = check.fact_status ?? fact?.status ?? null;
  const evidence = check.evidence.length ? check.evidence : (fact?.evidence ?? []);
  const [yes, no] = need.test.type === "budget" ? ["Within budget", "Over budget"] : ["Yes", "No"];
  const noBudget = need.test.type === "budget" && need.level === "unknown";
  const text = noBudget
    ? "Not set"
    : check.status === "pass"
      ? yes
      : check.status === "fail"
        ? no
        : status && status !== "verified"
          ? STATUSES[status]
          : "Unknown";
  return {
    status,
    text,
    quotes: evidence.map((e) => ({ about: need.label, evidence: e })),
    notes: unique([check.reason, ...(fact ? notes(fact) : [])]),
  };
}

const PAST = {
  cutoff: ", then it stops",
  pause: ", then it pauses",
  next_size: ", then you pay for the next size",
  pay_as_you_go: ", then you pay",
  unknown: ", then unknown",
};

function coversAllAmounts(prices: Price[]): boolean {
  let covered = 0;
  for (const p of [...prices].sort((a, b) => (a.above?.value ?? 0) - (b.above?.value ?? 0))) {
    if ((p.above && p.above.value == null) || (p.up_to && p.up_to.value == null)) return false;
    if ((p.above?.value ?? 0) > covered) return false;
    covered = Math.max(covered, p.up_to?.value ?? Infinity);
  }
  return covered === Infinity;
}

export function amountCell(plan: Plan, metric: Metric): Cell {
  const name = METRICS[metric].name;
  const limits = plan.limits.filter((l) => l.metric === metric);
  const prices = plan.prices.filter((p) => p.metric === metric);
  const facts: AnyFact[] = [
    ...limits.flatMap((l) => (l.past_limit ? [l.value, l.past_limit] : [l.value])),
    ...prices.flatMap(priceFacts),
  ];
  if (!facts.length) {
    return { status: "unknown", text: "Unknown", quotes: [], notes: [`${name} is not listed.`] };
  }
  const incomplete = !limits.length && prices.every(freeToUse) && !coversAllAmounts(prices);
  const status = worst([...facts.map((f) => f.status), ...(incomplete ? ["unknown" as const] : [])]);
  const known = limits.filter((l) => l.value.status === "verified" && l.value.value != null);
  const usage = prices.flatMap((p) => {
    if (!p.price) return justShare(p) ?? [];
    const { value } = p.price;
    return value ? `${shareWords(p)}${money(value.amount, value.currency, 20)} ${perWords(p)}` : [];
  });
  let text = STATUSES[status];
  if (known.length) {
    text = known
      .map((l) => {
        const past = l.past_limit && PAST[l.past_limit.value ?? "unknown"];
        return amount(metric, l.value.value!) + (past ?? "");
      })
      .join("; ");
  } else if (!limits.length && status === "verified" && prices.every(freeToUse)) {
    text = "No limit";
  } else if (!limits.length && usage.length && !(incomplete && prices.some((p) => !p.up_to))) {
    text = usage.join(" + ");
  }
  const quotes = [
    ...limits.flatMap((l) => [
      ...l.value.evidence.map((evidence) => ({ about: `${name} limit`, evidence })),
      ...(l.past_limit?.evidence ?? []).map((evidence) => ({ about: "Past the limit", evidence })),
    ]),
    ...prices.flatMap(priceQuotes),
  ];
  const missing = incomplete || facts.some((f) => f.status === "unknown") ? [`${name}: not fully stated.`] : [];
  return {
    status,
    text,
    quotes: uniqueQuotes(quotes),
    notes: unique([...facts.flatMap(notes), ...missing]),
  };
}

export function costCell(row: PlanResult, plan: Plan): Cell {
  const free = plan.free_up_to;
  const facts: AnyFact[] = [...plan.prices.flatMap(priceFacts), ...(free ? [free] : [])];
  const broken = worst(facts.map((f) => f.status));
  const freeQuotes = (free?.evidence ?? []).map((evidence) => ({
    about: "Free up to an amount",
    evidence,
    price: freeWords(plan),
  }));
  const known = row.bill.usd !== null;
  const { missing } = row.bill;
  return {
    status: known ? "verified" : broken === "verified" ? "unknown" : broken,
    text: row.bill.usd === null ? "Unknown" : money(row.bill.usd),
    quotes: uniqueQuotes([...freeQuotes, ...plan.prices.flatMap(priceQuotes)]),
    // The reason a price is missing ends with that price's note.
    notes: unique([...missing, ...facts.flatMap(notes).filter((n) => !missing.some((m) => m.endsWith(n)))]),
  };
}

/** What to read before buying the plan. `about` is what it says, and the summary says it too. */
export function goodToKnow(plan: Plan): Quote[] {
  return (plan.good_to_know ?? []).flatMap((fact) =>
    fact.value ? fact.evidence.map((evidence) => ({ about: fact.note ?? "", evidence })) : [],
  );
}

function uniqueQuotes(quotes: Quote[]): Quote[] {
  const seen = new Set<string>();
  return quotes.filter(({ evidence, price }) => {
    const key = JSON.stringify([evidence.quote, evidence.url, price]);
    return !seen.has(key) && seen.add(key);
  });
}

/** The amounts worth a column: the main ones, and any other that a plan limits or charges for. */
export function tableMetrics(products: Product[], category: Category): Metric[] {
  const plans = products.flatMap((p) => p.plans);
  const { amounts, columns } = ABOUT[category];
  return amounts.filter(
    (m) =>
      columns.includes(m) ||
      plans.some((p) => p.limits.some((l) => l.metric === m) || p.prices.some((x) => x.metric === m)),
  );
}

export function priceAge(checked: string | null | undefined, asOf: number) {
  if (!checked) return "unknown";
  const days = (asOf - Date.parse(checked)) / 86_400_000;
  if (!Number.isFinite(days)) return "unknown";
  return days > 30 ? "expired" : days > 7 ? "warning" : "fresh";
}

export function priceAgeNotice(report: Report, decision: Decision, openedAt: number) {
  const asOf = report.recorded ? Date.parse(report.created_at) : openedAt;
  const selected = decision.pick ? [decision.pick] : decision.tied;
  const ages = selected.map((id) => priceAge(findPlan(report.products, id).plan.prices_checked_at, asOf));
  return ages.includes("expired")
    ? "Price evidence is over 30 days old. Verify prices before relying on this historical result."
    : ages.includes("unknown") ? "A price check date is missing."
    : ages.includes("warning") ? "Price evidence is over 7 days old. Check before buying." : null;
}

export function oldPrice(row: PlanResult): string | null {
  if (!row.price_warning) return null;
  return row.price_age_days === null
    ? "Prices were never checked"
    : `Prices are ${row.price_age_days} days old at evaluation`;
}

export function vendorCurrencies(plan: Plan): string[] {
  const all = plan.prices.flatMap((p) => p.price?.value?.currency ?? []);
  return unique(all).filter((c) => c !== "USD");
}

/** A number as people type it: 5, 1,200 or $7.50. Null for anything else, so junk never becomes 0. */
export function parseNumber(text: string): number | null {
  const found = /^\$?\s*((?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d*)?|\.\d+)$/.exec(text.trim());
  const value = found ? Number(found[1].replaceAll(",", "")) : NaN;
  return Number.isFinite(value) ? value : null;
}
