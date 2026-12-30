import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { test, type TestContext } from "node:test";
import { createElement, isValidElement, type ReactElement, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import ts from "typescript";
import type { Need, Product, Report, Run, Size, StartRequest } from "./api";
import { currentRoute, opensInAddress, restoreAddress, route } from "./address.ts";
import { createProject, decide, getCategories, getHints, getRun, isStarting, needEdits, startRun } from "./api.ts";
import type { operations } from "./api-types";
import { ABOUT } from "./categories/index.ts";
import * as apiModule from "./api.ts";
import * as flowModule from "./flow.ts";
import { busy, chosen, createFlow, startToRepeat, toSource, type Flow, type FlowApi, type Setup } from "./flow.ts";
import * as facts from "./facts.ts";
import * as progress from "./progress.ts";
import type { Notice, Watch } from "./live.ts";
import { firstToolCost, MAYBE_CHARGED, stages } from "./progress.ts";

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
    getProject: async () => structuredClone(report.project),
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
  assert.deepEqual(Object.keys(request).sort(), ["needs", "preferred_plan_id", "report_id", "size", "tab", "turn"]);
  assert.deepEqual(request.size, size);
  assert.ok(request.needs.some((n: { max_usd_per_month: number }) => n.max_usd_per_month === 12));
});

test("reading a project asks for its sizes once, together with the tools", async () => {
  const asked: string[] = [];
  const sizes = Promise.withResolvers<Size[]>();
  const { flow } = world({
    getSizes: async () => (asked.push("sizes"), sizes.promise),
    getProducts: async () => (asked.push("products"), report.products),
  });
  const read = flow.readProject("words");
  await new Promise((done) => setImmediate(done));
  assert.deepEqual(asked.toSorted(), ["products", "sizes"]); // the tools do not wait for the sizes
  sizes.resolve(structuredClone(report.sizes));
  await read;
  assert.equal(asked.length, 2);
  assert.equal(at(flow, "setup").setup.products.state, "ready");
});

test("a project that is left while it is read asks for nothing more", async () => {
  const asked: string[] = [];
  const { flow } = world({
    getCategories: async () => (flow.reset(), ["database"]),
    getSizes: async () => (asked.push("sizes"), report.sizes),
    getProducts: async () => (asked.push("products"), report.products),
  });
  await flow.readProject("words");
  assert.deepEqual([asked, flow.get().step], [[], "start"]);
});

test("a project that cannot be read says why", async () => {
  const { flow } = world({ createProject: async () => Promise.reject(problem(422, "That repo is private.")) });
  await flow.readProject("https://github.com/a/b");
  assert.match(at(flow, "start").error!, /That repo is private\./);
  await flow.readProject("  ");
  assert.match(at(flow, "start").error!, /Paste a link/);
});

test("only an answer that means private or a wrong link is told that way, and every other keeps its words", async () => {
  const told = async (error: Error) => {
    const { flow } = world({ createProject: async () => Promise.reject(error) });
    await flow.readProject("https://github.com/a/b");
    return at(flow, "start").error;
  };
  const shut = "We couldn’t read that project. It may be private, or the link may be wrong.";
  for (const why of [
    "That project is private or does not exist.",
    "That address could not be found.",
    "The site answered with error 404.",
  ])
    assert.equal(await told(problem(422, why)), shut, why);
  for (const why of [
    "The site took too long to answer.",
    "That link points to a private address, so it was not opened.",
    "The site answered with error 500.",
  ])
    assert.equal(await told(problem(422, why)), why);
  assert.equal(await told(problem(429, "Too many projects today.")), "Too many projects today.");
  assert.equal(await told(new TypeError("Failed to fetch")), "We couldn’t read that project. Failed to fetch.");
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
  assert.deepEqual(pauses, [2000, 2000, 4000]); // after an answer, then after each failure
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

const UUID4 = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
const lost = () => new TypeError("Failed to fetch");
/** Answers each start in turn: an error, or the id of its run. `starts` is each as it would be sent. */
function answering(...answers: (Error | string)[]) {
  const starts: { key: string; body: string }[] = [];
  const startRun: FlowApi["startRun"] = async (request, key) => {
    starts.push({ key, body: JSON.stringify(request) });
    const next = answers.shift();
    if (typeof next !== "string") throw next ?? new Error("asked too often");
    return { id: next };
  };
  return { startRun, starts };
}

test("a start without a clear answer is asked for again as the very same one, until a run is known", async () => {
  const { startRun, starts } = answering(lost(), problem(502, "No"), problem(503, "No"), new SyntaxError("Not JSON"), "r1");
  const reads: string[] = [];
  const getRun = async (id: string) => (reads.push(id), run({ status: "done", report }));
  const { flow } = world({ startRun, getRun });
  await flow.readProject("words");
  assert.equal(startToRepeat(at(flow, "setup").setup), undefined);
  for (let presses = 1; presses <= 4; presses++) {
    await Promise.all([flow.startRun(), flow.startRun(), flow.startRun()]); // pressed fast
    const { setup, unsure, error } = at(flow, "setup");
    assert.deepEqual([starts.length, unsure, error, setup.unanswered?.length], [presses, true, undefined, 1]);
    assert.equal(startToRepeat(setup)?.key, starts[0].key);
  }
  await flow.startRun();
  assert.match(starts[0].key, UUID4);
  assert.deepEqual(starts, Array(5).fill(starts[0]));
  assert.deepEqual([at(flow, "report").runId, reads], ["r1", ["r1"]]); // from here on it is only read

  // That one is settled, so the same inputs are a new start, which the person asks for.
  flow.back();
  const { setup, unsure } = at(flow, "setup");
  assert.deepEqual([startToRepeat(setup), unsure], [undefined, false]);
  await flow.startRun();
  assert.notEqual(starts[5].key, starts[0].key);
});

test("other inputs are another start, and only the first ones ask for the first start again", async () => {
  const { startRun, starts } = answering(lost(), lost(), lost(), "r2", "r1");
  const products = [...report.products];
  const { flow } = world({ startRun, getProducts: async () => [...products] }, [
    run({ id: "r2", status: "done", report }), run({ status: "done", report }),
  ]);
  const again = () => startToRepeat(at(flow, "setup").setup)?.key;
  await flow.readProject("words");
  await flow.startRun();
  const [first] = starts;

  products.reverse(); // the same list, that now comes in another order
  await flow.loadProducts();
  assert.notDeepEqual(chosen(at(flow, "setup").setup).map((p) => p.id), JSON.parse(first.body).product_ids);
  assert.equal(again(), first.key);
  await flow.startRun();
  assert.deepEqual(starts[1], first); // word for word as it was sent

  const { needs, sizes, size } = at(flow, "setup").setup;
  const edits: Partial<Setup>[] = [
    { skipped: [report.products[0].id] }, { size: sizes.find((s) => s.name !== size)!.name },
    { needs: needs.map((need) => answered(need, "nice")) }, { category: "app_hosting" },
  ];
  for (const edit of edits) {
    const before = at(flow, "setup").setup;
    flow.edit(edit);
    assert.deepEqual([again(), at(flow, "setup").unsure], [undefined, true], Object.keys(edit)[0]);
    flow.edit(before);
    assert.equal(again(), first.key);
  }

  flow.edit({ skipped: [report.products[0].id] });
  await flow.startRun();
  assert.notEqual(starts[2].key, first.key);
  assert.notEqual(starts[2].body, first.body);
  await flow.startRun(); // now this one is repeated, and answered
  assert.deepEqual(starts[3], starts[2]);
  assert.equal(at(flow, "report").runId, "r2");

  flow.back(); // which says nothing about the first
  assert.deepEqual([at(flow, "setup").unsure, again()], [true, undefined]);
  flow.edit({ skipped: [] });
  await flow.startRun();
  assert.deepEqual([starts[4], at(flow, "report").runId], [first, "r1"]);
  flow.back();
  assert.equal(at(flow, "setup").unsure, false);
});

test("a refusal ends a new start, but never the doubt about an earlier one", async () => {
  const refusals = [problem(409, "No."), problem(422, "No."), problem(429, "No."), asleep()];
  for (const refusal of refusals) {
    const { startRun, starts } = answering(refusal, lost(), refusal, refusal, "r1");
    const { flow } = world({ startRun }, [run({ status: "done", report })]);
    await flow.readProject("words");
    await flow.startRun();
    const clear = at(flow, "setup");
    assert.deepEqual([clear.unsure, startToRepeat(clear.setup)], [false, undefined]);
    assert.match(clear.error!, /^The run did not start\./);
    await flow.startRun(); // so this is a new one, and it is lost
    assert.notEqual(starts[1].key, starts[0].key);

    await flow.startRun();
    const doubt = at(flow, "setup");
    assert.deepEqual([doubt.unsure, startToRepeat(doubt.setup)?.key], [true, starts[1].key]);
    assert.match(doubt.error!, /^That try did not go through\./); // not that no run began

    flow.edit({ skipped: [report.products[0].id] });
    await flow.startRun(); // another one, that is refused, so only the first stays in doubt
    flow.edit({ skipped: [] });
    await flow.startRun();
    assert.deepEqual(starts.map((s) => starts.findIndex((other) => other.key === s.key)), [0, 1, 1, 3, 1]);
    at(flow, "report");
  }
});

/** What the views say of a service that is starting, if it is. */
let starting: string | undefined;
/** A real view, without a browser. The parts it is made of stay unopened. */
function viewOf<T>(name: string): T {
  const file = readFileSync(new URL(`./components/${name}.tsx`, import.meta.url), "utf8");
  const { outputText } = ts.transpileModule(file, {
    compilerOptions: { jsx: ts.JsxEmit.ReactJSX, module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  });
  const part = () => null;
  const parts: Record<string, unknown> = {
    "@/flow": flowModule,
    "@/categories": { ABOUT },
    "@/facts": facts,
    "@/progress": progress,
    "./inputs": { Amounts: part, Needs: part },
    "./ui": { Choice: part, Icon: part, Logo: part, ProjectLine: part, useHeading: () => null, useStarting: () => starting },
  };
  const real = createRequire(import.meta.url);
  const exports = {};
  new Function("require", "exports", outputText)((name: string) => parts[name] ?? real(name), exports);
  return exports as T;
}
const { SetupView } = viewOf<{ SetupView: (props: object) => ReactNode }>("setup");
const { ProgressView } = viewOf<{ ProgressView: (props: object) => ReactNode }>("progress");

type Props = { children?: ReactNode; className?: string; [name: string]: unknown };
/** What is on the page now: its start button, and how the amounts are changed. */
function look(flow: ReturnType<typeof createFlow>) {
  const { setup, starting, unsure } = at(flow, "setup");
  let view: ReactNode;
  const props = { setup, starting, unsure, onEdit: flow.edit, onStart: flow.startRun };
  const html = renderToStaticMarkup(createElement(() => (view = SetupView(props))));
  const all: ReactElement<Props>[] = [];
  (function open(node: ReactNode) {
    if (Array.isArray(node)) return node.forEach(open);
    if (!isValidElement<Props>(node)) return;
    all.push(node);
    open(node.props.children);
  })(view);
  const button = all.find((e) => e.props.className === "primary")!;
  const amounts = all.find((e) => "onReset" in e.props)!.props as unknown as {
    size: Size;
    onChange: (metric: "storage_gb", value: number) => void;
    onReset: () => void;
  };
  const click = button.props.onClick as (event: { detail: number }) => void;
  return { html, amounts, key: button.key, label: [button.props.children].flat()[0], click };
}
/** A press the way a browser does it. Going down leaves the box, which can change the page. The click
 *  comes only when the button that it went down on is still there. `detail` counts quick clicks. */
async function press(flow: ReturnType<typeof createFlow>, leave = () => {}, detail = 1) {
  const down = look(flow);
  leave();
  const up = look(flow);
  if (up.key === down.key) up.click({ detail });
  await settle();
  return down.label;
}

test("a press on a start to repeat never begins another, whatever leaving a box changes", async () => {
  const { startRun, starts } = answering(lost(), lost(), lost(), lost(), "r1");
  const { flow } = world({ startRun }, [run({ status: "done", report })]);
  await flow.readProject("words");
  const label = () => look(flow).label;
  const store = (value: number) => () => look(flow).amounts.onChange("storage_gb", value);
  const reset = () => look(flow).amounts.onReset();
  const guess = look(flow).amounts.size.usage.storage_gb.value;

  // Before anything is in doubt, one press still both leaves the box and starts, with what was typed.
  assert.match(String(await press(flow, store(guess + 1))), /^Compare /);
  assert.equal(JSON.parse(starts[0].body).size.usage.storage_gb.value, guess + 1);
  assert.equal(label(), "Try that start again");

  // Another amount: that press does nothing, nor does the rest of a double click, but the next one starts.
  assert.equal(await press(flow, store(guess + 2)), "Try that start again");
  assert.equal(label(), "Start another run");
  await press(flow, undefined, 2);
  assert.equal(starts.length, 1);
  await press(flow);
  assert.equal(starts.length, 2);
  assert.notEqual(starts[1].key, starts[0].key);

  // From one start to repeat to another, and each way between those and a new one.
  assert.equal(await press(flow, store(guess + 1)), "Try that start again");
  assert.deepEqual([starts.length, label()], [2, "Try that start again"]);
  reset();
  assert.equal(await press(flow, store(guess + 2)), "Start another run");
  assert.deepEqual([starts.length, label()], [2, "Try that start again"]);
  await press(flow);
  assert.deepEqual(starts[2], starts[1]);

  // The guess itself is in doubt. The same number typed is exact, so it is another start, until a reset.
  reset();
  await press(flow);
  assert.equal(starts.length, 4);
  assert.equal(await press(flow, store(guess)), "Try that start again");
  assert.deepEqual([starts.length, label()], [4, "Start another run"]);
  assert.equal(await press(flow, reset), "Start another run");
  assert.deepEqual([starts.length, label()], [4, "Try that start again"]);

  const { html } = look(flow);
  for (const { key } of starts) assert.ok(!html.includes(key));
  await press(flow, () => {}, 0); // by keyboard
  assert.deepEqual(starts[4], starts[3]);
  at(flow, "report");
});

test("a press that was taken before a box was left does only what its button said", async () => {
  const { startRun, starts } = answering(lost(), lost());
  const { flow } = world({ startRun });
  await flow.readProject("words");
  const first = look(flow).amounts.size.usage.storage_gb.value;
  const store = (value: number) => look(flow).amounts.onChange("storage_gb", value);
  const late = async (before: number, after: number) => {
    store(before);
    const { click } = look(flow); // held on to, as if the page had not been drawn again yet
    store(after);
    click({ detail: 1 });
    await settle();
  };
  store(first);
  await press(flow);
  store(first + 1);
  await press(flow);
  await late(first, first + 2); // a repeat, to a new start
  await late(first, first + 1); // to another repeat
  await late(first + 2, first); // a new start, to a repeat
  assert.deepEqual([starts.length, at(flow, "setup").starting], [2, false]);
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

/** A run that ended when a paid request may or may not have gone out, as the API will say it. */
const maybeCharged = (change: object = { reconciliation_estimate_usd: 0.03 }) => run({
  status: "failed",
  error: MAYBE_CHARGED,
  cost_usd: 0.12,
  events: [{ seq: 1, at: "2026-12-22T00:00:00Z", step: "first_tool", message: "Tidepool: reading its pages", product_id: "tidepool", cost_usd: 0.12 }],
  ...change,
});
const shown = (flow: Flow) => renderToStaticMarkup(createElement(() => ProgressView({ flow })));

test("a run that may have been charged ends for good, whichever way it is reached", async () => {
  let reads = 0;
  let starts = 0;
  const counted = (...polls: (Run | Error)[]) => world({
    startRun: async () => (starts++, run()),
    getRun: async () => {
      reads++;
      const next = polls.shift() ?? problem(404, "asked again");
      if (next instanceof Error) throw next;
      return next;
    },
  }).flow;

  const pressed = counted(run(), lost(), maybeCharged()); // with the connection lost on the way
  await pressed.readProject("words");
  await pressed.startRun();
  assert.deepEqual([starts, reads], [1, 3]);
  const linked = counted(maybeCharged(), maybeCharged());
  await linked.resume("r1");
  await linked.resume("r1");
  await settle();
  assert.deepEqual([starts, reads], [1, 5]); // each time one read and no more
  for (const flow of [pressed, linked]) {
    const now = at(flow, "running");
    assert.equal(busy(now), false); // so another project can be read, which starts like any other
    const html = shown(now);
    assert.equal(html.split("Research stopped. A charge may have occurred. No retry was sent.").length, 2);
    assert.match(html, /role="alert"[^>]*><p>Research stopped\./);
    assert.doesNotMatch(html, /<button|<a |role="status"|Not checked yet|in progress/);
    assert.match(html, /\$0\.12 of \$0\.50/); // without the estimate
    assert.match(html, /Possible charge, estimated<\/span><strong>\$0\.03</);
    assert.match(html, /What happened.*Tidepool: reading its pages/);
  }

  // An answer that was asked for before, and comes after it, changes nothing.
  const late: ((run: Run) => void)[] = [];
  const { flow } = world({ getRun: () => new Promise((done) => late.push(done)) });
  const both = [flow.resume("r1"), flow.resume("r1")];
  late[1](maybeCharged());
  await settle();
  const ended = flow.get();
  late[0](run());
  await Promise.all(both);
  assert.equal(flow.get(), ended);
  assert.equal(late.length, 2);
  flow.reset();
  assert.deepEqual(flow.get(), { step: "start" });
});

test("a possible charge that is not known is never zero, and other endings stay as they were", () => {
  const html = (run: Run) => shown({ step: "running", runId: "r1", run, offline: false });
  const amount = (value?: unknown) =>
    html(maybeCharged({ reconciliation_estimate_usd: value })).match(/estimated<\/span><strong>([^<]*)/)?.[1];
  assert.deepEqual([0, 0.0004, 0.03, 1.5].map(amount), ["$0.00", "under $0.01", "$0.03", "$1.50"]);
  assert.deepEqual([undefined, null, -1, NaN, Infinity, "0.03"].map(amount), Array(6).fill("Unknown"));
  // Nor does a later look at it that fails add one.
  for (const later of [{ offline: true }, { offline: false, error: "That run could not be found.", gone: true }]) {
    const still = shown({ step: "running", runId: "r1", run: maybeCharged(), ...later });
    assert.match(still, /Research stopped\. A charge may have occurred\. No retry was sent\./);
    assert.doesNotMatch(still, /<button|<a |<input/);
  }
  // The amount alone is enough, in case the words ever differ.
  assert.doesNotMatch(html(maybeCharged({ error: null, reconciliation_estimate_usd: 0 })), /<button/);

  for (const change of [{ reconciliation_estimate_usd: null }, { reconciliation_estimate_usd: -1 }, {}]) {
    const failed = html(run({ status: "failed", error: "No tools.", ...change }));
    assert.match(failed, /<p>No tools\.<\/p>.*Set up a new run<\/button>/);
    assert.doesNotMatch(failed, /Possible charge/);
  }
  const amounts = { reconciliation_estimate_usd: 0.03 };
  assert.match(html({ ...run({ status: "stopped_at_limit" }), ...amounts }), /Set up a new run<\/button>/);
  const going = html({ ...run(), ...amounts });
  assert.match(going, /Copy link<\/button>/);
  assert.doesNotMatch(going, /Possible charge/);
});

test("the first tool's cost is not told when the run may have been charged for that very tool", () => {
  const event = (seq: number, step: Run["events"][number]["step"], message: string, cost_usd: number) =>
    ({ seq, at: "2026-12-22T00:00:00Z", step, message, product_id: "tidepool", cost_usd });
  const html = (run: Run) => shown({ step: "running", runId: "r1", run, offline: false });
  // Both are said before anything is paid for.
  const events = [
    event(1, "first_tool", "Tidepool: reading its pages", 0),
    event(2, "first_tool", "Tidepool: Too long to read", 0),
  ];
  const cut = html(maybeCharged({ events, reconciliation_estimate_usd: 0.03 }));
  assert.doesNotMatch(cut, /The first tool cost/);
  assert.match(cut, /Possible charge, estimated<\/span><strong>\$0\.03</);
  assert.equal(cut.split("<li><span>Tidepool: ").length, 3); // what each step said stays

  // Once the run went on to the other tools, that cost is known. Other endings tell it as before.
  const further = [...events, event(3, "first_tool", "Tidepool: checked", 0.02), event(4, "other_tools", "Quarry DB: reading its pages", 0.02)];
  assert.match(html(maybeCharged({ events: further })), /The first tool cost \$0\.02 to check/);
  for (const status of ["failed", "stopped_at_limit", "running"] as const)
    assert.match(html(run({ status, events })), /The first tool cost \$0\.00 to check/, status);
});

test("a run that may have been charged names no winner, and claims nothing about what is not on record", () => {
  // As the workflow says them. The last three steps can name who is ahead, or a price.
  const all = ([
    ["first_tool", "Tidepool: found proof for 3 of 4 missing facts", 0.02],
    ["other_tools", "Quarry DB: reading its pages for 2 missing facts", 0.04],
    ["rechecking", "Prices checked again: Harbor Postgres and Juniper Postgres", 0.05],
    ["deciding", report.decision.summary, 0.06],
    ["explaining", "No written explanation, the AI could not be used. The decision stands", 0.07],
  ] as const).map(([step, message, cost_usd], i) =>
    ({ seq: i + 1, at: "2026-12-22T00:00:00Z", step, message, product_id: null, cost_usd }));
  assert.match(report.decision.summary, /^Harbor 1 GB costs the least.*\$20\.35 a month/);
  const html = (run: Run) => shown({ step: "running", runId: "r1", run, offline: false });

  for (const [i, { step }] of all.entries()) {
    const events = all.slice(0, i + 1);
    const cut = html(maybeCharged({ events, reconciliation_estimate_usd: 0.03 }));
    assert.match(cut, /This run made no final report/, step);
    assert.doesNotMatch(cut, /Harbor|Juniper|20\.35|Pick the winner|No tool was picked|decision stands|not started|stopped here/, step);
    // Only what a later step proves is done. Of the rest it says what is on record, and no more.
    const said = [...cut.matchAll(/<li class="(\w+)">.*?<\/li>/g)].map(([, state]) => state);
    assert.deepEqual(said, all.map((_, at) => (at < i ? "done" : at === i ? "last" : "unrecorded")), step);
    assert.equal(cut.split("Last step on record").length, 2);
    assert.equal(cut.split("Nothing on record").length, all.length - i);
    // What was spent and the estimate stay.
    assert.match(cut, /\$0\.12 of \$0\.50/);
    assert.match(cut, /Possible charge, estimated<\/span><strong>\$0\.03</);
    assert.equal(/The first tool cost \$0\.02 to check/.test(cut), i > 0);
    assert.match(cut, /Tidepool: found proof for 3 of 4/); // a fact about a tool is no result

    // Any other ending tells it all, as before.
    const failed = html(run({ status: "failed", error: "No tools.", events }));
    for (const { message } of events) assert.ok(failed.includes(message));
    assert.match(failed, /No tool was picked.*Pick the winner by rule/);
    assert.match(failed, /, stopped here/);
  }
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
      assert.deepEqual(seen.map((r) => [r?.id, r?.cost_usd]), [[undefined, undefined], ["mine", 0.01]]);
      assert.deepEqual([...new Set(steps)], ["reading", "setup", "running", "report"]);
      assert.deepEqual([at(flow, "report").runId, at(flow, "report").report], ["mine", report]);
    }
  } finally {
    globalThis.fetch = real;
  }
});

const settle = () => new Promise((done) => setImmediate(done));
const MINUTE = 60_000;
/** Nothing runs that could answer, as the Worker says it. The API's own 503 has no such word. */
const asleep = () => Object.assign(problem(503, "The service has no time left. Try again later."), { capacity: true });

// --- How a run is followed. Time is made up too, and passes at once.

/** Runs what waits, in its order, up to a moment. */
function timeline() {
  let now = 0;
  const naps = new Set<{ at: number; done: () => void }>();
  const sleep = (ms: number, signal: AbortSignal) => new Promise<void>((done) => {
    const nap = { at: now + ms, done: () => (naps.delete(nap), done()) };
    naps.add(nap);
    if (signal.aborted) nap.done();
    else signal.addEventListener("abort", nap.done, { once: true });
  });
  async function until(end: number) {
    for (;;) {
      await settle();
      const [next] = [...naps].sort((a, b) => a.at - b.at);
      if (!next || next.at > end) return void (now = end);
      now = Math.max(now, next.at);
      next.done();
    }
  }
  return { now: () => now, sleep, until, naps };
}
type Extra = { revision?: unknown; remaining_ms?: unknown };
/** One run that is followed. `answer` is what each read gets, and `reads` when each began. */
function following(answer: (at: number) => Run | Error | Promise<Run>, watch?: Watch) {
  const time = timeline();
  const reads: number[] = [];
  let open = 0;
  const { startRun, starts } = answering();
  const api: FlowApi = {
    getProject: async () => report.project,
    createProject: async () => report.project,
    getSizes: async () => report.sizes,
    getCategories: async () => ["database"],
    getProducts: async () => report.products,
    getReport: async () => report,
    startRun,
    getRun: async () => {
      reads.push(time.now());
      open += 1;
      assert.equal(open, 1, "two reads at once");
      try {
        const next = await answer(time.now());
        if (next instanceof Error) throw next;
        return next;
      } finally {
        open -= 1;
      }
    },
    ...(watch && { watch }),
  };
  const flow = createFlow(api, time.sleep, time.now);
  return { flow, reads, time, starts };
}
const told = (extra: Extra, change: Partial<Run> = {}): Run => ({ ...run(change), ...extra });
const MANY = 200_000;

test("two tabs on a running comparison stay within the API's calls of a minute", async () => {
  let calls = 0;
  for (const tab of [following(() => run()), following(() => run())]) {
    void tab.flow.resume("r1");
    await tab.time.until(59_999);
    calls += tab.reads.length;
    tab.flow.reset();
  }
  assert.ok(calls < 120, `${calls} calls in a minute`);
});

test("a run is read every two seconds until it must have ended, then once more, and by hand after that", async () => {
  for (const [last, says] of [
    [told({ remaining_ms: 60_000 }), /should have ended by now, but we have not heard/],
    [lost(), /should have ended by now, but we could not reach/],
    [problem(404, "Missing"), /could not be found/],
  ] as const) {
    // It had 10 seconds left, and no later answer gives it more.
    const { flow, reads, time, starts } = following((at) => (at >= 10_000 ? last : told({ remaining_ms: at ? 60_000 : 10_000 })));
    void flow.resume("r1");
    await time.until(MANY);
    assert.deepEqual(reads, [0, 2000, 4000, 6000, 8000, 10_000]);
    assert.match(at(flow, "running").error!, says);
    assert.equal(at(flow, "running").run?.status, "running"); // what was last known stays, and it is not called failed
    if (at(flow, "running").gone) {
      assert.match(shown(flow.get()), /We can’t find this run.*Set up a new run<\/button>/);
      assert.doesNotMatch(shown(flow.get()), /Check again/);
    } else assert.match(shown(flow.get()), /We couldn’t open this run.*Checking again only looks up this run.*Check again<\/button>/);
    for (let press = 1; press <= 3; press++) {
      void flow.resume("r1");
      await time.until(MANY * (press + 1));
      assert.equal(reads.length, 6 + press);
    }
    assert.deepEqual([time.naps.size, starts.length], [0, 0]);
  }
  // The last read can find how it ended. That is said as ever, and nothing is offered after a possible charge.
  for (const [end, step] of [[run({ status: "done", report }), "report"], [maybeCharged(), "running"]] as const) {
    const { flow, reads, time } = following((at) => (at >= 5000 ? end : told({ remaining_ms: 5000 - at })));
    void flow.resume("r1");
    await time.until(MANY);
    assert.deepEqual([reads, flow.get().step], [[0, 2000, 4000, 5000], step]);
    if (step === "running") assert.doesNotMatch(shown(flow.get()), /<button/);
  }
});

test("without a time that makes sense a run is followed for an hour, whatever is pressed or lost on the way", async () => {
  const HOUR = 60 * MINUTE;
  for (const remaining_ms of [undefined, null, -1, NaN, Infinity, "5000", HOUR + 1]) {
    const { flow, reads, time } = following((at) => (at < HOUR - 10_000 ? lost() : told({ remaining_ms })));
    void flow.resume("r1");
    await time.until(HOUR - 20_000);
    assert.deepEqual(reads.slice(0, 5), [0, 2000, 6000, 14_000, 22_000]); // slower each time, to 8 seconds
    void flow.resume("r1"); // by hand: at once, and from then as before
    await time.until(HOUR - 1);
    assert.ok(reads.includes(HOUR - 20_000) && !at(flow, "running").error);
    await time.until(2 * HOUR);
    assert.equal(reads.at(-1), HOUR);
    assert.match(at(flow, "running").error!, /should have ended/);
  }
});

test("while the server is out of reach a press reads at once, and only when nothing is being read", async () => {
  const slow = Promise.withResolvers<Run>();
  const answers = [told({ revision: 1 }, { cost_usd: 0.02 }), lost(), lost(), slow.promise];
  const { flow, reads, time, starts } = following(() => answers.shift()!);
  void flow.resume("r1");
  await time.until(5000);
  assert.deepEqual(reads, [0, 2000, 4000]);
  const offline = () => {
    const now = at(flow, "running");
    assert.deepEqual([now.offline, now.run?.cost_usd], [true, 0.02]); // what was known stays
    assert.match(shown(now), /We lost touch.*Checking again only looks up this run\.<\/p><button type="button">Check again/);
  };
  offline();
  for (let press = 0; press < 5; press++) void flow.resume("r1");
  await time.until(40_000);
  assert.deepEqual(reads, [0, 2000, 4000, 5000]);
  offline(); // still, as there is no answer yet
  slow.resolve(run({ status: "done", report }));
  await time.until(MANY);
  assert.deepEqual([flow.get().step, reads.length, starts.length, time.naps.size], ["report", 4, 0, 0]);
  // It is slower each time, up to 8 seconds, and an answer ends that.
  const all = [run(), ...Array.from({ length: 5 }, lost), run(), lost(), run(), run({ status: "done", report })];
  const again = following(() => all.shift()!);
  void again.flow.resume("r1");
  await again.time.until(MANY);
  assert.deepEqual(again.reads.map((at, n, all) => at - (all[n - 1] ?? 0)), [0, 2000, 2000, 4000, 8000, 8000, 8000, 2000, 2000, 2000]);
  // Also before anything was read of it.
  assert.match(shown({ step: "running", runId: "r1", offline: true }), /Copy link<\/button>.*Check again<\/button>/);
});

test("an answer from before the one that is shown takes nothing back, and no ended run goes on", async () => {
  // Nobody can tell that an answer without a good number is newer, and it does not reset what is known.
  for (const revision of [undefined, null, -5, 4.5, NaN, "9"]) {
    let next = told({ revision: 1 }, { cost_usd: 0.01 });
    const { flow, reads, time } = following(() => next);
    const cost = async (extra: Extra, cost_usd: number) => {
      next = told(extra, { cost_usd });
      const count = reads.length;
      await time.until(time.now() + 2000);
      assert.equal(reads.length, count + 1);
      return at(flow, "running").run?.cost_usd;
    };
    void flow.resume("r1");
    await settle();
    assert.equal(await cost({ revision }, 0.02), 0.01);
    assert.equal(await cost({ revision: 4 }, 0.04), 0.04);
    assert.equal(await cost({ revision }, 0.05), 0.04);
    assert.equal(await cost({ revision: 3 }, 0.03), 0.04);
    next = told({ revision: 3 }, { cost_usd: 0.03 });
    void flow.resume("r1"); // a press
    await settle();
    assert.equal(at(flow, "running").run?.cost_usd, 0.04);
    void flow.resume("r1"); // and another
    assert.equal(await cost({ revision }, 0.05), 0.04);
    flow.reset(); // Back, and then to the same run: nothing is on the page to keep, and the old is not shown
    next = told({ revision: 3 }, { cost_usd: 0.03 });
    void flow.resume("r1");
    await settle();
    assert.equal(at(flow, "running").run, undefined);
    assert.equal(await cost({ revision: 4 }, 0.04), 0.04);
    next = told({ revision }, { status: "failed", cost_usd: 0.06 }); // an end is always newer than what goes on
    await time.until(time.now() + MANY);
    assert.deepEqual([at(flow, "running").run?.cost_usd, time.naps.size], [0.06, 0]);
    next = told({ revision: 3 }, { status: "failed", cost_usd: 0.03 }); // but not than a later end
    await flow.resume("r1");
    assert.equal(at(flow, "running").run?.cost_usd, 0.06);
  }

  // Also when its number makes no sense: nothing comes after an end, so waiting would be for nothing.
  const odd = [told({ revision: 4 }), told({ revision: 3 }, { status: "failed" })];
  const { flow, reads, time } = following(() => odd.shift()!);
  void flow.resume("r1");
  await time.until(MANY);
  assert.deepEqual([at(flow, "running").run?.status, reads], ["failed", [0, 2000]]);

  for (const end of [maybeCharged(), run({ status: "stopped_at_limit" })])
    for (const extra of [{}, { revision: 1 }]) {
      const late = [end, told(extra)];
      const { flow, reads, time } = following(() => late.shift()!);
      void flow.resume("r1");
      await time.until(MANY);
      const before = JSON.stringify(flow.get());
      await flow.resume("r1"); // a press
      await time.until(2 * MANY);
      assert.deepEqual([JSON.stringify(flow.get()), reads.length], [before, 2]);
    }
});

test("a read without an answer ends, and the time that the service takes to start does not count", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const limits: { ms: number; end: AbortController }[] = [];
  t.mock.method(AbortSignal, "timeout", (ms: number) => {
    const end = new AbortController();
    limits.push({ ms, end });
    return end.signal;
  });
  let asleep = true;
  t.mock.method(globalThis, "fetch", (_: unknown, init: RequestInit) => {
    if (asleep) return Promise.resolve(isBeingStarted());
    return new Promise((_, no) => init.signal!.addEventListener("abort", () => no(init.signal!.reason), { once: true }));
  });
  const time = timeline();
  const flow = createFlow(apiModule, time.sleep, time.now);
  void flow.resume("r1");
  await settle();
  asleep = false;
  t.mock.timers.tick(5000);
  await settle();
  assert.deepEqual([limits.map((l) => l.ms), at(flow, "running").offline], [[30_000, 30_000], false]);
  limits[0].end.abort(new DOMException("No answer", "TimeoutError")); // the one before the wait ends nothing
  await settle();
  assert.equal(at(flow, "running").offline, false);
  limits[1].end.abort(new DOMException("No answer", "TimeoutError"));
  await settle();
  assert.equal(at(flow, "running").offline, true);
  await time.until(2000);
  assert.equal(limits.length, 3);
  flow.reset(); // whoever leaves ends the read
  await time.until(MANY);
  assert.deepEqual([limits.length, time.naps.size], [3, 0]);
});

/** A made-up source of news for one run. It proves nothing about who may see it: that takes the API. */
function source() {
  const links: { tell: Parameters<Watch>[1]; signal: AbortSignal; end: () => void; fail: () => void }[] = [];
  const watch: Watch = (_, tell, signal) => new Promise((end, no) => links.push({ tell, signal, end, fail: () => no(new Error("quota")) }));
  const news = (revision: unknown, more: object = {}) => links.at(-1)!.tell({ run: "r1", revision, ...more } as Notice);
  return { watch, links, news, open: () => links.filter((l) => !l.signal.aborted).length };
}

test("nothing on the page connects a source of news", () => {
  assert.ok(!("watch" in apiModule));
  const page = readFileSync(new URL("./app/page.tsx", import.meta.url), "utf8");
  assert.match(page, /createFlow\(api\)/);
  assert.doesNotMatch(page, /watch|@\/live/);
});

test("news of a run only says when to read it, and never more often than every two seconds", async () => {
  let revision = 1;
  const { watch, links, news, open } = source();
  const { flow, reads, time, starts } = following(() => told({ revision }, { cost_usd: revision / 100 }), watch);
  const since = async (end: number) => {
    const count = reads.length;
    await time.until(end);
    return reads.slice(count);
  };
  void flow.resume("r1");
  assert.equal(links.length, 1); // before the first read
  await since(500);
  links[0].tell("up");
  assert.deepEqual(await since(11_999), [2000]); // what changed before it was up
  assert.deepEqual(await since(21_999), [12_000]); // 10 seconds of silence
  assert.deepEqual(await since(26_000), [22_000]);

  for (const old of [0, 1, -1, 1.5, NaN, "9", null, undefined]) news(old);
  links[0].tell({ run: "another", revision: 99 });
  assert.deepEqual(await since(27_000), []);
  revision = 2;
  news(2, { status: "failed", stage: "explaining", completed: 9 }); // the rest is not looked at
  news(2);
  assert.deepEqual(await since(28_000), [27_000]);
  assert.deepEqual([at(flow, "running").run?.status, at(flow, "running").run?.cost_usd], ["running", 0.02]);
  for (; revision < 12; news(revision)) revision += 1; // many at once, and some are lost
  assert.deepEqual(await since(29_500), [29_000]);
  news(++revision);
  news(++revision);
  assert.deepEqual(await since(33_000), [31_000]);

  // The news is ahead of what the API says, so it is asked every two seconds until that has caught up.
  news(revision + 1);
  assert.deepEqual(await since(40_000), [33_000, 35_000, 37_000, 39_000]);
  revision += 1;
  assert.deepEqual(await since(50_000), [41_000]);
  // It went down, and is up again.
  links[0].tell("down");
  assert.deepEqual(await since(55_000), [50_000, 52_000, 54_000]);
  links[0].tell("up");
  assert.deepEqual(await since(65_000), [56_000]);
  assert.deepEqual([open(), links.length, starts.length], [1, 1, 0]);
  flow.reset();
  assert.equal(open(), 0); // nobody listens after that
  news(999);
  links[0].tell("up");
  assert.deepEqual(await since(MANY), []);
  assert.deepEqual([flow.get(), time.naps.size], [{ step: "start" }, 0]);
});

test("a source that fails in any way leaves the page asking every two seconds, and is let go", async () => {
  const second = Array.from({ length: 16 }, (_, n) => n * 2000);
  const never = source();
  const down = source();
  const failed = source();
  const cases: [string, Watch, () => void, () => number][] = [
    ["no answer", never.watch, () => {}, never.open],
    ["it throws at once", () => { throw new Error("no"); }, () => {}, () => 0],
    ["it says no", async () => { throw new Error("quota"); }, () => {}, () => 0],
    ["it ends", async () => {}, () => {}, () => 0],
    ["down for good", down.watch, () => (down.links[0].tell("up"), down.links[0].tell("down")), down.open],
    ["it fails later", failed.watch, () => (failed.links[0].tell("up"), failed.links[0].fail()), failed.open],
  ];
  for (const [why, watch, then, open] of cases) {
    const { flow, reads, time } = following(() => told({ revision: 1 }), watch);
    void flow.resume("r1");
    await settle();
    then();
    await time.until(30_000);
    assert.deepEqual([reads, open()], [second, 0], why);
    flow.reset();
    await settle();
  }
  // Its limit of 10 seconds is its own: a read that hangs does not hold the source, or the other way round.
  for (const isLost of [false, true]) {
    const { watch, links, open } = source();
    const { flow, reads, time } = following(() => new Promise<Run>(() => {}), watch);
    void flow.resume("r1");
    await time.until(3000);
    if (isLost) {
      links[0].tell("up");
      await time.until(20_000);
      links[0].tell("down");
    }
    const from = isLost ? 20_000 : 0;
    await time.until(from + 9999);
    assert.equal(open(), 1);
    await time.until(from + 10_000);
    assert.deepEqual([open(), reads, time.naps.size], [0, [0], 0]);
    links[0].tell("up"); // too late
    await time.until(MANY);
    assert.deepEqual([reads, time.naps.size], [[0], 0]);
    flow.reset();
  }
  // An API that does not number its answers yet cannot be compared with any news.
  const { watch, links } = source();
  const { flow, reads, time } = following(() => run(), watch);
  void flow.resume("r1");
  links[0].tell("up");
  await time.until(30_000);
  assert.deepEqual(reads, second);
  flow.reset();
});

test("the end of a run is found also when its last word is lost, and lets the source go", async () => {
  for (const [end, step] of [[run({ status: "done", report }), "report"], [run({ status: "failed" }), "running"], [maybeCharged(), "running"]] as const)
    for (const isTold of [true, false]) {
      const { watch, links, news, open } = source();
      const { flow, reads, time, starts } = following((at) => ({ ...(at < 5000 ? run() : end), revision: at < 5000 ? 1 : 2 }), watch);
      void flow.resume("r1");
      links[0].tell("up");
      await time.until(5000);
      if (isTold) news(2, { status: "done" });
      await time.until(MANY);
      assert.deepEqual([flow.get().step, reads.at(-1), open()], [step, isTold ? 5000 : 12_000, 0]);
      news(3);
      await time.until(2 * MANY);
      assert.deepEqual([reads.at(-1), time.naps.size, starts.length], [isTold ? 5000 : 12_000, 0, 0]);
    }
  // Without a word, it is still read when it must have ended, and an error after news slows down as ever.
  const { watch, links, news } = source();
  const { flow, reads, time } = following((at) => (at >= 1000 && at < 9000 ? lost() : told({ revision: 1, remaining_ms: 14_500 - at })), watch);
  void flow.resume("r1");
  links[0].tell("up");
  await time.until(1000);
  news(2);
  await time.until(MANY);
  assert.deepEqual(reads, [0, 2000, 4000, 8000, 14_500]);
  assert.match(at(flow, "running").error!, /should have ended/);
});

test("whatever comes at the very moment a run must have ended, it is read once more and all is let go", async () => {
  const left = (ms: number) => told({ revision: 1, remaining_ms: ms });
  type Made = ReturnType<typeof following> & ReturnType<typeof source>;
  const cases: [string, (at: number) => Run | Error | Promise<Run>, number[], (made: Made) => void][] = [
    ["a wait is over", () => left(6000), [0, 2000, 4000, 6000], () => {}],
    ["news", () => left(6000), [0, 2000, 6000], ({ news }) => (news(2), news(3))],
    ["it is up again", () => left(6000), [0, 2000, 6000], ({ links: [link] }) => (link.tell("down"), link.tell("up"))],
    ["it ends", () => left(6000), [0, 2000, 6000], ({ links: [link] }) => link.fail()],
    ["a longer wait is over", (at) => (at ? lost() : left(8000)), [0, 2000, 4000, 8000], () => {}],
    ["a wait would be over later", (at) => (at ? lost() : left(10_000)), [0, 2000, 4000, 8000, 10_000], () => {}],
    // The read before it has no answer until its own time is up.
    ["a read ends", (at) => (at === 2000 ? hang.promise : left(6000)), [0, 2000, 6000], () => hang.reject(lost())],
    ["a press", (at) => (at ? lost() : left(8000)), [0, 2000, 4000, 8000, 8000], ({ flow }) => void flow.resume("r1")],
  ];
  let hang: PromiseWithResolvers<Run>;
  for (const [why, answer, expected, then] of cases)
    for (const isFirst of [true, false]) { // before the page's own timer of that moment, or after it
      hang = Promise.withResolvers();
      const news = source();
      const made = { ...following(answer, news.watch), ...news };
      const { flow, reads, time, links, open, starts } = made;
      const due = expected.at(-1)!;
      const plan = () => void time.sleep(due - time.now(), new AbortController().signal).then(() => then(made));
      if (isFirst) plan();
      void flow.resume("r1");
      if (["news", "it is up again", "it ends"].includes(why)) links[0].tell("up");
      await time.until(due - 1);
      if (!isFirst) plan();
      await time.until(MANY);
      // A press before the last read is that read. After it, it is one more.
      const all = why === "a press" && isFirst ? expected.slice(0, -1) : expected;
      assert.deepEqual([reads, time.naps.size, open(), starts.length], [all, 0, 0, 0], `${why}, ${isFirst}`);
      assert.match(at(flow, "running").error!, /should have ended/, why);
    }
  // Presses while the last read is on its way add none.
  const { flow, reads, time } = following((at) => (at === 6000 ? new Promise<Run>(() => {}) : at ? lost() : left(6000)));
  void flow.resume("r1");
  await time.until(6000);
  for (let press = 0; press < 3; press++) void flow.resume("r1");
  await time.until(MANY);
  assert.deepEqual([reads, time.naps.size], [[0, 2000, 4000, 6000], 0]);
});

test("a press listens first, loses no news, and lets the source go when the run cannot be read", async () => {
  const { watch, links, news, open } = source();
  let next: () => Run | Promise<Run> = () => told({ revision: 1 });
  const { flow, reads, time } = following(() => next(), watch);
  void flow.resume("r1");
  await settle();
  const slow = Promise.withResolvers<Run>();
  next = () => slow.promise;
  void flow.resume("r1");
  assert.deepEqual([links.length, open(), reads.length], [2, 1, 2]);
  links[1].tell("up");
  slow.resolve(told({ revision: 1 }));
  await settle();
  next = () => told({ revision: 1 });
  await time.until(2000);
  assert.deepEqual(reads, [0, 0, 2000]); // it came up after that read began, so it is read once more
  await time.until(10_000);
  assert.equal(reads.length, 3);
  news(1); // known already
  await time.until(10_500);
  assert.equal(reads.length, 3);
  for (const error of [asleep(), problem(404, "gone")]) {
    next = () => { throw error; };
    await flow.resume("r1");
    assert.equal(open(), 0);
  }
  assert.equal(time.naps.size, 0);
  // Nothing is to be heard of a run that ended.
  next = () => run({ status: "failed" });
  void flow.resume("r1");
  await settle();
  const count = links.length;
  await flow.resume("r1");
  assert.deepEqual([links.length, open(), time.naps.size], [count, 0, 0]);
});

/** Back or Forward, as page.tsx does it. `from` is the address of a run that is on the page. */
function go(flow: ReturnType<typeof createFlow>, to: "" | "demo" | "run", from = "") {
  const current = flow.get();
  if (current.step === "running" && busy(current)) flow.leave(from);
  flow.reset();
  if (to === "demo") void flow.openDemo();
  if (to === "run") void flow.resume("r1");
}

test("a run or the demo in the address opens at once, and neither starts research", async () => {
  const runPage = following(() => run({ status: "done", report }));
  const pushed: string[] = [];
  restoreAddress(runPage.flow, { search: "?run=r1", pathname: "/", push: (url) => pushed.push(url) });
  await runPage.time.until(MANY);
  assert.equal(at(runPage.flow, "report").report, report);
  assert.deepEqual([runPage.reads, runPage.starts.length, pushed], [[0], 0, []]);

  let demos = 0;
  const demoPage = world({ getReport: async () => (demos++, report) });
  restoreAddress(demoPage.flow, { search: "?demo=1", pathname: "/", push: (url) => pushed.push(url) });
  await settle();
  assert.equal(at(demoPage.flow, "report").report, report);
  assert.deepEqual([demos, demoPage.sent.length, pushed], [1, 0, []]);

  restoreAddress(demoPage.flow, { search: "?demo=1", pathname: "/", push: (url) => pushed.push(url) });
  await settle();
  assert.deepEqual([demos, demoPage.sent.length, pushed], [1, 0, []]);
  for (const [search, expected] of [["?run=r1", true], ["?setup=p1", true], ["?demo=1", true], ["", false], ["?demo=2", false], ["?run=", false]] as const)
    assert.equal(opensInAddress(search), expected, search);
  assert.equal(currentRoute("?run=r1"), "?run=r1");
  assert.equal(currentRoute("?demo=1"), "?demo=1");
  assert.equal(route({ step: "start" }), "");
});

test("Back while a start is on its way keeps the setup and sends nothing else", async () => {
  let starts = 0;
  const { flow } = world({ startRun: async () => (starts++, new Promise<{ id: string }>(() => {})) });
  await flow.readProject("words");
  void flow.startRun();
  await settle();
  assert.equal(at(flow, "setup").starting, true);
  const pushed: string[] = [];
  restoreAddress(flow, { search: "?run=old", pathname: "/", push: (url) => pushed.push(url) });
  assert.deepEqual([pushed, at(flow, "setup").starting, starts, flow.get().step], [[`/?setup=${report.project.id}`], true, 1, "setup"]);
});

test("what Back or Forward leads to is opened at once, and never starts research", async () => {
  for (const from of ["empty", "a report", "a run"])
    for (const to of ["demo", "run"] as const) {
      const { flow, reads, starts, time } = following(() => (from === "a run" && reads.length === 1 ? run() : run({ status: "done", report })));
      if (from !== "empty") void flow.resume("r0");
      await settle();
      go(flow, to, "?run=r0");
      await time.until(MANY);
      const now = at(flow, "report");
      assert.deepEqual([now.runId, flow.earlier()], [to === "run" ? "r1" : undefined, from === "a run" ? "?run=r0" : ""]);
      assert.deepEqual([reads.length, starts.length], [(from === "empty" ? 0 : 1) + (to === "run" ? 1 : 0), 0], `${from} to ${to}`);
    }
});

test("Back goes straight to the start page, with the draft and a link to a run that goes on", async () => {
  for (const from of ["the demo", "a saved run", "a run that goes on"])
    for (const draft of ["", "A draft"]) {
      const { flow, reads, starts, time } = following(() => (from === "a run that goes on" ? run() : run({ status: "done", report })));
      flow.write(draft);
      go(flow, from === "the demo" ? "demo" : "run");
      await settle();
      const count = reads.length;
      go(flow, "", "?run=r1");
      await time.until(MANY);
      const link = from === "a run that goes on" ? "?run=r1" : "";
      assert.deepEqual([flow.get(), flow.draft(), flow.earlier()], [{ step: "start" }, draft, link], from);
      assert.deepEqual([reads.length, starts.length, time.naps.size], [count, 0, 0], from); // no more looks at that run
    }
  // While the run is read, which then turns out to be gone.
  const slow = Promise.withResolvers<Run>();
  const { flow } = following(() => slow.promise);
  void flow.resume("r1");
  await settle();
  go(flow, "");
  slow.reject(problem(404, "No such run"));
  await settle();
  assert.deepEqual(flow.get(), { step: "start" });
});

test("only a start that the Worker surely did not send on leaves no doubt", async () => {
  for (const [said, refused] of [
    [asleep(), true],
    [problem(503, "No answer"), false], // the API's own, or a proxy's
    [problem(502, "No answer"), false],
    [lost(), false],
  ] as const) {
    const answers = [said, lost(), said];
    const { flow } = world({ startRun: async () => Promise.reject(answers.shift()) });
    await flow.readProject("words");
    const start = async () => {
      await flow.startRun();
      const { unsure, error, starting } = at(flow, "setup");
      return [!!unsure, !!error, starting];
    };
    assert.deepEqual(await start(), [!refused, refused, false]);
    assert.deepEqual(await start(), [true, false, false]); // a lost one
    assert.deepEqual(await start(), [true, refused, false]); // says nothing about the one before
    assert.equal(answers.length, 0);
  }
});

test("a press to check a run is its one next check, and what that says counts", async () => {
  type Made = ReturnType<typeof following>["flow"];
  const steps: [string, Run | Error, (flow: Made) => void, number][] = [
    ["it still runs", run({ cost_usd: 0.2 }), (flow) => assert.equal(at(flow, "running").run!.cost_usd, 0.2), 1],
    ["it is done", run({ status: "done", report }), (flow) => assert.equal(at(flow, "report").runId, "r1"), 0],
    ["it failed", run({ status: "failed" }), (flow) => assert.equal(at(flow, "running").run!.status, "failed"), 0],
    ["its report is missing", run({ status: "done" }), (flow) => assert.match(at(flow, "running").error!, /missing/), 0],
    ["it is gone", problem(404, "No such run"), (flow) => assert.match(at(flow, "running").error!, /could not be found/), 0],
  ];
  for (const first of ["not read yet", "read", "read, then offline"])
    for (const [what, news, check, more] of steps) {
      const why = `${first}, ${what}`;
      const early = Promise.withResolvers<Run>();
      const slow = Promise.withResolvers<Run>();
      const answers: (Run | Error | Promise<Run>)[] =
        first === "not read yet" ? [] : first === "read" ? [run()] : [run(), lost()];
      let reads = 0;
      const time = timeline();
      const getRun = async () => {
        reads += 1;
        const next = await (answers.shift() ?? run());
        if (next instanceof Error) throw next;
        return next;
      };
      const flow = createFlow({ ...apiModule, getRun }, time.sleep, time.now);
      if (first === "not read yet") answers.push(early.promise);
      void flow.resume("r1");
      await time.until(first === "read, then offline" ? 2000 : 0);
      assert.equal(at(flow, "running").offline, first === "read, then offline");
      answers.push(slow.promise);
      const count = reads;
      void flow.resume("r1");
      early.resolve(run({ cost_usd: 0.4 })); // too late to count
      await time.until(time.now() + MINUTE);
      assert.equal(reads, count + 1, why);
      assert.notEqual(at(flow, "running").run?.cost_usd, 0.4);
      if (news instanceof Error) slow.reject(news);
      else slow.resolve(news);
      await settle();
      check(flow);
      if (flow.get().step === "running") assert.equal(at(flow, "running").offline, false);
      for (let n = 1; n < 4; n++) {
        await time.until(time.now() + 2000);
        assert.equal(reads, count + 1 + n * more, why); // one loop, or none
      }
    }
});

test("a run that is followed when capacity ends says so and is asked about no more. Any other trouble passes", async () => {
  const answers = [run({ cost_usd: 0.2 }), asleep(), asleep(), run({ status: "done", report })];
  const { flow, reads, time, starts } = following(() => answers.shift()!);
  void flow.resume("r1");
  await time.until(MANY);
  const isSaid = () => {
    const now = at(flow, "running");
    assert.deepEqual([now.error, now.offline, now.gone, now.run?.cost_usd], ["The service has no time left. Try again later.", false, false, 0.2]);
    assert.match(shown(now), /no time left\. Try again later\. Checking again only looks up this run\..*Check again<\/button>/);
  };
  isSaid();
  assert.deepEqual([reads, time.naps.size], [[0, 2000], 0]);
  void flow.resume("r1"); // a press asks once
  await time.until(2 * MANY);
  isSaid();
  assert.equal(reads.length, 3);
  void flow.resume("r1");
  await settle();
  assert.deepEqual([at(flow, "report").runId, starts.length], ["r1", 0]);

  for (const trouble of [problem(503, "Too many people are asking"), problem(502, "No answer"), problem(429, "Too many"), lost()]) {
    const answers = [run(), trouble, trouble, run({ status: "done", report })];
    const { flow, time } = following(() => answers.shift()!);
    void flow.resume("r1");
    await time.until(4000);
    assert.equal(at(flow, "running").offline, true);
    await time.until(MANY);
    at(flow, "report");
  }

  // A start is asked for once, also when there is no capacity for it. So is anything else.
  const calls = { start: 0, project: 0, demo: 0 };
  const other = world({
    startRun: async () => (calls.start++, Promise.reject(asleep())),
    getReport: async () => (calls.demo++, Promise.reject(asleep())),
  });
  await other.flow.readProject("words");
  await other.flow.startRun();
  assert.deepEqual([at(other.flow, "setup").starting, at(other.flow, "setup").error], [false, "The run did not start. The service has no time left. Try again later."]);
  other.flow.reset();
  await other.flow.openDemo();
  assert.match(at(other.flow, "start").openError!, /demo did not open\. The service has no time left/);
  const closed = world({ createProject: async () => (calls.project++, Promise.reject(asleep())) });
  await closed.flow.readProject("words");
  assert.match(at(closed.flow, "start").error!, /no time left/);
  assert.deepEqual([calls, other.pauses, closed.pauses], [{ start: 1, project: 1, demo: 1 }, [], []]);
});

test("a start in doubt is never sent again by itself, and goes with its setup", async () => {
  const { startRun, starts } = answering(lost(), lost(), lost());
  const time = timeline();
  const flow = createFlow({
    ...apiModule, startRun,
    createProject: async () => structuredClone(report.project),
    getSizes: async () => structuredClone(report.sizes),
    getCategories: async () => ["database"],
    getProducts: async () => report.products,
  }, time.sleep, time.now);
  await flow.readProject("An app");
  await flow.startRun();
  await time.until(60 * MINUTE);
  assert.deepEqual([starts.length, time.naps.size, at(flow, "setup").unsure], [1, 0, true]);
  await flow.startRun();
  assert.deepEqual(starts[1], starts[0]);

  flow.reset();
  await flow.startRun();
  await flow.readProject("An app"); // the same project, and the same inputs
  assert.deepEqual([startToRepeat(at(flow, "setup").setup), !!at(flow, "setup").unsure, starts.length], [undefined, false, 2]);
  await flow.startRun();
  assert.notEqual(starts[2].key, starts[0].key);

  // The answer to a start that was left is thrown away, and followed by nobody.
  const late = Promise.withResolvers<Run>();
  const { flow: left } = world({ startRun: () => late.promise });
  await left.readProject("words");
  void left.startRun();
  left.reset();
  late.resolve(run());
  await settle();
  assert.deepEqual(left.get(), { step: "start" });
});

test("the key goes out with a start and nothing else, and an answer without a run is no answer", async () => {
  const real = globalThis.fetch;
  const key = "0b0e7a52-6f0f-4c55-9d53-2f6a8f1f7a11";
  const seen: [string, string | null, string][] = [];
  let answer = () => Response.json({ id: "r9" }, { status: 202 });
  globalThis.fetch = async (url, init) => {
    seen.push([String(url), new Headers(init?.headers).get("idempotency-key"), String(init?.body)]);
    return answer();
  };
  try {
    const request = { project_id: "p1" } as StartRequest;
    const { inputs } = report.decision;
    assert.deepEqual(await startRun(request, key), { id: "r9" });
    await Promise.all([getRun("r9"), decide("r9", inputs), getHints("r9", inputs, report.sizes, 0), createProject({ kind: "site", text: "x" })]);
    assert.deepEqual(seen[0], ["/api/runs", key, '{"project_id":"p1"}']); // the key is in no body or address
    assert.deepEqual(seen.slice(1).map(([, sent]) => sent), [null, null, null, null]);
    assert.doesNotMatch(JSON.stringify(seen.slice(1)), new RegExp(key));
    for (const body of ["{}", "null", '{"id":null}', '{"id":7}', '{"id":""}', '{"id":"a/b"}', "<p>", ""]) {
      answer = () => new Response(body, { status: 200 });
      const error: { status?: number } = await startRun(request, key).then(() => assert.fail(body), (e) => e);
      assert.equal(error.status, undefined, body); // so the flow takes it as no clear answer
    }
  } finally {
    globalThis.fetch = real;
  }
});

test("only the Worker's own word means that there is no capacity", async (t) => {
  for (const [headers, capacity] of [[{ "x-no-capacity": "1" }, true], [{ "retry-after": "30" }, false]] as const) {
    const fetch = t.mock.method(globalThis, "fetch", async () => Response.json({ detail: "Not now" }, { status: 503, headers }));
    for (const call of [() => getRun("r1"), () => getCategories()]) await assert.rejects(call, { status: 503, capacity });
    assert.equal(fetch.mock.callCount(), 2); // busy, or anything else, is not asked again by itself
    assert.equal(isStarting(), false);
    fetch.mock.restore();
  }
});

test("a busy service is not asked again by itself, even after a while", async (t) => {
  const { sent, pass } = server(t, Response.json(
    { detail: "The service has no time left. Try again later." },
    { status: 503, headers: { "x-no-capacity": "1" } },
  ));
  await assert.rejects(getCategories(), { status: 503, capacity: true });
  assert.deepEqual([sent.map((s) => s.url), isStarting()], [["/api/categories"], false]);
  await pass(120_000);
  assert.equal(sent.length, 1);
});

test("edits are numbered, a start keeps only its id, and a call that is given up is not sent", async (t) => {
  const seen: [string, Record<string, unknown>][] = [];
  t.mock.method(globalThis, "fetch", async (url: string, init?: RequestInit) => {
    init?.signal?.throwIfAborted();
    seen.push([url, init?.body ? JSON.parse(String(init.body)) : {}]);
    return Response.json({ id: "r9", events: [], cost_usd: 1 });
  });
  const { inputs } = report.decision;
  await getRun("r1");
  await decide("r1", inputs);
  await getHints("r1", inputs, report.sizes, 0);
  assert.deepEqual(seen.map(([url]) => url), ["/api/runs/r1", "/api/decide", "/api/decide"]);
  const [, first, hints] = seen.map(([, sent]) => sent);
  assert.deepEqual(hints, { ...first, turn: Number(first.turn) + 1, hints: { sizes: report.sizes, page: 0 } });
  assert.match(String(first.tab), /^[0-9a-f-]{36}$/);
  // Of an accepted start only its id is kept.
  assert.deepEqual(await startRun({} as StartRequest, crypto.randomUUID()), { id: "r9" });
  await assert.rejects(decide("r1", inputs, AbortSignal.abort()), { name: "AbortError" });
  assert.equal(seen.length, 4);
});

// --- A service that is starting. It took nothing yet, so the same call is sent again by itself.

/** As the Worker says it. */
const isBeingStarted = () =>
  Response.json({ detail: "The service is starting. Try again shortly." }, { status: 503, headers: { "x-no-capacity": "1", "retry-after": "5" } });

/** The page's own calls. `answers` are what the server says in turn, and `sent` is all that left the page. */
function server(t: TestContext, ...answers: (Response | Error)[]) {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const sent: { url: string; key: string | null; body: unknown }[] = [];
  t.mock.method(globalThis, "fetch", async (url: string, init?: RequestInit) => {
    sent.push({ url, key: new Headers(init?.headers).get("idempotency-key"), body: init?.body });
    const next = answers.shift() ?? assert.fail("asked too often");
    if (next instanceof Error) throw next;
    return next;
  });
  const pass = async (ms = 5000) => (await settle(), t.mock.timers.tick(ms), await settle());
  return { sent, pass };
}

test("a service that is starting is asked again by itself, and then goes on without a press", async (t) => {
  const { sent, pass } = server(t, isBeingStarted(), isBeingStarted(), Response.json(report));
  const { flow } = world({ getReport: apiModule.getReport });
  const said: boolean[] = [];
  const stop = apiModule.onStarting(() => said.push(isStarting()));
  void flow.openDemo();
  await pass(4999);
  assert.deepEqual([sent.length, isStarting(), flow.get().step], [1, true, "reading"]); // not before it said
  await pass(1);
  assert.deepEqual([sent.length, isStarting()], [2, true]);
  await pass();
  assert.deepEqual([at(flow, "report").report, sent.length, isStarting()], [report, 3, false]);
  assert.deepEqual(said, [true, false]); // it does not come and go with each try
  stop();
});

test("a service that does not start is asked eight times more, and then the page says so", async (t) => {
  const { sent, pass } = server(t, ...Array.from({ length: 9 }, isBeingStarted), Response.json(report));
  const { flow } = world({ getReport: apiModule.getReport });
  void flow.openDemo();
  for (let n = 0; n < 10; n++) await pass();
  assert.deepEqual([sent.length, isStarting()], [9, false]);
  assert.match(at(flow, "start").openError!, /The service is starting\. Try again shortly\./);
  await flow.openDemo(); // a press
  assert.equal(at(flow, "report").report.id, report.id);
});

test("a start waits for the service with its own key, and any other answer ends that", async (t) => {
  const accepted = () => Response.json({ id: "r1" }, { status: 202 });
  for (const [last, count] of [[accepted(), 2], [lost(), 2], [Response.json({ detail: "No" }, { status: 503 }), 2], [null, 9]] as const) {
    const { sent, pass } = server(t, ...(last ? [isBeingStarted(), last] : Array.from({ length: 9 }, isBeingStarted)));
    const { flow } = world({ startRun }, [run({ status: "done", report })]);
    await flow.readProject("words");
    void flow.startRun();
    await settle();
    assert.deepEqual([at(flow, "setup").starting, isStarting()], [true, true]);
    void flow.startRun(); // a press while it waits
    for (let n = 0; n < 10; n++) await pass();
    assert.match(sent[0].key!, UUID4);
    assert.deepEqual(sent, Array(count).fill(sent[0]));
    if (last instanceof Response && last.ok) assert.equal(at(flow, "report").runId, "r1");
    else {
      const { setup, unsure, starting } = at(flow, "setup");
      // Only the starting service surely took nothing. After any other end the start is in doubt.
      assert.deepEqual([unsure, starting, startToRepeat(setup)?.key], [!!last, false, last ? sent[0].key : undefined]);
    }
    t.mock.timers.reset();
    t.mock.restoreAll();
  }
});

test("whoever leaves while the service starts sends nothing more", async (t) => {
  const { sent, pass } = server(t, isBeingStarted());
  const { flow } = world({ startRun });
  await flow.readProject("words");
  void flow.startRun();
  await settle();
  flow.reset();
  await settle();
  assert.equal(isStarting(), false);
  for (let n = 0; n < 5; n++) await pass();
  assert.deepEqual([sent.length, flow.get()], [1, { step: "start" }]);
});

test("leaving while the service starts and coming back sends one fresh call, and works when pressed", async (t) => {
  const { sent, pass } = server(t, isBeingStarted(), isBeingStarted(), Response.json(report));
  const { flow } = world({ getReport: apiModule.getReport });
  void flow.openDemo();
  await settle();
  assert.equal(isStarting(), true);
  flow.reset();
  await settle();
  assert.deepEqual([sent.length, isStarting(), flow.get()], [1, false, { step: "start" }]);
  await pass(60_000);
  assert.equal(sent.length, 1); // the old wait is gone

  // Coming back by the address starts a fresh call; leaving again sends nothing of the old one.
  restoreAddress(flow, { search: "?demo=1", pathname: "/", push: () => {} });
  await settle();
  assert.equal(isStarting(), true);
  flow.reset();
  await settle();
  restoreAddress(flow, { search: "?demo=1", pathname: "/", push: () => {} });
  await settle();
  assert.deepEqual([at(flow, "report").report, sent.length, isStarting()], [report, 3, false]);
});

test("the wait for the service is said near what is waited for, and nothing is hidden", async () => {
  const { flow } = world({ startRun: () => new Promise(() => {}) });
  await flow.readProject("words");
  void flow.startRun();
  const views = () => [look(flow).html, shown({ step: "running", runId: "r1", offline: false }), shown({ step: "running", runId: "r1", run: run(), offline: false })];
  for (const html of views()) assert.doesNotMatch(html, /is starting/);
  starting = apiModule.STARTING;
  try {
    for (const html of views()) assert.equal(html.split(apiModule.STARTING).length, 2);
    assert.match(views()[0], /Tools to compare.*is starting.*Starting<\/button>/);
  } finally {
    starting = undefined;
  }
});

test("a rejected replacement leaves setup and the report in place, and a successful import clears the field", async () => {
  let count = 0;
  const { flow } = world({ createProject: async () => {
    if (count++) throw problem(422, "That project is private or does not exist.");
    return report.project;
  } }, [run({ status: "done", report })]);
  flow.write("my app");
  await flow.readProject(flow.draft());
  assert.equal(flow.draft(), "");
  const before = at(flow, "setup").setup;
  flow.write("github.com/invalid/repo");
  await flow.readProject(flow.draft());
  assert.equal(at(flow, "setup").setup, before);
  assert.match(flow.get().readError!, /private/);
  await flow.startRun();
  await flow.readProject(flow.draft());
  assert.equal(at(flow, "report").report, report);
  assert.equal(route(flow.get()), "?run=r1");
  assert.match(flow.get().readError!, /private/);
  flow.write("another link");
  assert.equal(flow.get().readError, undefined);
});

test("a failed demo or Change tools keeps the current page and leaves the project input alone", async () => {
  const { flow } = world({
    getReport: async () => { throw lost(); },
    getProject: async () => { throw lost(); },
  }, [run({ status: "done", report })]);
  await flow.readProject("my app");
  const setup = at(flow, "setup").setup;
  const demo = flow.openDemo();
  assert.equal(flow.get().replacing, "demo");
  await demo;
  assert.equal(at(flow, "setup").setup, setup);
  assert.match(flow.get().openError!, /demo did not open/);
  await flow.resume("r1");
  const opening = flow.back();
  assert.equal(flow.get().replacing, "setup");
  await opening;
  assert.equal(at(flow, "report").report, report);
  assert.equal(flow.get().readError, undefined);
  assert.match(flow.get().openError!, /Could not reopen/);
});

function tabStorage(t: TestContext) {
  const data = new Map<string, string>();
  const original = Object.getOwnPropertyDescriptor(globalThis, "sessionStorage");
  Object.defineProperty(globalThis, "sessionStorage", { configurable: true, value: {
    setItem: (key: string, value: string) => data.set(key, value),
    getItem: (key: string) => data.get(key),
  } });
  t.after(() => {
    if (original) Object.defineProperty(globalThis, "sessionStorage", original);
    else Reflect.deleteProperty(globalThis, "sessionStorage");
  });
  return data;
}

test("Back and reload keep a link to the active comparison until it is checked", async (t) => {
  tabStorage(t);
  const { flow, sent } = world({ getRun: () => new Promise(() => {}) });
  await flow.readProject("my app");
  const address = { search: route(flow.get()), pathname: "/", push: () => assert.fail("unexpected navigation") };
  void flow.startRun();
  await settle();
  restoreAddress(flow, address);
  const next = world({}, [run({ status: "done", report })]);
  restoreAddress(next.flow, address);
  await settle();
  at(next.flow, "setup");
  assert.equal(next.flow.earlier(), "?run=r1");
  restoreAddress(next.flow, { ...address, search: next.flow.earlier() });
  await settle();
  at(next.flow, "report");
  assert.equal(world().flow.earlier(), "");
  assert.deepEqual([sent.length, next.sent.length], [1, 0]);
});

test("reload restores setup edits and the key of an uncertain start without sending it", async (t) => {
  const data = tabStorage(t);
  const { startRun, starts } = answering(lost(), "r1");
  const { flow } = world({ startRun });
  await flow.readProject("my private description");
  const { setup } = at(flow, "setup");
  flow.edit({ size: "launch", skipped: ["tidepool"], needs: setup.needs.map((n) => n.id === "backups" ? answered(n, "must") : n) });
  await flow.startRun();
  const search = route(flow.get());
  assert.equal(search, `?setup=${setup.project.id}`);
  assert.doesNotMatch([...data.values()].join(""), /my private description|"source"/);
  const next = world({ startRun, createProject: async () => assert.fail("another import") }, [run({ status: "done", report })]);
  restoreAddress(next.flow, { search, pathname: "/", push: () => assert.fail("unexpected navigation") });
  await settle();
  const reopened = at(next.flow, "setup");
  assert.equal(reopened.unsure, true);
  assert.equal(reopened.setup.size, "launch");
  assert.deepEqual(reopened.setup.skipped, ["tidepool"]);
  assert.equal(starts.length, 1);
  await next.flow.startRun();
  assert.deepEqual(starts[1], starts[0]);
});

test("Change tools from a saved report restores the selection and a way back without a new run", async () => {
  const { flow, sent } = world({
    getProducts: async () => [...report.products, { ...report.products[0], id: "added" }],
  }, [run({ status: "done", report })]);
  await flow.resume("r1");
  const { needs, size } = report.decision.inputs;
  await flow.back({ needs, size: size.name, sizes: report.sizes });
  const { setup } = at(flow, "setup");
  assert.equal(setup.fromRun, "r1");
  assert.deepEqual(setup.skipped, ["added"]);
  assert.equal(setup.category, report.decision.inputs.category);
  assert.equal(sent.length, 0);
  await flow.startRun();
  flow.back();
  assert.equal(at(flow, "setup").setup.fromRun, undefined);
});
