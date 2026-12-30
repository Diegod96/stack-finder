import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import type { Decision, Price, Report } from "./api";
import {
  parseNumber,
  amount,
  amountCell,
  costCell,
  explanationFor,
  findPlan,
  needCell,
  noTeams,
  planName,
  priceWords,
  result,
  vendorPrice,
  webLink,
} from "./facts.ts";
import { decisionMarkdown, plain } from "./markdown.ts";

const sample = (file: string) =>
  JSON.parse(
    readFileSync(new URL(`../../api/src/stack_finder/sample/${file}.json`, import.meta.url), "utf8"),
  );
const report: Report = sample("report");
const launch: Decision = sample("decisions").launch;

test("exports the same evidence warning for an old saved recommendation", () => {
  const saved = structuredClone(report);
  saved.recorded = false;
  const { plan } = findPlan(saved.products, saved.decision.pick!);
  plan.prices_checked_at = "2001-01-01T00:00:00Z";
  assert.match(decisionMarkdown(saved, saved.decision), /Price evidence is over 30 days old/);
  plan.prices_checked_at = null;
  assert.match(decisionMarkdown(saved, saved.decision), /A price check date is missing/);
  assert.doesNotMatch(decisionMarkdown(report, report.decision), /of a real project/);
});

test("the file holds the inputs, pick, reasons, table and dated quotes", () => {
  const file = decisionMarkdown(report, report.decision);
  assert.match(file, /From a recorded run, \d+ Dec 2026/);
  assert.match(file, /\*\*Harbor 1 GB\*\*, \$20\.35 a month/);
  assert.match(file, /Runner-up: Juniper Postgres Pro 1 GB, \$25\.00 a month/);
  assert.match(file, /At 26\.6 GB of data transfer/);
  assert.match(file, /If you need “Automatic backups”, the pick becomes Juniper Postgres Pro 1 GB at \$25\.00/);
  assert.match(file, /\| Data transfer \| 8 GB \| 2 to 30 \|/);
  assert.match(file, /\[src\/worker\.ts:9\]\(https:\/\/github\.com\//);
  assert.match(file, /Quarry DB Starter: “Locks held for a whole session” is not offered\./);
  assert.match(file, /"\$19 \/ month" \(\$19\.00 a month\) from \[https:\S+\), checked 22 Dec 2026/);
  assert.match(file, /€6\.00 a month, about \$7\.02 at 1\.17 on 22 Dec 2026/);
  assert.match(file, /Prices are 41 days old/);
  for (const row of report.decision.results) {
    assert.ok(file.includes(`### ${plain(findPlan(report.products, row.plan_id).product.vendor)}`));
  }
});

test("the file speaks of a likely range only when an amount has one", () => {
  const decision = { ...structuredClone(report.decision), flip: null };
  assert.match(decisionMarkdown(report, decision), /no number in its likely range does/);
  for (const amount of Object.values(decision.inputs.size.usage)) amount.low = amount.high = amount.value;
  assert.doesNotMatch(decisionMarkdown(report, decision), /likely range/);
});

test("every table row has the same number of cells", () => {
  const rows = decisionMarkdown(report, launch).split("\n\n").filter((b) => b.startsWith("|"));
  assert.equal(rows.length, 3);
  for (const block of rows) {
    const widths = block.split("\n").map((r) => r.split(/(?<!\\)\|/).length);
    assert.equal(new Set(widths).size, 1);
  }
});

test("text from outside cannot become Markdown, HTML or an unsafe link", () => {
  const copy = structuredClone(report);
  const evidence = copy.decision.results[0].checks[0].evidence[0];
  evidence.quote = "a | b\n# <img src=x> [x](y)";
  evidence.url = "javascript:alert(1)";
  const file = decisionMarkdown(copy, copy.decision);
  assert.ok(file.includes("a \\| b \\# \\<img src=x\\> \\[x\\](y)"));
  assert.ok(!file.includes("](javascript:"));
  assert.equal(webLink("javascript:alert(1)"), undefined);
});

test("AI words are dropped once they no longer match the answer", () => {
  assert.ok(explanationFor(report, report.decision)?.why);
  assert.equal(explanationFor(report, launch), null);
  const edited = structuredClone(report.decision);
  edited.inputs.size.usage.storage_gb.value = 3;
  assert.equal(explanationFor(report, edited)?.why, null);
  assert.ok(explanationFor(report, edited)?.setup_tip);
});

test("a tie and no fit are said plainly", () => {
  const tied = ["harbor-postgres/1gb", "juniper-postgres/pro-1gb"];
  const base = { ...report.decision, pick: null, runner_up: null, flip: null, decided_by: null };
  assert.match(decisionMarkdown(report, { ...base, outcome: "tie", tied }), /A tie:\*\* Harbor 1 GB, Jun/);
  assert.match(decisionMarkdown(report, { ...base, outcome: "no_verified_fit" }), /No verified fit/);
});

test("cells never turn a missing fact into 0, free or no", () => {
  const cell = (planId: string, needId: string) => {
    const need = report.project.needs.find((n) => n.id === needId)!;
    return needCell(result(report.decision, planId), findPlan(report.products, planId).plan, need);
  };
  const locks = cell("fjord-data/solo", "session-locks");
  assert.deepEqual([locks.status, locks.text], ["failed", "Failed"]);
  assert.ok(locks.notes.includes("The page took too long to load."));
  assert.equal(cell("harbor-postgres/1gb", "backups").text, "Conflict");
  const { plan } = findPlan(report.products, "fjord-data/solo");
  assert.equal(amountCell(plan, "transfer_gb").text, "Unknown");
  assert.equal(amountCell(plan, "storage_gb").text, "10 GB, then it stops");
  const harbor = findPlan(report.products, "harbor-postgres/1gb").plan;
  assert.equal(amountCell(harbor, "storage_gb").text, "$0.30 per GB a month");
  assert.equal(vendorPrice({ amount: 6, currency: "EUR", usd: null }, "a month"), "€6.00 a month, no exchange rate");
});

test("a price keeps its period, its units and its small amounts", () => {
  const { plan } = findPlan(structuredClone(report).products, "harbor-postgres/1gb");
  const storage = plan.prices.find((p) => p.metric === "storage_gb")!;
  storage.per = "hour";
  assert.equal(amountCell(plan, "storage_gb").text, "$0.30 per GB an hour");
  storage.price!.value!.amount = 0.0000001;
  assert.equal(priceWords(storage), "$0.0000001 per GB an hour");
  storage.metric = "active_hours";
  storage.units = 0.25;
  assert.equal(priceWords(storage), "$0.0000001 per busy hour, times 0.25 vendor units");
  storage.units = 0.00001;
  assert.equal(priceWords(storage), "$0.0000001 per busy hour, times 0.00001 vendor units");
});

test("prices are shown in the vendor's own unit and steps", () => {
  const { plan } = findPlan(structuredClone(report).products, "harbor-postgres/1gb");
  const storage = plan.prices.find((p) => p.metric === "storage_gb")!;
  const evidence = [{ ...storage.price!.evidence[0], quote: "in increments of 10 GiB" }];
  const steps = (value: number) => ({ status: "verified" as const, value, evidence });
  const cases: [Partial<Price>, string | RegExp][] = [
    [{ units: 1 }, "$0.30 per GB a month"],
    [{ units: 0.9313225746154785 }, "$0.30 per GiB a month"],
    [{ units: 0.001 }, "$0.30 per TB a month"],
    [{ units: 10, sold_in: steps(10.73741824) }, "$0.30 per GiB a month, sold 10 GiB at a time"],
    [{ units: 5, sold_in: steps(5), smallest_step: 1 }, "$0.30 per GB a month, sold 5 GB at a time, or just 1 GB"],
    [{ metric: "active_hours", units: 10, sold_in: steps(10) }, "$0.30 per busy hour, sold 10 hours at a time"],
    [{ metric: "active_hours", units: 1, sold_in: steps(10) }, "$0.30 per 10 hours, sold 10 hours at a time"],
    [{ units: 1, sold_in: steps(5) }, "$0.30 per 5 GB a month, sold 5 GB at a time"],
    [{ units: 5, sold_in: { status: "unknown", evidence: [] } }, /sold in steps of an unknown size$/],
  ];
  for (const [change, words] of cases) {
    const price = { ...storage, sold_in: null, smallest_step: null, ...change };
    if (typeof words === "string") assert.equal(priceWords(price), words);
    else assert.match(priceWords(price)!, words);
  }
  Object.assign(storage, { units: 10, sold_in: steps(10.73741824) });
  assert.ok(amountCell(plan, "storage_gb").quotes.some((q) => q.evidence.quote === "in increments of 10 GiB"));
  storage.sold_in = { status: "unknown", evidence: [] };
  assert.equal(amountCell(plan, "storage_gb").status, "unknown");
  assert.equal(amount("transfer_gb", 53.6870912), "53.69 GB (50 GiB)");
  assert.equal(amount("transfer_gb", 53.69), "53.69 GB");
});

test("an amount the plan never charges for and never limits says no limit", () => {
  const { plan } = findPlan(structuredClone(report).products, "harbor-postgres/1gb");
  const storage = plan.prices.find((p) => p.metric === "storage_gb")!;
  const at = (value: number) => ({ status: "verified" as const, value, evidence: storage.price!.evidence });
  const free = { ...storage.price!, value: { amount: 0, currency: "USD", usd: 0 } };
  const daily: Price = { ...storage, metric: "emails_per_day", price: free };
  const limit = { metric: "emails_per_day" as const, value: at(100), past_limit: null };
  const cases: [Price[], typeof plan.limits, string][] = [
    [[daily], [], "No limit"],
    [[{ ...daily, up_to: at(500) }, { ...daily, above: at(500) }], [], "No limit"],
    // Nothing says what happens past 500, and here a price or a limit does.
    [[{ ...daily, up_to: at(500) }], [], "$0.00 per email a day a month, up to 500 emails"],
    [[daily, storage].map((p) => ({ ...p, metric: "emails_per_day" })), [], "$0.00 per email a day a month + $0.30 per email a day a month"],
    [[{ ...daily, percent: at(2) }], [], "2% + $0.00 per email a day a month"],
    [[daily], [limit], "100 emails"],
  ];
  for (const [prices, limits, words] of cases) {
    assert.equal(amountCell({ ...plan, prices, limits }, "emails_per_day").text, words);
  }
  assert.equal(amountCell({ ...plan, prices: [daily], limits: [] }, "emails_per_day").quotes[0].price, "No charge");
  assert.equal(priceWords({ ...daily, price: { ...free, status: "unknown", value: null, evidence: [] } }), undefined);
});

test("the note of a price with no value is said once", () => {
  const { plan } = findPlan(structuredClone(report).products, "harbor-postgres/1gb");
  const row = structuredClone(result(report.decision, plan.id));
  const note = "Read out by its sales team only";
  plan.prices[0].price = { status: "unknown", value: null, evidence: [], note };
  const why = `The price of "${plan.prices[0].label}" is not stated. ${note}`;
  Object.assign(row.bill, { usd: null, missing: [why] });
  assert.deepEqual(costCell(row, plan).notes, [why]);
});

test("what is good to know about a plan is in the file with its quote", () => {
  const copy = structuredClone(report);
  const { plan } = findPlan(copy.products, "harbor-postgres/1gb");
  const evidence = [{ ...plan.prices[0].price!.evidence[0], quote: "for testing of ideas" }];
  plan.good_to_know = [{ status: "verified", value: true, evidence, note: "It is meant for testing" }];
  assert.match(decisionMarkdown(copy, copy.decision), /- It is meant for testing: "for testing of ideas" from \[https/);
});

test("a plan that is free up to an amount says so, with its quote", () => {
  const copy = structuredClone(report);
  const { plan } = findPlan(copy.products, "harbor-postgres/1gb");
  const evidence = [{ ...plan.prices[0].price!.evidence[0], quote: "$5 of usage every month" }];
  plan.free_up_to = { status: "verified", value: { amount: 5, currency: "USD", usd: 5 }, evidence };
  const words = "The whole bill is $0 up to $5.00 a month. Past that, all of it is charged.";
  const free = costCell(result(copy.decision, plan.id), plan).quotes[0];
  assert.deepEqual([free.evidence.quote, free.price], ["$5 of usage every month", words]);
  assert.ok(decisionMarkdown(copy, copy.decision).includes(`"$5 of usage every month" (${words})`));
});

test("only the quote that states a price has its amount next to it", () => {
  const { plan } = findPlan(structuredClone(report).products, "harbor-postgres/1gb");
  const price = plan.prices[0].price!;
  const own = price.evidence[0];
  price.evidence = [own, { ...own, quote: "Custom domain | $99/mo" }];
  const quotes = costCell(result(report.decision, plan.id), plan).quotes;
  assert.equal(quotes.find((q) => q.evidence.quote === own.quote)?.price, priceWords(plan.prices[0]));
  assert.equal(quotes.find((q) => q.evidence.quote.startsWith("Custom"))?.price, undefined);

  // An amount of two parts, each with its own quote.
  price.evidence = [own];
  plan.prices[0].percent = { status: "verified", value: 3.49, evidence: [{ ...own, quote: "3.49% of each payment" }] };
  const both = costCell(result(report.decision, plan.id), plan).quotes.filter((q) => q.price?.includes("3.49%"));
  assert.deepEqual(both.map((q) => [q.evidence.quote, q.price]), [[own.quote, priceWords(plan.prices[0])]]);
});

test("a project that must never sleep is shown as busy all month", () => {
  const copy = structuredClone(report.decision);
  const need = copy.inputs.needs[0];
  copy.inputs.needs.push({ ...need, id: "always-on", test: { type: "feature", feature: "always_on" } });
  assert.match(decisionMarkdown(report, copy), /\| Busy hours \| 730 hours \| All month, as it must never sleep \|/);
  copy.inputs.needs.at(-1)!.level = "unknown";
  assert.doesNotMatch(decisionMarkdown(report, copy), /730 hours \|/);
});

test("with no fit, the tip about what blocked it is shown, but only for the same inputs", () => {
  const none = { ...report.decision, outcome: "no_verified_fit" as const, pick: null, runner_up: null };
  const explanation = { why: "", setup_tip: "Check the docs for Docker." };
  const blocked = { ...report, decision: none, explanation };
  assert.match(decisionMarkdown(blocked, none), /Setup tip: Check the docs for Docker\./);
  const edited = structuredClone(none);
  edited.inputs.size.usage.storage_gb.value = 3;
  assert.equal(explanationFor(blocked, edited), null);
  const older = { ...blocked, explanation: { why: "No proof.", setup_tip: "Is it Postgres or MySQL?" } };
  assert.equal(explanationFor(older, none), null);
});

test("a check without its own proof uses the plan's saved fact", () => {
  const copy = structuredClone(report);
  const row = result(copy.decision, "harbor-postgres/1gb");
  row.checks[0].fact_status = null;
  row.checks[0].evidence = [];
  const cell = needCell(row, findPlan(copy.products, row.plan_id).plan, copy.project.needs[0]);
  assert.deepEqual([cell.status, cell.quotes.length], ["verified", 1]);
});

test("stories keep their date, their link and their referral flag", () => {
  const story = {
    product_id: "harbor-postgres",
    source: "hacker_news" as const,
    title: "Moving to [Harbor]",
    url: "https://news.example.com/item?id=1",
    published_at: "2026-11-02T10:00:00Z",
    has_referral: true,
  };
  const file = decisionMarkdown({ ...report, stories: [story, { ...story, title: "Plain", has_referral: false }] }, report.decision);
  assert.match(file, /Harbor Postgres: \[Moving to \\\[Harbor\\\]\]\(https:\/\/news\S+\), Hacker News, 2 Nov 2026\. \*\*Has a referral link\*\*/);
  assert.match(file, /\[Plain\]\(\S+\), Hacker News, 2 Nov 2026\n/);
  assert.ok(!decisionMarkdown({ ...report, stories: [] }, report.decision).includes("What people say"));
});

test("sizes sold under one plan name are told apart", () => {
  const products = structuredClone(report.products);
  const neon = products[0];
  neon.name = neon.vendor = "Neon";
  neon.plans = neon.plans.slice(0, 2).map((p, i) => ({ ...p, name: "Launch", id: `neon/launch-${i}cu` }));
  assert.equal(planName(products, "neon/launch-1cu"), "Neon Launch (1cu)");
  const linode = products[1];
  Object.assign(linode, { name: "Linode", vendor: "Akamai" });
  linode.plans[0].name = "Linode 2GB";
  assert.equal(planName(products, linode.plans[0].id), "Linode 2GB");
  linode.plans[0].name = "Nanode 1GB";
  assert.equal(planName(products, linode.plans[0].id), "Linode Nanode 1GB");
});

test("typed numbers are read, and junk is refused instead of becoming 0", () => {
  for (const [text, value] of [["5", 5], [" $1,200.50 ", 1200.5], [".5", 0.5], ["0", 0]] as const) {
    assert.equal(parseNumber(text), value);
  }
  for (const text of ["", "$", ",", ".", "1,2", "-3", "5 GB", "NaN", "9".repeat(309)]) assert.equal(parseNumber(text), null);
});

test("percentages, bands and prices for many at once read as on the vendor's page", () => {
  const { plan } = findPlan(structuredClone(report).products, "harbor-postgres/1gb");
  const storage = plan.prices.find((p) => p.metric === "storage_gb")!;
  const at = (value: number) => ({ status: "verified" as const, value, evidence: storage.price!.evidence });
  const unknown = { status: "unknown" as const, evidence: [] };
  const cases: [Partial<Price>, string | undefined][] = [
    [{ metric: "payments", percent: at(2.9) }, "2.9% + $0.30 per payment"],
    [{ metric: "payments", percent: at(0.5), price: null }, "0.5% of each payment"],
    [{ metric: "payments", percent: unknown }, undefined],
    [{ metric: "payments", percent: unknown, price: null }, undefined],
    [{ metric: "monthly_users", above: at(50000), up_to: at(100000) }, "$0.30 per user a month, past 50,000 users, up to 100,000 users"],
    [{ metric: "monthly_users", above: unknown }, "$0.30 per user a month, past an unknown amount"],
    [{ metric: "transfer_gb", above: at(10995.11627776) }, "$0.30 per GB, past 10,995.12 GB (10,240 GiB)"],
    [{ metric: "emails", units: 0.001 }, "$0.30 per 1,000 emails"],
    [{ metric: "input_mtok" }, "$0.30 per million input tokens"],
  ];
  for (const [change, words] of cases) {
    const price = { ...storage, ...change };
    assert.equal(priceWords(price), words);
    const cell = amountCell({ ...plan, limits: [], prices: [price] }, price.metric!);
    assert.equal(cell.status, words && !words.includes("unknown") ? "verified" : "unknown");
    if (words) assert.equal(cell.text, words);
  }
  assert.equal(amount("payment_usd", 30), "$30.00");
  assert.equal(amount("sso_connections", 1), "1 company");
  assert.equal(amount("prompt_ktok", 200), "200 thousand tokens");
  assert.equal(amount("prompt_ktok", 1000), "1 million tokens");
});

test("a size's limit says you pay for the next size, and teams count only as a must", () => {
  const { plan } = findPlan(report.products, report.decision.pick!);
  const limit = structuredClone(plan.limits.find((l) => l.past_limit)!);
  limit.metric = "monthly_users";
  limit.value = { ...limit.value, status: "verified", value: 500 };
  limit.past_limit = { ...limit.past_limit!, status: "verified", value: "next_size" };
  const cell = amountCell({ ...plan, limits: [limit], prices: [] }, "monthly_users");
  assert.equal(cell.text, "500 users, then you pay for the next size");

  const { inputs } = structuredClone(report.decision);
  const teams = structuredClone(inputs.needs[0]);
  teams.categories = [inputs.category];
  teams.test = { type: "feature", feature: "organizations" };
  for (const level of ["must", "nice", "unknown", "not_needed"] as const) {
    teams.level = level;
    assert.equal(noTeams({ ...inputs, needs: [teams] }), level !== "must");
  }
});
