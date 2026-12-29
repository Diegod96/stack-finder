import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import type { Hints, Report } from "./api";
import { askWhatIf, holds, sameAmounts, stepIn } from "./what-if.ts";

const report: Report = JSON.parse(
  readFileSync(new URL("../../api/src/stack_finder/sample/report.json", import.meta.url), "utf8"),
);
const { inputs } = report.decision;
const start = inputs.size;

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

test("hints from every page end up beside their slider, question and size", async () => {
  const flip = report.decision.flip!;
  const say = (summary: string) => ({ ...report.decision, summary });
  const pages: Hints[] = [
    {
      hints: [
        { kind: "below", about: "transfer_gb", flip: { ...flip, to_value: 3 }, decision: null },
        { kind: "above", about: "transfer_gb", flip: null, decision: null },
        { kind: "yes", about: "backups", flip: null, decision: say("yes") },
      ],
      next_page: 1,
    },
    {
      hints: [
        { kind: "no", about: "backups", flip: null, decision: say("no") },
        { kind: "size", about: "launch", flip: null, decision: say("launch") },
        { kind: "no_budget", about: "", flip: null, decision: say("no budget") },
      ],
      next_page: null,
    },
  ];
  const edited = structuredClone(report.decision);
  edited.inputs.size.usage.transfer_gb = { value: 40, low: 40, high: 40 };
  const asked: number[] = [];
  const found = await askWhatIf(edited, report.sizes, async (page) => (asked.push(page), pages[page]));
  assert.deepEqual(asked, [0, 1]);
  // The range is the starting one, made wider for the person's own number.
  assert.deepEqual(found.zones.transfer_gb, { low: 2, high: 40, below: { ...flip, to_value: 3 }, above: null });
  assert.deepEqual(Object.keys(found.zones), ["memory_gb", "storage_gb", "transfer_gb"]);
  assert.deepEqual([found.questions.backups.yes.summary, found.questions.backups.no.summary], ["yes", "no"]);
  assert.deepEqual([found.sizes.launch?.summary, found.noBudget?.summary], ["launch", "no budget"]);
  // Half of them would look like an answer, so then there are none.
  await assert.rejects(askWhatIf(edited, report.sizes, async (page) => pages[page === 1 ? 2 : 0]));
});

test("a plan has no step in an answer that leaves it out", () => {
  const { decision } = report;
  const [row, ...rest] = decision.results;
  const [step] = row.growth;
  assert.equal(stepIn(decision, row.plan_id, step.size), step);
  assert.equal(stepIn({ ...decision, results: rest }, row.plan_id, step.size), undefined);
  assert.equal(stepIn(undefined, row.plan_id, step.size), undefined);
});
