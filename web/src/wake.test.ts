// The first call that wakes a sleeping service. Offline, with a made-up server.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import * as apiModule from "./api.ts";
import { opensInAddress } from "./address.ts";
import { busy, createFlow } from "./flow.ts";
import { wakeWhenSeen } from "./wake.ts";

const settle = () => new Promise((done) => setImmediate(done));
const starting = () =>
  Response.json(
    { detail: "The service is starting. Try again shortly." },
    { status: 503, headers: { "x-no-capacity": "1", "retry-after": "5" } },
  );

test("the service is woken once when a visible start page is looked at", () => {
  let seen = false;
  let woke = 0;
  const look = wakeWhenSeen(() => seen, () => opensInAddress(""), () => woke++);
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

test("a run or the demo in the address sends no extra wake-up call", () => {
  for (const search of ["?run=r1", "?demo=1"]) {
    let woke = 0;
    const look = wakeWhenSeen(() => true, () => opensInAddress(search), () => woke++);
    look();
    assert.equal(woke, 0, search);
  }
  assert.equal(opensInAddress("?other=1"), false);
});

test("waking the service shows nothing, and a failure is silent", async () => {
  const real = globalThis.fetch;
  try {
    let calls = 0;
    let fail = false;
    globalThis.fetch = async () => {
      calls += 1;
      if (fail) throw new TypeError("Failed to fetch");
      return starting();
    };
    const said: boolean[] = [];
    const stop = apiModule.onStarting(() => said.push(apiModule.isStarting()));
    let woke = 0;
    const wake = () => {
      woke += 1;
      apiModule.warm();
    };
    wakeWhenSeen(() => true, () => false, wake)();
    assert.deepEqual([woke, calls, apiModule.isStarting(), said], [1, 1, false, []]);
    await settle();
    assert.deepEqual([calls, apiModule.isStarting(), said], [1, false, []]); // no retry, and no line

    fail = true;
    wakeWhenSeen(() => true, () => false, wake)();
    await settle(); // a rejected fetch does not escape as an unhandled rejection
    assert.deepEqual([woke, calls, apiModule.isStarting(), said], [2, 2, false, []]);
    stop();
  } finally {
    globalThis.fetch = real;
  }
});

test("typing on the start page works while the service is being woken", async () => {
  const real = globalThis.fetch;
  const answer = Promise.withResolvers<Response>();
  let calls = 0;
  globalThis.fetch = async () => (calls += 1, answer.promise);
  try {
    const flow = createFlow(apiModule);
    assert.equal(busy(flow.get()), false);
    wakeWhenSeen(() => true, () => opensInAddress(""), apiModule.warm);
    flow.write("my app");
    flow.write("my app, edited");
    assert.deepEqual([calls, flow.draft(), busy(flow.get()), apiModule.isStarting()], [1, "my app, edited", false, false]);
    answer.resolve(starting());
    await settle();
    assert.deepEqual([calls, flow.draft(), flow.get(), apiModule.isStarting()], [1, "my app, edited", { step: "start" }, false]);
  } finally {
    globalThis.fetch = real;
  }
});

test("the page wakes the service when it is opened on the start page", () => {
  const page = readFileSync(new URL("./app/page.tsx", import.meta.url), "utf8");
  assert.match(page, /wakeWhenSeen\(\(\) => !document\.hidden, \(\) => opensInAddress\(location\.search\)/);
  assert.match(page, /document\.addEventListener\("visibilitychange", wake\)/);
});
