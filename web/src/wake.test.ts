// The first call that wakes a sleeping service. Offline, with a made-up server.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import * as apiModule from "./api.ts";
import { opensInAddress } from "./address.ts";
import { busy, createFlow } from "./flow.ts";
import { wakeWhenSeen } from "./wake.ts";

const settle = () => new Promise((done) => setImmediate(done));

test("the service is woken once when a visible start page is looked at", () => {
  let seen = false;
  let woke = 0;
  const look = wakeWhenSeen(() => seen, () => woke++);
  look();
  assert.equal(woke, 0); // a tab opened in the background waits until it is looked at
  seen = true;
  look();
  assert.equal(woke, 1);
  for (const visible of [true, false, true]) {
    seen = visible;
    look();
  }
  assert.equal(woke, 1); // once per page load, not at each return to the tab
});

test("saved addresses open their own content instead of a second wake-up call", () => {
  for (const search of ["?run=r1", "?demo=1", "?setup=p1"]) assert.equal(opensInAddress(search), true);
  assert.equal(opensInAddress("?other=1"), false);
});

test("typing on the start page works while the service is being woken", async () => {
  const real = globalThis.fetch;
  const answer = Promise.withResolvers<Response>();
  let calls = 0;
  globalThis.fetch = async () => (calls += 1, answer.promise);
  try {
    const flow = createFlow(apiModule);
    assert.equal(busy(flow.get()), false);
    wakeWhenSeen(() => true, () => void apiModule.getRecent(new AbortController().signal));
    flow.write("my app");
    flow.write("my app, edited");
    assert.deepEqual([calls, flow.draft(), busy(flow.get()), apiModule.isStarting()], [1, "my app, edited", false, false]);
    answer.resolve(Response.json([]));
    await settle();
    assert.deepEqual([calls, flow.draft(), flow.get(), apiModule.isStarting()], [1, "my app, edited", { step: "start" }, false]);
  } finally {
    globalThis.fetch = real;
  }
});

test("the page wakes the service when it is opened on the start page", () => {
  const page = readFileSync(new URL("./app/page.tsx", import.meta.url), "utf8");
  assert.match(page, /wakeWhenSeen\(\(\) => !document\.hidden/);
  assert.match(page, /api.getRecent\(stop.signal\)/);
  assert.match(page, /document\.addEventListener\("visibilitychange", wake\)/);
});
