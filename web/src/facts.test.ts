import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import type { Price, Report } from "./api";
import { amountCell, changeFeedback, findPlan, planName, priceAge, shownQuote } from "./facts.ts";

const sample = (name: string): Report => JSON.parse(
  readFileSync(new URL(`../../api/src/stack_finder/sample/${name}.json`, import.meta.url), "utf8"),
);
const report = sample("report");

test("free bands must cover every amount from zero without gaps, in either order", () => {
  const { plan } = findPlan(report.products, "harbor-postgres/1gb");
  const storage = plan.prices.find((p) => p.metric === "storage_gb")!;
  const at = (value: number) => ({ status: "verified" as const, value, evidence: storage.price!.evidence });
  const free: Price = { ...storage, price: { ...storage.price!, value: { amount: 0, currency: "USD", usd: 0 } } };
  const cell = (...prices: Price[]) => amountCell({ ...plan, limits: [], prices }, "storage_gb");
  const first = { ...free, up_to: at(500) };
  const next = { ...free, above: at(500) };
  assert.equal(cell(free).text, "No limit");
  assert.equal(cell(next, first).text, "No limit");
  // Nothing covers 550.
  assert.equal(cell(first, { ...next, above: at(600) }).status, "unknown");
  assert.notEqual(cell(next).text, "No limit");
  assert.notEqual(cell(first, { ...next, above: { status: "unknown", evidence: [] } }).text, "No limit");
});

test("price warnings use elapsed time, including fractional days", () => {
  const checked = "2026-01-01T12:00:00Z";
  const age = (days: number) => priceAge(checked, Date.parse(checked) + days * 86_400_000);
  assert.deepEqual([7, 8, 30, 30.01, 31].map(age), ["fresh", "warning", "warning", "expired", "expired"]);
  assert.equal(priceAge(null, 0), "unknown");
});

test("change feedback distinguishes sub-cent bills, ties and blockers", () => {
  const before = structuredClone(report.decision);
  const pick = before.results.find((r) => r.plan_id === before.pick)!;
  pick.bill.usd = 1.001;
  const after = structuredClone(before);
  after.results.find((r) => r.plan_id === before.pick)!.bill.usd = 1.004;
  assert.match(changeFeedback(before, after, report.products), /less than a cent/);
  assert.match(changeFeedback(before, before, report.products), /Same pick, same bill/);
  const ids = before.results.slice(0, 3).map((r) => r.plan_id);
  const tie = { ...before, outcome: "tie" as const, pick: null, tied: ids.slice(0, 2) };
  const changed = { ...tie, tied: ids.slice(1) };
  assert.ok(changeFeedback(tie, changed, report.products).includes(planName(report.products, ids[2])));
  const none = { ...before, outcome: "no_verified_fit" as const, pick: null, summary: "Over budget" };
  assert.equal(changeFeedback(none, none, report.products), "Still nothing fits.");
  assert.match(changeFeedback(before, none, report.products), /^Was .*\. Now nothing fits\.$/);
});

test("a quote is shown without the page's own code, and one without any stays as it is", () => {
  assert.equal(shownQuote("### Developer $5/month"), "Developer $5/month");
  assert.equal(shownQuote("| Developer | 15 |"), "Developer, 15");
  assert.equal(shownQuote("| 0.1 CPU | 256 MB | `0.1c-256mb` |"), "0.1 CPU, 256 MB, 0.1c-256mb");
  assert.equal(shownQuote("`max_connections` limit set to `20`"), "max_connections limit set to 20");
  for (const plain of ["5 * 3", "#1 for Postgres", "a|b", "x || y", "Plans start at $5 a month.", "**Free**: 2 CU"]) {
    assert.equal(shownQuote(plain), plain);
  }
  for (const { quote } of quotesIn(report)) assert.doesNotMatch(shownQuote(quote), /`|^#{1,6} |(^| )\|( |$)/);
});

function quotesIn(found: unknown): { quote: string }[] {
  if (!found || typeof found !== "object") return [];
  const own = "quote" in found ? [found as { quote: string }] : [];
  return [...own, ...Object.values(found).flatMap(quotesIn)];
}
