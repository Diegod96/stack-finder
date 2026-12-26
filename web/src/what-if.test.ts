import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import type { Decision, DecisionInputs, Report } from "./api";
import { askWhatIf, holds, oneSide, sameAmounts, stepIn } from "./what-if.ts";

const report: Report = JSON.parse(
  readFileSync(new URL("../../api/src/stack_finder/sample/report.json", import.meta.url), "utf8"),
);
const { inputs } = report.decision;
const start = inputs.size;

test("only one amount is unsure, and only on one side", () => {
  const asked = oneSide(inputs, start, "transfer_gb", "above")!;
  assert.deepEqual(asked.size.usage.transfer_gb, { value: 8, low: 8, high: 30 });
  for (const m of ["memory_gb", "storage_gb", "vcpu", "active_hours"] as const) {
    const { value, low, high } = asked.size.usage[m];
    assert.ok(low === value && high === value);
  }
  // Memory already sits at its lowest, so there is nothing to ask below it.
  assert.equal(oneSide(inputs, start, "memory_gb", "below"), null);
});

test("an exact number is still tested over the starting range, or wider", () => {
  const exact = structuredClone(inputs);
  exact.size.usage.transfer_gb = { value: 40, low: 40, high: 40 };
  assert.deepEqual(oneSide(exact, start, "transfer_gb", "below")!.size.usage.transfer_gb, {
    value: 40,
    low: 2,
    high: 40,
  });
  assert.equal(oneSide(exact, start, "transfer_gb", "above"), null);
});

test("the blue stretch ends at the API's own number", () => {
  const flip = report.decision.flip!;
  const { left, width } = holds({ low: 2, high: 30, below: null, above: flip });
  assert.equal(left, 0);
  assert.ok(Math.abs(width - ((26.6 - 2) / 28) * 100) < 1e-9);
  assert.deepEqual(holds({ low: 2, high: 30, below: null, above: null }), { left: 0, width: 100 });
  // The slider can be wider than what was asked. The rest is left unmarked.
  assert.deepEqual(holds({ low: 0, high: 30, below: null, above: null }, { low: 0, high: 60 }), { left: 0, width: 50 });
});

test("the same amounts in another order are not an edit", () => {
  const usage = Object.fromEntries(
    Object.entries(start.usage).reverse().map(([m, { value, low, high }]) => [m, { high, low, value }]),
  ) as typeof start.usage;
  assert.ok(sameAmounts(start, { ...start, usage }));
  assert.ok(!sameAmounts(start, { ...start, usage: { ...usage, vcpu: { ...usage.vcpu, low: 0.01 } } }));
});

test("questions, other sizes and the budget are all answered by the API", async () => {
  const asked: DecisionInputs[] = [];
  const nothing: Decision = { ...report.decision, outcome: "no_verified_fit", pick: null, flip: null };
  nothing.inputs = structuredClone(inputs);
  nothing.inputs.needs.find((n) => n.id === "budget")!.level = "must";
  const edited = structuredClone(report.sizes);
  edited.find((s) => s.name === "launch")!.usage.memory_gb = { value: 5, low: 5, high: 5 };
  const below = { ...report.decision.flip!, to_value: 3 };
  const yes = { ...report.decision, summary: "Backups required" };
  const no = { ...report.decision, summary: "Backups optional" };
  const found = await askWhatIf(nothing, report.sizes, edited, async (i) => {
    asked.push(i);
    const backups = i.needs.find((n) => n.id === "backups")!;
    if (backups.level === "must") return yes;
    if (backups.level === "not_needed") return no;
    const transfer = i.size.usage.transfer_gb;
    if (transfer.low < transfer.value && transfer.high === transfer.value) return { ...report.decision, flip: below };
    return report.decision;
  });
  assert.equal(found.noBudget, report.decision);
  assert.ok(asked.some((i) => i.needs.find((n) => n.id === "budget")!.level === "not_needed"));
  assert.equal(asked.find((i) => i.size.name === "launch")!.size.usage.memory_gb.value, 5);
  assert.deepEqual(Object.keys(found.sizes).sort(), ["demo", "launch"]);
  assert.deepEqual(Object.keys(found.questions), ["backups"]);
  assert.equal(found.questions.backups.yes, yes);
  assert.equal(found.questions.backups.no, no);
  assert.equal(found.zones.transfer_gb?.below, below);
  assert.equal(found.zones.transfer_gb?.above, report.decision.flip);
});

test("a plan has no step in an answer that leaves it out", () => {
  const { decision } = report;
  const [row, ...rest] = decision.results;
  const [step] = row.growth;
  assert.equal(stepIn(decision, row.plan_id, step.size), step);
  assert.equal(stepIn({ ...decision, results: rest }, row.plan_id, step.size), undefined);
  assert.equal(stepIn(undefined, row.plan_id, step.size), undefined);
});
