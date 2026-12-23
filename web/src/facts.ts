// Turns the API's facts into words. Nothing here ranks or prices a plan.
import type {
  CellStatus,
  Decision,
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

export const METRICS: Record<Metric, { name: string; unit: string }> = {
  memory_gb: { name: "Memory", unit: "GB" },
  storage_gb: { name: "Storage", unit: "GB" },
  transfer_gb: { name: "Data transfer", unit: "GB a month" },
  active_hours: { name: "Busy hours", unit: "hours a month" },
  vcpu: { name: "Processors", unit: "in use on average" },
};
export const METRIC_NAMES = Object.keys(METRICS) as Metric[];

export const CATEGORIES = { database: "database", app_hosting: "app host", server: "server" };
export const CATEGORY_TITLES = { database: "Database", app_hosting: "App hosting", server: "Server" };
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

export function amount(metric: Metric, value: number): string {
  if (metric === "vcpu") return `${number(value)} ${value === 1 ? "processor" : "processors"}`;
  return `${number(value)} ${metric === "active_hours" ? "hours" : "GB"}`;
}

export function day(iso: string): string {
  return new Intl.DateTimeFormat("en-GB", { dateStyle: "medium", timeZone: "UTC" }).format(
    new Date(iso),
  );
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
  const { usd } = result(decision, decision.pick).bill;
  return planName(products, decision.pick) + (usd === null ? "" : `, ${money(usd)}`);
}

export function result(decision: Decision, planId: string): PlanResult {
  const found = decision.results.find((r) => r.plan_id === planId);
  if (!found) throw new Error(`The answer has no result for ${planId}`);
  return found;
}

/** The AI wrote its words for the first answer only. Don't show them for a different one. */
export function explanationFor(report: Report, decision: Decision) {
  const explanation = report.explanation;
  if (!explanation || !decision.pick || decision.pick !== report.decision.pick) return null;
  const same = JSON.stringify(decision.inputs) === JSON.stringify(report.decision.inputs);
  return { ...explanation, why: same ? explanation.why : null };
}

// --- Table cells -------------------------------------------------------------

export type Quote = { about: string; evidence: Evidence; price?: string };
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

const PER = {
  memory_gb: "GB of memory",
  storage_gb: "GB",
  transfer_gb: "GB",
  active_hours: "busy hour",
  vcpu: "processor",
};

const PERIOD = { hour: "an hour", month: "a month", year: "a year" };

/** What the price is for: "per GB a month", "a month, for each process". */
function perWords(price: Price): string {
  // Transfer and busy hours are monthly totals already, so `per` means nothing for them.
  const total = price.metric === "transfer_gb" || price.metric === "active_hours";
  const words = [price.metric ? `per ${PER[price.metric]}` : "", total ? "" : PERIOD[price.per]];
  return (
    words.filter(Boolean).join(" ") +
    (price.units === 1 ? "" : `, times ${number(price.units, 20)} vendor units`) +
    (price.per_process ? ", for each process" : "")
  );
}

/** "€6.00 a month, about $7.02 at ...", or nothing when the price is not verified. */
export function priceWords(price: Price): string | undefined {
  return price.price.value ? vendorPrice(price.price.value, perWords(price)) : undefined;
}

function priceQuotes(price: Price): Quote[] {
  const words = priceWords(price);
  return price.price.evidence.map((evidence) => ({ about: price.label, evidence, price: words }));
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
  pay_as_you_go: ", then you pay",
  unknown: ", then unknown",
};

export function amountCell(plan: Plan, metric: Metric): Cell {
  const name = METRICS[metric].name;
  const limits = plan.limits.filter((l) => l.metric === metric);
  const prices = plan.prices.filter((p) => p.metric === metric);
  const facts: AnyFact[] = [
    ...limits.flatMap((l) => (l.past_limit ? [l.value, l.past_limit] : [l.value])),
    ...prices.map((p) => p.price),
  ];
  if (!facts.length) {
    return { status: "unknown", text: "Unknown", quotes: [], notes: [`${name} is not listed.`] };
  }
  const status = worst(facts.map((f) => f.status));
  const known = limits.filter((l) => l.value.status === "verified" && l.value.value != null);
  const usage = prices.flatMap((p) => (p.price.value ? [{ price: p, value: p.price.value }] : []));
  let text = STATUSES[status];
  if (known.length) {
    text = known
      .map((l) => {
        const past = l.past_limit && PAST[l.past_limit.value ?? "unknown"];
        return amount(metric, l.value.value!) + (past ?? "");
      })
      .join("; ");
  } else if (!limits.length && usage.length) {
    text = usage
      .map(({ price, value }) => `${money(value.amount, value.currency, 20)} ${perWords(price)}`)
      .join(" + ");
  }
  const quotes = [
    ...limits.flatMap((l) => [
      ...l.value.evidence.map((evidence) => ({ about: `${name} limit`, evidence })),
      ...(l.past_limit?.evidence ?? []).map((evidence) => ({ about: "Past the limit", evidence })),
    ]),
    ...prices.flatMap(priceQuotes),
  ];
  const missing = facts.some((f) => f.status === "unknown") ? [`${name}: not fully stated.`] : [];
  return {
    status,
    text,
    quotes: uniqueQuotes(quotes),
    notes: unique([...facts.flatMap(notes), ...missing]),
  };
}

export function costCell(row: PlanResult, plan: Plan): Cell {
  const prices = plan.prices.map((p) => p.price);
  const broken = worst(prices.map((p) => p.status));
  const known = row.bill.usd !== null;
  return {
    status: known ? "verified" : broken === "verified" ? "unknown" : broken,
    text: row.bill.usd === null ? "Unknown" : money(row.bill.usd),
    quotes: uniqueQuotes(plan.prices.flatMap(priceQuotes)),
    notes: unique([...row.bill.missing, ...prices.flatMap(notes)]),
  };
}

function uniqueQuotes(quotes: Quote[]): Quote[] {
  const seen = new Set<string>();
  return quotes.filter(({ evidence, price }) => {
    const key = JSON.stringify([evidence.quote, evidence.url, price]);
    return !seen.has(key) && seen.add(key);
  });
}

/** The amounts worth a column: the main three, and any other that a plan limits or charges for. */
export function tableMetrics(products: Product[]): Metric[] {
  const plans = products.flatMap((p) => p.plans);
  return METRIC_NAMES.filter(
    (m) =>
      m.endsWith("_gb") ||
      plans.some((p) => p.limits.some((l) => l.metric === m) || p.prices.some((x) => x.metric === m)),
  );
}

export function oldPrice(row: PlanResult): string | null {
  if (!row.price_warning) return null;
  return row.price_age_days === null
    ? "Prices were never checked"
    : `Prices are ${row.price_age_days} days old`;
}

export function vendorCurrencies(plan: Plan): string[] {
  const all = plan.prices.flatMap((p) => p.price.value?.currency ?? []);
  return unique(all).filter((c) => c !== "USD");
}

/** A number as people type it: 5, 1,200 or $7.50. Null for anything else, so junk never becomes 0. */
export function parseNumber(text: string): number | null {
  const found = /^\$?\s*((?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d*)?|\.\d+)$/.exec(text.trim());
  const value = found ? Number(found[1].replaceAll(",", "")) : NaN;
  return Number.isFinite(value) ? value : null;
}
