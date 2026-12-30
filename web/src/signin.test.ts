// Runs offline, with a stand-in for Clerk.
import assert from "node:assert/strict";
import { test } from "node:test";
import { loadClerk, hasSession, freshToken } from "./clerk.ts";
import { createSession, isStarting, type Env } from "./session.ts";
import { arrive, kept, signOut } from "./signin.ts";

type Clerk = NonNullable<Awaited<ReturnType<typeof loadClerk>>>;

function clerk({ signedIn = true, status = "ready", token = "t" as string | null, ends = true, reached = true } = {}) {
  const done: unknown[] = [];
  const session = {
    getToken: async (options: unknown) => (done.push(["token", options]), token),
  };
  const made = {
    status,
    session: signedIn ? session : null,
    client: { signedInSessions: signedIn ? [session] : [] },
    async signOut(after: () => void) {
      done.push("sign out");
      if (!ends) throw new Error("refused");
      if (reached) made.client.signedInSessions = [];
      after();
    },
  };
  return { done, load: async () => made as unknown as Clerk };
}

test("only a run or the demo is kept of an address", () => {
  for (const [search, left] of [
    ["", ""], ["?run=0f3a", "?run=0f3a"], ["?demo=1", "?demo=1"], ["?run=a&demo=1", "?run=a"],
    ["?run=a/b&demo=1", "?demo=1"], ["?run=a%26next%3Dx", ""], ["?run=" + "a".repeat(129), ""],
    ["?demo=true", ""], ["?next=https://evil.test&redirect_url=//evil.test", ""],
  ])
    assert.equal(kept(search), left, search);
});

test("the page is opened only once our own server accepts a new token", async () => {
  const run = async (status: number, how: Parameters<typeof clerk>[0] = {}) => {
    const { load, done } = clerk(how);
    let cleared = 0;
    const found = await arrive(load, async () => (done.push("asked"), new Response(null, { status })), () => cleared++);
    return { found, done, cleared };
  };
  // A new token first, or the server would be asked about the one made for Clerk's own page.
  assert.deepEqual(await run(200), { found: "in", done: [["token", { skipCache: true }], "asked"], cleared: 0 });
  assert.equal((await run(401)).found, "refused"); // it stays, so the two pages cannot loop
  for (const status of [403, 500, 503]) assert.equal((await run(status)).found, "unreachable");
  assert.deepEqual(await run(200, { signedIn: false }), { found: "out", done: [], cleared: 1 });
  assert.deepEqual(await run(200, { signedIn: false, status: "degraded" }), { found: "unreachable", done: [], cleared: 1 });
  assert.equal((await run(200, { token: null })).found, "unreachable");
  const never = () => assert.fail("not asked");
  assert.equal(await arrive(async () => null, never, never), "unreachable");
  assert.equal(await arrive(async () => Promise.reject(new Error("offline")), never, never), "unreachable");
});

test("a sign-out hides and forgets before Clerk is asked, and is done only when Clerk says so", async () => {
  const order: string[] = [];
  const env: Env = {
    check: async () => ({ mark: "m1", lasts: 60_000 }),
    owned: async () => {},
    shows: () => "results",
    forget: (mark) => void (mark || order.push("forgot")),
    tell: (message) => void ("over" in message && order.push("told the other tabs")),
    now: () => 0,
  };
  const session = createSession(env);
  await session.open();
  const { load, done } = clerk();
  await signOut(
    () => (session.leave(), order.push(`page ${session.get().state}`)),
    async () => (order.push("clerk"), load()),
    () => order.push("left"),
  );
  assert.deepEqual(order, ["forgot", "told the other tabs", "page paused", "clerk", "left"]);
  assert.deepEqual(session.get(), { state: "paused", why: "signed out", at: undefined });
  assert.deepEqual(done, ["sign out"]);

  let went = 0; // as if signed out, when they are not
  await assert.rejects(signOut(() => {}, clerk({ ends: false }).load, () => went++));
  await assert.rejects(signOut(() => {}, clerk({ reached: false }).load, () => went++));
  await assert.rejects(signOut(() => {}, async () => null, () => went++));
  assert.equal(went, 0);
});

test("without a key nothing of Clerk is loaded", async () => {
  delete process.env.NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY;
  assert.equal(await loadClerk(), null); // a load would need a browser, and fail here
  assert.equal(hasSession(), false);
  await freshToken();
});

test("a service that is being started is named, with when to try again", async () => {
  const session = createSession({
    check: async () => Promise.reject(Object.assign(new Error(), { status: 503, capacity: true, at: 30_000 })),
    owned: async () => {},
    shows: () => "nothing",
    forget: () => {},
    tell: () => {},
    now: () => 0,
  });
  await session.open();
  assert.deepEqual(session.get(), { state: "paused", why: "capacity", at: 30_000 });
  assert.ok(isStarting("capacity", 30_000));
  assert.ok(!isStarting("capacity")); // no time said: busy, as before
  assert.ok(!isStarting("unchecked", 30_000));
});
