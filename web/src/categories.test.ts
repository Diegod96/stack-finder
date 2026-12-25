import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import type { Category, Report } from "./api";
import { ABOUT } from "./categories/index.ts";
import { METRICS, tableMetrics } from "./facts.ts";
import { decisionMarkdown } from "./markdown.ts";

const report: Report = JSON.parse(
  readFileSync(new URL("../../api/src/stack_finder/sample/report.json", import.meta.url), "utf8"),
);

test("every kind of tool only shows amounts it has", () => {
  for (const [category, about] of Object.entries(ABOUT)) {
    for (const m of [...about.sliders, ...about.columns]) assert.ok(about.amounts.includes(m), `${category} ${m}`);
    assert.equal(about.amounts.length > about.sliders.length, !!about.more, category);
    assert.ok(about.chart.length, category);
  }
});

test("a report about each new kind of tool can be shown", () => {
  for (const category of ["logins", "payments", "email", "ai_models"] as Category[]) {
    const { amounts, columns, article, noun } = ABOUT[category];
    const copy = structuredClone(report);
    copy.products.forEach((p) => p.plans.forEach((plan) => Object.assign(plan, { limits: [], prices: [] })));
    const usage = Object.fromEntries(amounts.map((m) => [m, { low: 1, value: 1, high: 1 }]));
    Object.assign(copy.decision.inputs, { category, needs: [], size: { ...copy.decision.inputs.size, usage } });
    const file = decisionMarkdown(copy, copy.decision);
    assert.ok(file.startsWith(`# Choosing ${article} ${noun} for`));
    for (const m of amounts) assert.ok(file.includes(`| ${METRICS[m].name} |`));
    assert.deepEqual(tableMetrics(copy.products, category), columns);
  }
});
