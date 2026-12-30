// What a reload brings back.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import type { Report } from "./api";
import { keep, keptKey, readKept, type Choices } from "./kept.ts";

const report: Report = JSON.parse(
  readFileSync(new URL("../../api/src/stack_finder/sample/report.json", import.meta.url), "utf8"),
);
const first: Choices = { inputs: report.decision.inputs, sizes: report.sizes };
const changed: Choices = { ...first, inputs: { ...first.inputs, preferred_plan_id: "made-up" } };

/** sessionStorage, as far as it is used. Its methods are not among its keys. */
function store(): Storage {
  return Object.create({
    getItem(this: Record<string, string>, key: string) {
      return this[key] ?? null;
    },
    setItem(this: Record<string, string>, key: string, value: string) {
      this[key] = value;
    },
    removeItem(this: Record<string, string>, key: string) {
      delete this[key];
    },
  });
}

test("a reload brings the changes back, for that very report only", () => {
  const storage = store();
  keep(() => storage, keptKey(report), changed, first);
  assert.deepEqual(readKept(() => storage, keptKey(report), first), changed);
  for (const other of [{ ...report, id: "another" }, { ...report, created_at: "2026-01-01T00:00:00Z" }])
    assert.equal(readKept(() => storage, keptKey(other), first), null);
});

test("the first choices are not kept, and what does not fit is ignored", () => {
  const storage = store();
  const key = keptKey(report);
  keep(() => storage, key, changed, first);
  keep(() => storage, key, structuredClone(first), first);
  assert.deepEqual(Object.keys(storage), []);
  for (const junk of ["", "{", "null", "{}", JSON.stringify({ ...first, sizes: [] })]) {
    storage.setItem(key, junk);
    assert.equal(readKept(() => storage, key, first), null, junk);
  }
  const broken = () => {
    throw new Error("disabled");
  };
  assert.equal(readKept(broken, key, first), null);
  assert.throws(() => keep(broken, key, changed, first));
});
