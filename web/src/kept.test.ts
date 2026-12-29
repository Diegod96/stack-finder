// What a reload brings back, and that nobody else ever gets it. Offline, with a made-up sign-in.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import type { Report } from "./api";
import { keep, keptKey, readKept, type Choices } from "./kept.ts";
import { clearTab, createSession } from "./session.ts";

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

/** A tab signed in as "a", with changes kept, as page.tsx sets up its session. */
async function signedIn() {
  const storage = store();
  let answer: () => { mark: string; lasts: number } = () => ({ mark: "a", lasts: 60_000 });
  const session = createSession({
    check: async () => answer(),
    owned: async () => {},
    shows: () => "results",
    forget: (mark) => clearTab(storage, mark),
    tell: () => {},
    now: () => 0,
  });
  await session.open();
  const key = keptKey(session.mark()!, report);
  keep(() => storage, key, changed, first);
  assert.deepEqual(readKept(() => storage, key, first), changed);
  return { storage, session, next: (say: typeof answer) => (answer = say) };
}

/** Nothing is left, and whoever comes next sees the report as it was made. */
function isGone(storage: Storage) {
  assert.deepEqual(Object.keys(storage), []);
  for (const mark of ["a", "b"]) assert.equal(readKept(() => storage, keptKey(mark, report), first), null);
}

async function lostAccess(error: object) {
  const tab = await signedIn();
  tab.session.hide("hidden");
  tab.next(() => {
    throw Object.assign(new Error(), error);
  });
  await tab.session.open();
  isGone(tab.storage);
}

test("another account takes over the tab: nothing of the last one stays", async () => {
  const tab = await signedIn();
  tab.session.hide("hidden");
  tab.next(() => ({ mark: "b", lasts: 60_000 }));
  await tab.session.open(); // sees the change, and forgets
  isGone(tab.storage);
});

test("a sign-out drops what was kept", () => lostAccess({ status: 401 }));
test("revoked access drops what was kept", () => lostAccess({ status: 403 }));
test("a deleted member's changes are dropped", () => lostAccess({ status: 403 }));

test("another tab says that the sign-in changed: what was kept goes", async () => {
  const tab = await signedIn();
  tab.session.heard({ mark: "b" });
  isGone(tab.storage);
});

test("the first choices are not kept, and what does not fit is ignored", () => {
  const storage = store();
  const key = keptKey("a", report);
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
