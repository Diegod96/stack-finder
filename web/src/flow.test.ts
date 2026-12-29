import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import type { Need, Product, Report, Run, Size, StartRequest } from "./api";
import { decide, getRun, needEdits, startRun } from "./api.ts";
import type { operations } from "./api-types";
import { chosen, createFlow, toSource, type Flow, type FlowApi } from "./flow.ts";
import { firstToolCost, stages } from "./progress.ts";

const report: Report = JSON.parse(
  readFileSync(new URL("../../api/src/stack_finder/sample/report.json", import.meta.url), "utf8"),
);
const run = (change: Partial<Run> = {}): Run => ({
  id: "r1",
  status: "running",
  events: [],
  cost_usd: 0,
  limit_usd: 0.5,
  report: null,
  ...change,
});
const problem = (status: number, text: string) => Object.assign(new Error(text), { status });

/** What the page does with a need when the person answers it. */
const answered = (need: Need, level: "must" | "nice"): Need => ({ ...need, level, source: "person", question: null });

/** A made-up server. `polls` are the answers to each check on the run, in order. */
function world(change: Partial<FlowApi> = {}, polls: (Run | Error)[] = []) {
  const sent: StartRequest[] = [];
  const steps: string[] = [];
  const pauses: number[] = [];
  const api: FlowApi = {
    createProject: async () => structuredClone(report.project),
    getSizes: async () => structuredClone(report.sizes),
    getCategories: async () => ["database", "app_hosting", "server"],
    getProducts: async () => report.products,
    startRun: async (request) => (sent.push(request), run()),
    getRun: async () => {
      const next = polls.shift();
      if (!next) throw problem(404, "asked too often"); // anything else is asked again for ever
      if (next instanceof Error) throw next;
      return next;
    },
    getReport: async () => report,
    ...change,
  };
  const flow = createFlow(api, async (ms) => void pauses.push(ms));
  flow.subscribe(() => steps.push(flow.get().step));
  return { flow, sent, steps, pauses };
}
function at<S extends Flow["step"]>(flow: { get(): Flow }, step: S) {
  const now = flow.get();
  assert.equal(now.step, step);
  return now as Extract<Flow, { step: S }>;
}

test("a link, a site and words are told apart", () => {
  assert.deepEqual(toSource(" github.com/a/b "), { kind: "github", text: "https://github.com/a/b" });
  assert.equal(toSource("https://github.com/a/b").kind, "github");
  assert.deepEqual(toSource("shop.example.com/x"), { kind: "site", text: "https://shop.example.com/x" });
  assert.equal(toSource("Node.js").kind, "description");
  assert.equal(toSource("An app with Postgres, see https://a.com").kind, "description");
});

test("from a link to a report, with every edit sent", async () => {
  const done = run({ status: "done", report });
  const { flow, sent, steps } = world({}, [run({ cost_usd: 0.01 }), done]);
  await flow.readProject("https://github.com/example/invoice-bell");
  const { setup } = at(flow, "setup");
  assert.equal(setup.size, "side_project");
  assert.equal(chosen(setup).length, report.products.length);

  const needs = setup.needs.map((n) => (n.id === "backups" ? answered(n, "must") : n));
  const sizes = setup.sizes.map((s): Size =>
    s.name === "launch" ? { ...s, usage: { ...s.usage, storage_gb: { value: 9, low: 9, high: 9 } } } : s,
  );
  flow.edit({ needs, sizes, size: "launch", skipped: ["tidepool"] });
  await flow.startRun();

  assert.equal(at(flow, "report").report.id, report.id);
  assert.equal(sent.length, 1);
  assert.equal(sent[0].size.usage.storage_gb.value, 9);
  assert.equal(sent[0].project_id, report.project.id);
  assert.deepEqual(sent[0].needs, [{ id: "backups", level: "must", max_usd_per_month: null }]);
  assert.ok(!sent[0].product_ids?.includes("tidepool"));
  assert.deepEqual([...new Set(steps)], ["reading", "setup", "running", "report"]);

  flow.back();
  assert.deepEqual(at(flow, "setup").setup.skipped, ["tidepool"]);
});

test("only the person's own answers are sent, never the needs or their proof", async () => {
  const { needs, size } = report.decision.inputs;
  const sent = needEdits(needs).map((n) => n.id);
  const settled = (n: Need) => n.source === "person" && !n.question && n.level !== "unknown";
  assert.deepEqual(sent, needs.filter(settled).map((n) => n.id));

  const changed = needs.map((n) =>
    n.test.type === "budget" ? { ...answered(n, "must"), test: { ...n.test, max_usd_per_month: 12 } } : n,
  );
  // The API refuses to turn a budget on without its amount, so that is always sent, also when 0.
  const budget = needs.find((n) => n.test.type === "budget")!;
  const test = { type: "budget", max_usd_per_month: 0 } as const;
  for (const level of ["must", "nice", "not_needed"] as const) {
    assert.deepEqual(needEdits([{ ...answered(budget, "must"), level, test }]), [
      { id: budget.id, level, max_usd_per_month: 0 },
    ]);
  }
  assert.deepEqual(needEdits([{ ...budget, level: "unknown", source: "guess" }]), []);

  const real = globalThis.fetch;
  let body = "";
  globalThis.fetch = async (_, init) => ((body = String(init?.body)), Response.json(report.decision));
  try {
    await decide("r1", { ...report.decision.inputs, needs: changed });
  } finally {
    globalThis.fetch = real;
  }
  const request = JSON.parse(body);
  assert.deepEqual(Object.keys(request).sort(), ["needs", "preferred_plan_id", "report_id", "size"]);
  assert.deepEqual(request.size, size);
  assert.ok(request.needs.some((n: { max_usd_per_month: number }) => n.max_usd_per_month === 12));
});

test("a project that cannot be read says why", async () => {
  const { flow } = world({ createProject: async () => Promise.reject(problem(422, "That repo is private.")) });
  await flow.readProject("https://github.com/a/b");
  assert.match(at(flow, "start").error!, /That repo is private\./);
  await flow.readProject("  ");
  assert.match(at(flow, "start").error!, /Paste a link/);
});

test("the limit and a failure keep the setup, and never show a report", async () => {
  for (const last of [
    run({ status: "stopped_at_limit", cost_usd: 0.49 }),
    run({ status: "failed", error: "No tools." }),
  ]) {
    const { flow } = world({}, [last]);
    await flow.readProject("words");
    await flow.startRun();
    const now = at(flow, "running");
    assert.equal(now.run?.status, last.status);
    flow.back();
    at(flow, "setup");
  }
});

test("a lost connection slows down, keeps the news and goes on", async () => {
  const lost = new Error("offline");
  const { flow, pauses } = world({}, [run({ cost_usd: 0.02 }), lost, lost, run({ status: "done", report })]);
  let kept: number | undefined;
  flow.subscribe(() => {
    const now = flow.get();
    if (now.step === "running" && now.offline) kept = now.run?.cost_usd;
  });
  await flow.resume("r1");
  at(flow, "report");
  assert.equal(kept, 0.02);
  assert.deepEqual(pauses, [1000, 2000, 4000]);
});

test("a run that is gone, or done without a report, ends plainly", async () => {
  const gone = world({}, [problem(404, "No such run")]);
  await gone.flow.resume("nope");
  assert.match(at(gone.flow, "running").error!, /could not be found/);
  const empty = world({}, [run({ status: "done" })]);
  await empty.flow.resume("r1");
  assert.match(at(empty.flow, "running").error!, /report is missing/);
});

test("a run that does not start goes back to the setup and is not sent twice", async () => {
  let calls = 0;
  const { flow } = world({ startRun: async () => (calls++, Promise.reject(problem(422, "Broken."))) });
  await flow.readProject("words");
  await Promise.all([flow.startRun(), flow.startRun()]);
  assert.equal(calls, 1);
  assert.match(at(flow, "setup").error!, /did not start\. Broken\./);
  flow.edit({ skipped: report.products.map((p) => p.id) });
  await flow.startRun();
  assert.equal(calls, 1);
  assert.match(at(flow, "setup").error!, /at least one tool/);
});

test("a start with no clear answer warns that a run may be going, also after an edit", async () => {
  for (const lost of [new TypeError("Failed to fetch"), problem(500, "Broken.")]) {
    const { flow } = world({ startRun: async () => Promise.reject(lost) });
    await flow.readProject("words");
    await flow.startRun();
    flow.edit({ skipped: ["tidepool"] });
    const now = at(flow, "setup");
    assert.equal(now.unsure, true);
    assert.equal(now.error, undefined);
  }
});

test("a refused retry keeps the warning about the first start", async () => {
  const answers = [new TypeError("Failed to fetch"), problem(422, "Too many.")];
  const { flow } = world({ startRun: async () => Promise.reject(answers.shift()) });
  await flow.readProject("words");
  await flow.startRun();
  await flow.startRun();
  const now = at(flow, "setup");
  assert.equal(now.unsure, true);
  assert.match(now.error!, /Too many\./);
});

test("an empty box leaves a run alone", async () => {
  const { flow } = world({}, [run({ status: "stopped_at_limit" })]);
  await flow.resume("r1");
  await flow.readProject(" ");
  at(flow, "running");
});

test("edits made in the report go back to the setup", async () => {
  const { flow, sent } = world({}, [run({ status: "done", report }), run({ status: "done", report })]);
  await flow.readProject("words");
  await flow.startRun();
  const needs = report.project.needs.map((n) => answered(n, "nice"));
  flow.back({ needs, sizes: report.sizes, size: "demo" });
  await flow.startRun();
  assert.equal(sent[1].size.name, "demo");
  assert.deepEqual(sent[1].needs!.map((n) => [n.id, n.level]), needs.map((n) => [n.id, "nice"]));
});

test("a late answer never replaces a newer choice", async () => {
  const waiting: ((p: Product[]) => void)[] = [];
  const { flow } = world({ getProducts: () => new Promise((done) => waiting.push(done)) });
  const reading = flow.readProject("words");
  while (!waiting.length) await new Promise((r) => setImmediate(r));
  const changing = flow.setCategory("server");
  waiting[1]([]);
  waiting[0](report.products);
  await Promise.all([reading, changing]);
  const { setup } = at(flow, "setup");
  assert.equal(setup.category, "server");
  assert.deepEqual(setup.products, { state: "ready", list: [] });

  let answer: (r: Report) => void = () => {};
  const slow = world({ getReport: () => new Promise((done) => (answer = done)) });
  const opening = slow.flow.openDemo();
  slow.flow.reset();
  answer(report);
  await opening;
  at(slow.flow, "start");
});

test("each kind of tool has its own starting memory, and an edit stays", async () => {
  const exact = (value: number) => ({ low: value, value, high: value });
  const asked: string[] = [];
  const { flow } = world({
    getSizes: async (project, category) => {
      asked.push(`${project} ${category}`);
      const memory_gb = exact(category === "server" ? 0.75 : 0.5);
      return report.sizes.map((s) => ({ ...s, usage: { ...s.usage, memory_gb } }));
    },
  });
  const memory = () => at(flow, "setup").setup.sizes.map((s) => s.usage.memory_gb.value);
  await flow.readProject("words");
  assert.deepEqual(memory(), [0.5, 0.5, 0.5]);
  await flow.setCategory("server");
  assert.equal(asked.at(-1), `${report.project.id} server`);
  assert.deepEqual(memory(), [0.75, 0.75, 0.75]);
  const [first, ...rest] = at(flow, "setup").setup.sizes;
  flow.edit({ sizes: [{ ...first, usage: { ...first.usage, memory_gb: exact(0.3) } }, ...rest] });
  await flow.setCategory("app_hosting");
  assert.deepEqual(memory(), [0.3, 0.5, 0.5]);
});

test("a list that does not load can be asked for again", async () => {
  let broken = true;
  const { flow } = world({
    getProducts: async () => {
      if (broken) throw new Error("Down.");
      return report.products;
    },
  });
  await flow.readProject("words");
  assert.deepEqual(at(flow, "setup").setup.products, { state: "failed", why: "Down." });
  broken = false;
  await flow.loadProducts();
  assert.equal(at(flow, "setup").setup.products.state, "ready");
});

test("steps follow the events, and the first tool's cost waits until it is known", () => {
  const event = (seq: number, step: Run["events"][number]["step"], cost_usd: number) =>
    ({ seq, at: "2026-12-22T00:00:00Z", step, message: "m", product_id: null, cost_usd }) as const;
  assert.deepEqual(stages([], "running").map((s) => s.state), ["now", "waiting", "waiting", "waiting", "waiting"]);
  const start = [event(1, "first_tool", 0)];
  assert.equal(firstToolCost(start), null);
  const later = [...start, event(2, "first_tool", 0.01), event(3, "other_tools", 0.03)];
  assert.equal(firstToolCost(later), 0.01);
  assert.deepEqual(stages(later, "stopped_at_limit").map((s) => s.state), ["done", "stopped", "waiting", "waiting", "waiting"]);
});

test("only kinds with tools are offered, and a run gets only its own amounts", async () => {
  const one = { low: 1, value: 1, high: 1 };
  const getSizes = async () =>
    report.sizes.map((s) => ({ ...s, usage: { ...s.usage, emails: one, emails_per_day: one } }));
  const { flow, sent } = world({ getSizes, getCategories: async () => ["email"] }, [run({ status: "done", report })]);
  await flow.readProject("words");
  const { setup } = at(flow, "setup");
  assert.deepEqual([setup.categories, setup.category], [["email"], "email"]);
  await flow.startRun();
  assert.deepEqual(Object.keys(sent[0].size.usage), ["emails", "emails_per_day"]);

  // The report knows only its own amounts. Going back keeps the edits and all the others.
  const sizes = [{ ...sent[0].size, usage: { emails: { low: 7, value: 7, high: 7 }, emails_per_day: one } }] as Size[];
  flow.back({ needs: setup.needs, sizes, size: sent[0].size.name });
  const [size] = at(flow, "setup").setup.sizes;
  assert.equal(size.usage.emails.value, 7);
  assert.deepEqual(size.usage.storage_gb, setup.sizes.find((s) => s.name === size.name)!.usage.storage_gb);
});

test("project and demo actions cannot interrupt a start or active research, even offline", async () => {
  for (const action of ["demo", "project"] as const) {
    const { flow, sent } = world({}, [new Error("offline"), run(), run({ status: "done", report })]);
    await flow.readProject("words");
    const seen: string[] = [];
    flow.subscribe(() => {
      const state = flow.get();
      if ((state.step === "setup" && state.starting) || state.step === "running") {
        seen.push(state.step === "setup" ? "starting" : state.offline ? "offline" : state.runId);
        if (action === "demo") void flow.openDemo();
        else void flow.readProject("another project");
        void flow.startRun();
      }
    });
    await flow.startRun();
    assert.deepEqual(seen, ["starting", "r1", "offline", "r1"]);
    assert.equal(sent.length, 1);
    at(flow, "report");
  }
});

test("checking a missing run again only looks it up and keeps the requested run link", async () => {
  const { flow, sent } = world({}, [problem(404, "Missing"), run({ status: "done", report })]);
  await flow.resume("r1");
  assert.equal(at(flow, "running").run, undefined);
  await flow.resume("r1");
  assert.equal(at(flow, "report").runId, "r1");
  assert.equal(sent.length, 0);
});

test("a missing lookup after acceptance keeps the spending warning when returning to setup", async () => {
  const { flow, sent } = world({}, [problem(404, "Missing")]);
  await flow.readProject("words");
  await flow.startRun();
  assert.equal(at(flow, "running").runId, "r1");
  flow.back();
  assert.equal(at(flow, "setup").unsure, true);
  assert.equal(sent.length, 1);
});

test("an empty catalog makes no size request or run", async () => {
  let requested = false;
  const { flow, sent } = world({
    getCategories: async () => [],
    getSizes: async () => { requested = true; return []; },
  });
  await flow.readProject("words");
  assert.match(at(flow, "start").error!, /no tools available/);
  assert.equal(requested, false);
  assert.equal(sent.length, 0);
});

test("a start is followed to its report, whether the API says 200 or 202", async () => {
  type Starts = operations["create_run_api_runs_post"]["responses"];
  const real = globalThis.fetch;
  try {
    for (const status of [200, 202] satisfies (keyof Starts)[]) {
      const began: Starts[typeof status]["content"]["application/json"] = run({ id: "mine" });
      const polls = [run({ id: "mine", cost_usd: 0.01 }), run({ id: "mine", status: "done", report })];
      const asked: string[] = [];
      globalThis.fetch = async (url, init) => {
        asked.push(`${init?.method ?? "GET"} ${url}`);
        if (init?.method === "POST") return Response.json(began, { status });
        const next = polls.shift();
        return Response.json(next ?? { detail: "asked too often" }, { status: next ? 200 : 404 });
      };
      const { flow, steps } = world({ startRun, getRun });
      const seen: (Run | undefined)[] = [];
      flow.subscribe(() => {
        const now = flow.get();
        if (now.step === "running") seen.push(now.run);
      });
      await flow.readProject("words");
      await flow.startRun();

      assert.deepEqual(asked, ["POST /api/runs", "GET /api/runs/mine", "GET /api/runs/mine"]);
      assert.deepEqual(seen.map((r) => [r?.id, r?.cost_usd]), [["mine", 0], ["mine", 0.01]]);
      assert.deepEqual([...new Set(steps)], ["reading", "setup", "running", "report"]);
      assert.deepEqual([at(flow, "report").runId, at(flow, "report").report], ["mine", report]);
    }
  } finally {
    globalThis.fetch = real;
  }
});
