import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { test } from "node:test";
import { createElement, isValidElement, type ReactElement, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import ts from "typescript";
import type { Need, Product, Report, Run, Size, StartRequest } from "./api";
import { checkSession, createProject, decide, getHints, getRun, guardWith, needEdits, startRun } from "./api.ts";
import type { operations } from "./api-types";
import { ABOUT } from "./categories/index.ts";
import * as apiModule from "./api.ts";
import * as flowModule from "./flow.ts";
import { busy, chosen, createFlow, dots, edited, retryStart, startToRepeat, toSource, type Flow, type FlowApi, type Setup } from "./flow.ts";
import * as facts from "./facts.ts";
import * as progress from "./progress.ts";
import type { Notice, Watch } from "./live.ts";
import { firstToolCost, MAYBE_CHARGED, stages } from "./progress.ts";
import { clearTab, createSession, type Checked, type Message } from "./session.ts";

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
  const refusals = [problem(409, "No."), problem(422, "No."), problem(429, "No."), asleep(), Object.assign(new Error("No."), { unsent: true })];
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
    "./ui": { Choice: part, Icon: part, Logo: part, ProjectLine: part, useHeading: () => null },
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
  await linked.readAgain(new AbortController().signal); // after the page was hidden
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
  flow.forget(); // signed out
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

// --- Who may still see it. The clock and Clerk's side are made up here; nothing waits for real.

const settle = () => new Promise((done) => setImmediate(done));
const MINUTE = 60_000;
type Said = Checked | Error | Promise<Checked>;
/** Nothing runs that could answer, as the Worker says it. The API's own 503 has no such word. */
const asleep = (more = {}) => Object.assign(problem(503, "The service is not running"), { capacity: true, ...more });

/** One open tab. `says` answers each check, and `asked` is all that left the page. */
function tab(change: Partial<FlowApi> = {}, polls: (Run | Error)[] = [], others: { heard(m: Message): void }[] = []) {
  const clock = { now: 1_000_000 };
  const good = (mark = "a", lasts = MINUTE): Checked => ({ mark, lasts });
  const says: Said[] = [];
  const asked: string[] = [];
  const told: Message[] = [];
  const box = new Map<string, string>();
  const storage = Object.assign(Object.create({ removeItem: (key: string) => (delete storage[key], box.delete(key)) }), {});
  const sent: StartRequest[] = [];
  // Each call of the flow goes through the guard, as each call of api.ts does.
  const wrap = <A extends unknown[], T>(name: string, call: (...given: A) => Promise<T>) =>
    (...given: A) => session.guard(async (_, cut) => (asked.push(name), call(...(given.with(-1, cut) as A))), {
      signal: given.at(-1) as AbortSignal,
      onPause: name === "startRun" ? "finish" : ["createProject", "watch"].includes(name) ? "stop" : "again",
    });
  const inner: FlowApi = {
    createProject: async () => structuredClone(report.project),
    getSizes: async () => structuredClone(report.sizes),
    getCategories: async () => ["database"],
    getProducts: async () => report.products,
    startRun: async (request) => (sent.push(request), run()),
    getRun: async () => {
      const next = polls.shift() ?? run({ status: "done", report });
      if (next instanceof Error) throw next;
      return structuredClone(next); // each answer is read from its own text
    },
    getReport: async () => report,
    ...change,
  };
  const naps: (() => void)[] = [];
  const guarded = Object.fromEntries(
    Object.entries(inner).map(([name, call]) => [name, wrap(name, call as (...given: unknown[]) => Promise<unknown>)]),
  ) as unknown as FlowApi;
  const control = createFlow(guarded, (_, signal) => new Promise((done) => (naps.push(done), signal.addEventListener("abort", () => done()))));
  const session = createSession({
    check: async () => {
      asked.push("check");
      const next = says.shift() ?? good();
      if (next instanceof Error) throw next;
      return next;
    },
    owned: control.readAgain,
    shows: control.shows,
    forget(mark) {
      clearTab(storage, mark);
      if (!mark) control.forget();
    },
    tell: (message) => (told.push(message), others.forEach((other) => other.heard(message))),
    now: () => clock.now,
  });
  control.subscribe(session.tick); // as page.tsx does
  /** Time passes as in a page that is painted each second. */
  async function pass(ms: number) {
    for (const end = clock.now + ms; clock.now < end; ) {
      clock.now += Math.min(1000, end - clock.now);
      session.tick();
      await settle();
    }
  }
  /** Time passes as in a page that gets no frames: only its timer looks, when page.tsx sets it. */
  async function doze(ms: number) {
    for (const end = clock.now + ms; ; ) {
      const due = session.due();
      if (due === undefined || clock.now + Math.min(due, 1000) > end) return void (clock.now = end);
      assert.ok(due > 0, "a timer without a delay");
      clock.now += Math.min(due, 1000);
      session.tick();
      await settle();
    }
  }
  /** Back or Forward, as page.tsx does it. `from` is the address of a run that is on the page. */
  function go(to: "" | "demo" | "run", from = "") {
    const current = control.get();
    if (to || control.keeps()) session.hide("back", true);
    if (current.step === "running" && busy(current) && session.mark()) control.leave(from);
    control.reset();
    if (to === "demo") void control.openDemo();
    if (to === "run") void control.resume("r1");
  }
  const why = () => {
    const view = session.get();
    return view.state === "paused" ? view.why : view.state;
  };
  /** The time between two looks at a run is over, for whoever waits for it. */
  const wake = () => (naps.splice(0).forEach((done) => done()), settle());
  return { clock, says, asked, told, storage, control, session, pass, doze, go, why, good, naps, wake, sent };
}
/** Ready to start research. */
async function withSetup(...given: Parameters<typeof tab>) {
  const page = tab(...given);
  await page.session.open();
  await page.control.readProject("An app");
  at(page.control, "setup");
  page.asked.length = 0;
  return page;
}
async function withReport(...given: Parameters<typeof tab>) {
  const page = tab(...given);
  void page.control.resume("r1");
  await settle();
  assert.deepEqual(page.asked, []); // not before it is known who asks
  await page.session.open();
  await settle();
  at(page.control, "report");
  assert.equal(page.why(), "open");
  page.asked.length = 0;
  return page;
}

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
    calls += tab.reads.length + 2; // and its check of the sign-in, every 30 seconds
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
    await flow.readAgain(new AbortController().signal); // Resume
    await settle();
    assert.equal(at(flow, "running").run?.cost_usd, 0.04);
    void flow.resume("r1"); // a press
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
    await flow.readAgain(new AbortController().signal);
    await settle();
    assert.equal(at(flow, "running").run?.cost_usd, 0.06);
  }

  // Also when its number makes no sense: nothing comes after an end, so waiting would be for nothing.
  const odd = [told({ revision: 4 }), told({ revision: 3 }, { status: "failed" })];
  const { flow, reads, time } = following(() => odd.shift()!);
  void flow.resume("r1");
  await time.until(MANY);
  assert.deepEqual([at(flow, "running").run?.status, reads], ["failed", [0, 2000]]);

  for (const end of [maybeCharged(), run({ status: "stopped_at_limit" }), run({ status: "done", report })])
    for (const extra of [{}, { revision: 1 }]) {
      const late = [end, told(extra)];
      const { flow, reads, time } = following(() => late.shift()!);
      void flow.resume("r1");
      await time.until(MANY);
      const before = JSON.stringify(flow.get());
      await flow.readAgain(new AbortController().signal); // as Resume does
      await time.until(2 * MANY);
      assert.deepEqual([JSON.stringify(flow.get()), reads.length], [before, 2]);
    }
});

test("a read without an answer ends, and the time that the page is paused does not count", async () => {
  const real = [globalThis.fetch, AbortSignal.timeout] as const;
  const limits: { ms: number; end: AbortController }[] = [];
  AbortSignal.timeout = (ms) => {
    const end = new AbortController();
    limits.push({ ms, end });
    return end.signal;
  };
  globalThis.fetch = (_, init) => new Promise((_, no) => {
    const signal = init!.signal!;
    signal.addEventListener("abort", () => no(signal.reason), { once: true });
  });
  const go = Promise.withResolvers<void>();
  guardWith(async (work, { signal }) => (await go.promise, work(undefined, signal!)));
  try {
    const time = timeline();
    const flow = createFlow(apiModule, time.sleep, time.now);
    void flow.resume("r1");
    await time.until(MINUTE);
    assert.equal(limits.length, 0); // paused, so nothing was asked
    go.resolve();
    await settle();
    assert.deepEqual([limits.map((l) => l.ms), at(flow, "running").offline], [[30_000], false]);
    limits[0].end.abort(new DOMException("No answer", "TimeoutError"));
    await settle();
    assert.equal(at(flow, "running").offline, true);
    await time.until(MINUTE + 2000);
    assert.equal(limits.length, 2);
    flow.reset(); // whoever leaves ends the read
    await time.until(MANY);
    assert.deepEqual([limits.length, time.naps.size], [2, 0]);
  } finally {
    [globalThis.fetch, AbortSignal.timeout] = real;
    guardWith((work, { signal }) => work(undefined, signal ?? new AbortController().signal));
  }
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

test("Resume listens first, loses no news, and lets the source go when the run cannot be read", async () => {
  const { watch, links, news, open } = source();
  let next: () => Run | Promise<Run> = () => told({ revision: 1 });
  const { flow, reads, time } = following(() => next(), watch);
  void flow.resume("r1");
  await settle();
  const slow = Promise.withResolvers<Run>();
  next = () => slow.promise;
  const again = flow.readAgain(new AbortController().signal);
  assert.deepEqual([links.length, open(), reads.length], [2, 1, 2]);
  links[1].tell("up");
  slow.resolve(told({ revision: 1 }));
  await again;
  next = () => told({ revision: 1 });
  await time.until(2000);
  assert.deepEqual(reads, [0, 0, 2000]); // it came up after that read began, so it is read once more
  await time.until(10_000);
  assert.equal(reads.length, 3);
  news(1); // known already
  await time.until(10_500);
  assert.equal(reads.length, 3);
  for (const error of [lost(), problem(401, "no"), problem(404, "gone")]) {
    next = () => { throw error; };
    await flow.readAgain(new AbortController().signal).catch((why) => assert.equal(why, error));
    assert.equal(open(), 0);
  }
  assert.equal(time.naps.size, 0);
  // Nothing is to be heard of a run that ended.
  next = () => run({ status: "failed" });
  void flow.resume("r1");
  await settle();
  const count = links.length;
  await flow.readAgain(new AbortController().signal);
  assert.deepEqual([links.length, open(), time.naps.size], [count, 0, 0]);
});

test("a source is only listened to while the page may show the run", async () => {
  const { watch, links, news, open } = source();
  const page = await withSetup({ watch, getRun: async () => told({ revision: 1 }) });
  void page.control.startRun();
  await settle();
  assert.deepEqual(page.asked, ["startRun", "watch", "getRun"]);
  const quiet = async (why: string) => {
    page.asked.length = 0;
    assert.equal(open(), 0, why);
    links.at(-1)!.tell("up");
    news(50);
    await page.wake();
    await page.pass(20_000);
    assert.deepEqual(page.asked, [], why);
  };
  for (const why of ["hidden", "idle", "unchecked"] as const) {
    page.session.hide(why);
    await quiet(why);
    await page.session.open();
    await settle();
    assert.deepEqual([page.asked, open()], [["check", "watch", "getRun"], 1], why); // a new one, after the check
  }
  // Its access is over, or someone else signs in. What was kept goes too.
  page.clock.now += 31_000;
  page.says.push(new Promise(() => {}));
  await page.wake(); // a read waits for a check
  page.session.heard({ mark: "b" });
  await settle();
  await quiet("changed");
  assert.deepEqual([page.why(), page.control.get(), page.sent.length], ["changed", { step: "start" }, 1]);
});

test("while a report is on the page its access is checked every 30 seconds, and only then", async () => {
  const page = await withReport();
  await page.pass(29_000);
  assert.deepEqual(page.asked, []);
  await page.pass(MINUTE);
  assert.deepEqual(page.asked, ["check", "check"]);
  assert.equal(page.why(), "open");
  // An empty page has nothing to hide, so it asks nothing and is never hidden.
  page.control.reset();
  page.asked.length = 0;
  await page.pass(20 * MINUTE);
  page.session.hide("hidden");
  assert.deepEqual([page.asked, page.why()], [[], "open"]);
});

test("a failed check hides everything at once, and nothing is tried again by itself", async () => {
  for (const [error, why] of [
    [asleep(), "capacity"],
    [problem(503, "Your sign-in could not be checked"), "unchecked"],
    [problem(502, "No answer"), "unchecked"],
    [problem(429, "Too many"), "unchecked"],
    [new TypeError("offline"), "unchecked"],
  ] as const) {
    const page = await withReport();
    page.says.push(error);
    await page.pass(30_000);
    assert.equal(page.why(), why);
    await page.pass(60 * MINUTE);
    assert.deepEqual(page.asked, ["check"]);
    at(page.control, "report"); // kept, unseen, for the same person
  }
});

test("without an answer it is hidden 45 seconds after the last good check began", async () => {
  const page = tab();
  void page.control.resume("r1");
  const slow = Promise.withResolvers<Checked>();
  page.says.push(slow.promise);
  const opening = page.session.open();
  page.clock.now += 10_000; // it took this long, which counts
  slow.resolve(page.good());
  await opening;
  await settle();
  page.says.push(new Promise(() => {}));
  await page.pass(34_000);
  assert.equal(page.why(), "open");
  await page.pass(1000);
  assert.equal(page.why(), "unchecked");
});

test("a token that ends earlier hides it earlier, by the server's clock", async () => {
  const page = tab();
  void page.control.resume("r1");
  page.says.push(page.good("a", 12_000), new Promise(() => {}));
  await page.session.open();
  await settle();
  await page.pass(7000); // the browser should have the next token by now
  assert.equal(page.asked.filter((name) => name === "check").length, 2);
  await page.pass(4000);
  assert.equal(page.why(), "open");
  await page.pass(1000);
  assert.equal(page.why(), "unchecked");

  // The page's clock is two days off, and the answer says what time it is.
  const real = globalThis.fetch;
  const now = Date.parse("2020-01-01T00:00:00Z");
  globalThis.fetch = async (_, init) => {
    assert.deepEqual(init?.headers, { "x-session-mark": "a" });
    const headers = { date: new Date(now).toUTCString(), "x-session-mark": "a" };
    return Response.json({ expires_at: now / 1000 + 60 }, { headers });
  };
  try {
    assert.deepEqual(await checkSession("a"), { mark: "a", lasts: 59_000 });
  } finally {
    globalThis.fetch = real;
  }
});

test("after sleep it is hidden at the first look at the clock, before any call", async () => {
  for (const away of [45_000, 8 * 60 * MINUTE, -MINUTE]) {
    const page = await withReport();
    page.clock.now += away;
    page.session.tick();
    assert.notEqual(page.why(), "open");
    await settle();
    assert.deepEqual(page.asked, []);
  }
  // A clock that was set back, but not to before the last touch.
  const back = await withReport();
  await back.pass(31_000);
  back.clock.now -= 10_000;
  back.session.tick();
  assert.equal(back.why(), "unchecked");
  // Also when a key is the first thing that happens.
  const page = await withReport();
  page.clock.now += 6 * MINUTE;
  page.session.touch();
  assert.equal(page.why(), "idle");
});

test("an answer or a call that comes first after sleep opens nothing and is not sent", async () => {
  for (const [lasts, ends] of [[MINUTE, 45_000], [42_000, 42_000]])
    for (const first of ["the next look at a run", "the answer to one", "an edit", "a start"])
      for (const away of [ends - 1, ends, 5 * MINUTE, -1]) {
        const news = Promise.withResolvers<Run>();
        let polls = 0;
        const page = tab({ getRun: async () => (polls++ === 1 && first === "the answer to one" ? news.promise : run()) });
        page.says.push(page.good("a", lasts));
        await page.session.open();
        if (first === "an edit" || first === "a start") await page.control.readProject("An app");
        else void page.control.resume("r1");
        await settle();
        if (first === "the answer to one") await page.wake();
        page.asked.length = 0;
        page.clock.now += away; // nobody looks at the clock before what comes now
        if (first === "the next look at a run") void page.wake();
        if (first === "the answer to one") news.resolve(run());
        if (first === "an edit") void page.control.loadProducts();
        if (first === "a start") void page.control.startRun();
        await settle();
        const about = `${first}, ${away} of ${ends} ms`;
        if (away === ends - 1) {
          assert.equal(page.why(), "open", about);
          continue;
        }
        const why = away === ends ? "unchecked" : "idle";
        assert.deepEqual([page.why(), page.asked, page.sent], [why, [], []], about);
        await page.session.open();
        await settle();
        assert.deepEqual([page.why(), page.sent], ["open", []], about);
      }
  // Five minutes without a hand, while its checks are all in time.
  const used = tab({}, Array.from({ length: 9 }, () => run()));
  void used.control.resume("r1");
  await used.session.open();
  await used.pass(5 * MINUTE - 1);
  assert.equal(used.why(), "open");
  used.asked.length = 0;
  used.clock.now += 1;
  await used.wake();
  assert.deepEqual([used.why(), used.asked], ["idle", []]);
});

test("a failure that comes first after sleep is not shown either, and nothing is tried again", async () => {
  const failures = [new TypeError("offline"), problem(503, "Busy"), problem(502, "No answer"), problem(429, "Too often")];
  for (const failure of failures)
    for (const what of ["a look at a run", "a start", "a project"])
      for (const [lasts, away, why] of [
        [MINUTE, 29_999, "open"],
        [MINUTE, 44_999, "open"],
        [MINUTE, 45_000, "unchecked"],
        [42_000, 41_999, "open"],
        [42_000, 42_000, "unchecked"],
        [MINUTE, 5 * MINUTE, "idle"],
        [MINUTE, -1, "idle"],
      ] as const) {
        const { promise, reject } = Promise.withResolvers<never>();
        let polls = 0;
        const page = tab({
          getRun: async () => (polls++ === 1 ? promise : run()),
          ...(what === "a start" && { startRun: () => promise }),
          ...(what === "a project" && { createProject: () => promise }),
        });
        page.says.push(page.good("a", lasts));
        await page.session.open();
        if (what === "a look at a run") {
          void page.control.resume("r1");
          await settle();
          await page.wake();
        } else {
          void page.control.readProject("An app");
          await settle();
          if (what === "a start") void page.control.startRun();
        }
        await settle();
        const before = page.control.get();
        page.asked.length = 0;
        page.clock.now += away; // nobody looks at the clock before the failure
        const seen: Flow[] = [];
        page.control.subscribe(() => page.why() !== "open" && what !== "a project" && seen.push(page.control.get()));
        reject(failure);
        await settle();
        const about = `${what}, ${failure.message}, ${away} of ${lasts} ms`;
        const checks = away >= 30_000 && why === "open" ? ["check"] : [];
        assert.deepEqual([page.why(), page.asked, seen], [why, checks, []], about);
        if (why === "open") {
          assert.notEqual(page.control.get(), before, about); // it is said as before
          continue;
        }
        if (what !== "a project") assert.equal(page.control.get(), before, about);
        await page.pass(10_000);
        assert.deepEqual(page.asked, [], about);
        await page.session.open();
        await settle();
        const calls = what === "a look at a run" ? ["check", "getRun"] : what === "a start" ? ["check", "getSizes"] : ["check"];
        assert.deepEqual([page.why(), page.asked], ["open", calls], about); // no start or project a second time
        if (what === "a start") assert.equal(at(page.control, "setup").starting, false);
      }
  // After 30 seconds the access is checked first, as for any answer.
  for (const [said, why, step] of [[undefined, "open", "running"], [problem(412, "Your sign-in changed"), "changed", "start"]] as const) {
    const { promise, reject } = Promise.withResolvers<never>();
    let polls = 0;
    const page = tab({ getRun: async () => (polls++ === 1 ? promise : run()) });
    void page.control.resume("r1");
    await page.session.open();
    await settle();
    await page.wake();
    const before = page.control.get();
    const answer = Promise.withResolvers<Checked>();
    page.says.push(answer.promise);
    page.clock.now += 31_000;
    reject(new TypeError("offline"));
    await settle();
    assert.deepEqual([page.why(), page.control.get() === before], ["open", true]);
    if (said) answer.reject(said);
    else answer.resolve(page.good());
    await settle();
    assert.deepEqual([page.why(), page.control.get().step, page.control.get() === before], [why, step, false]);
  }
  // A refusal that says why is still that, however late it comes.
  for (const [failure, why] of [
    [problem(412, "Your sign-in changed"), "changed"],
    [problem(401, "Sign in again"), "signed out"],
    [problem(403, "You are not a member"), "not a member"],
    [asleep(), "capacity"],
  ] as const)
    for (const away of [1000, 45_000, 5 * MINUTE]) {
      const page = await withReport({ getSizes: () => Promise.reject(failure) });
      page.control.write("A's draft");
      const answer = Promise.withResolvers<Report>();
      const asking = page.session.guard(() => answer.promise, { onPause: "stop" }).catch(() => {});
      await settle();
      page.clock.now += away;
      answer.reject(failure);
      await asking;
      assert.deepEqual([page.why(), page.control.draft()], [why, why === "capacity" ? "A's draft" : ""], `${why} ${away}`);
    }
});

test("without frames each deadline is met by its own timer, and none is set on a page with nothing to do", async () => {
  const page = await withReport();
  const began = page.clock.now;
  const checks: number[] = [];
  page.says.shift = () => (checks.push(page.clock.now - began), page.good());
  await page.doze(5 * MINUTE - 1);
  assert.deepEqual([page.why(), checks], ["open", [30_000, 60_000, 90_000, 120_000, 150_000, 180_000, 210_000, 240_000, 270_000]]);
  await page.doze(1);
  assert.equal(page.why(), "idle");
  const touched = await withReport();
  await touched.doze(12_345);
  touched.session.touch();
  await touched.doze(5 * MINUTE - 1);
  assert.equal(touched.why(), "open");
  await touched.doze(1);
  assert.equal(touched.why(), "idle");
  for (const [lasts, first, ends] of [[MINUTE, 30_000, 45_000], [42_300, 30_000, 42_300], [33_700, 28_700, 33_700], [3400, undefined, 3400]] as const) {
    const page = tab();
    page.says.push(page.good("a", lasts), new Promise(() => {}));
    await page.session.open();
    page.control.write("A's draft");
    assert.deepEqual(page.asked, ["check"]);
    page.asked.length = 0;
    if (first) {
      await page.doze(first - 1);
      assert.deepEqual([page.why(), page.asked], ["open", []]);
      await page.doze(1);
    }
    assert.deepEqual([page.why(), page.asked], ["open", first ? ["check"] : []], `${lasts}`);
    await page.doze(ends - (first ?? 0) - 1);
    assert.equal(page.why(), "open", `${lasts}`);
    await page.doze(1);
    assert.deepEqual([page.why(), page.asked.length, page.session.due()], ["unchecked", first ? 1 : 0, undefined], `${lasts}`);
  }
  // A check without an answer, also the first one and that of first words.
  for (const words of [false, true]) {
    const page = tab();
    assert.equal(page.session.due(), undefined); // opened in the background
    if (words) {
      await page.session.open();
      assert.equal(page.session.due(), undefined); // an empty page
      page.clock.now += 60 * MINUTE;
      page.session.touch();
    }
    page.says.push(new Promise(() => {}));
    if (words) page.control.write("New");
    else void page.session.open();
    await page.doze(44_999);
    assert.equal(page.why(), "checking");
    await page.doze(1);
    assert.deepEqual([page.why(), page.session.due()], ["unchecked", undefined]);
  }
});

test("a renewal does not make up for a last check that ended while it waited", async () => {
  for (const [lasts, away, why] of [
    [MINUTE, 44_999, "open"],
    [MINUTE, 45_000, "unchecked"],
    [MINUTE, 60 * MINUTE, "idle"],
    [MINUTE, 29_999, "unchecked"], // set back to before it began
    [42_000, 41_999, "open"],
    [42_000, 42_000, "unchecked"],
  ] as const) {
    const page = tab();
    void page.control.resume("r1");
    const answer = Promise.withResolvers<Checked>();
    page.says.push(page.good("a", lasts), answer.promise);
    await page.session.open();
    const began = page.clock.now;
    await page.pass(30_000);
    page.asked.length = 0;
    page.clock.now = began + away;
    answer.resolve(page.good());
    await settle();
    assert.deepEqual([page.why(), page.asked], [why, []], `${away} of ${lasts}`);
  }
  // It can also be five minutes without a hand by then.
  for (const [more, why] of [[9999, "open"], [10_000, "idle"]] as const) {
    const page = await withReport();
    await page.pass(10_000);
    page.session.touch();
    await page.pass(289_000);
    const answer = Promise.withResolvers<Checked>();
    page.says.push(answer.promise);
    await page.pass(1000);
    assert.equal(page.says.length, 0);
    page.clock.now += more;
    answer.resolve(page.good());
    await settle();
    assert.equal(page.why(), why);
  }
});

test("a check that gets no answer ends in a pause that Resume can end", async () => {
  for (const what of ["opened", "resumed", "first words", "owned read"]) {
    const page = tab(what === "owned read" ? { getRun: () => new Promise(() => {}) } : {});
    const answer = Promise.withResolvers<Checked>();
    let opening: Promise<void> | undefined;
    await page.pass(60 * MINUTE); // opened in the background: nothing was asked for yet
    assert.deepEqual([page.why(), page.asked], ["checking", []]);
    if (what === "first words" || what === "resumed") await page.session.open();
    if (what === "resumed") {
      page.control.write("New");
      page.session.hide("hidden");
    }
    if (what === "first words") {
      await page.pass(60 * MINUTE);
      page.session.touch();
    }
    if (what === "owned read") void page.control.resume("r1");
    else page.says.push(answer.promise);
    page.asked.length = 0;
    if (what === "first words") page.control.write("New");
    else opening = page.session.open();
    await page.pass(44_000);
    const asked = what === "owned read" ? ["check", "getRun"] : ["check"];
    assert.deepEqual([page.why(), page.asked.slice(0, 2)], ["checking", asked], what);
    page.says.push(new TypeError("must not be asked"));
    page.asked.length = 0;
    await page.pass(1000);
    assert.equal(page.why(), "unchecked", what);
    await page.pass(60 * MINUTE);
    answer.resolve(page.good()); // far too late
    await settle();
    assert.deepEqual([page.why(), page.asked], ["unchecked", []], what);
    void opening;
    if (what === "owned read") continue;
    page.says.length = 0;
    await page.session.open();
    assert.deepEqual([page.why(), page.asked, page.control.draft()], ["open", ["check"], what === "opened" ? "" : "New"], what);
  }
  // Set back while it waits.
  const back = tab();
  back.says.push(new Promise(() => {}));
  void back.session.open();
  back.clock.now -= 1;
  back.session.tick();
  assert.equal(back.why(), "unchecked");
});

test("what Back or Forward leads to is not asked for before Resume, also from an empty page", async () => {
  for (const [from, away] of [["empty", 1000], ["empty", 60 * MINUTE], ["a report", 1000], ["a run", 40_000]] as const)
    for (const [to, call] of [["demo", "getReport"], ["run", "getRun"]] as const) {
      const page = tab({}, from === "a run" ? [run()] : []);
      if (from !== "empty") void page.control.resume("r0");
      await page.session.open();
      await settle();
      if (from === "empty") await page.pass(away);
      else page.clock.now += away;
      page.asked.length = 0;
      // As page.tsx does, in this order.
      page.session.hide("back", true);
      if (from === "a run") page.control.leave("?run=r0");
      page.control.reset();
      if (to === "demo") void page.control.openDemo();
      else void page.control.resume("r1");
      await settle();
      await page.wake();
      await page.pass(60 * MINUTE);
      assert.deepEqual([page.why(), page.asked], ["back", []], `${from} to ${to}`);
      await page.session.open();
      await settle();
      assert.deepEqual([page.why(), page.asked, page.sent], ["open", ["check", call], []], `${from} to ${to}`);
      at(page.control, "report");
    }
});

test("Back to the start page needs Resume when that page kept something, and only then", async () => {
  for (const from of ["the demo", "a saved run", "a run that goes on"])
    for (const draft of ["", "A's draft"]) {
      const page = tab({}, from === "a run that goes on" ? [run()] : []);
      page.control.write(draft);
      if (from === "the demo") void page.control.openDemo();
      else void page.control.resume("r1");
      await page.session.open();
      await settle();
      page.asked.length = 0;
      const seen: unknown[] = [];
      page.control.subscribe(() => page.why() === "open" && seen.push(page.control.get().step));
      page.go("", "?run=r1");
      await page.wake();
      const link = from === "a run that goes on" ? "?run=r1" : "";
      const keeps = !!(draft || link);
      const left = () => [page.why(), page.control.get().step, page.control.draft(), page.control.earlier()];
      const about = `${from}, "${draft}"`;
      assert.deepEqual([left(), page.asked], [[keeps ? "back" : "open", "start", draft, link], []], about);
      assert.deepEqual(seen, keeps ? [] : ["start"], about); // hidden before any of it was there
      await page.pass(MINUTE);
      await page.wake();
      assert.deepEqual([page.why(), page.asked], [keeps ? "back" : "open", []], about); // also no more looks at that run
      if (!keeps) continue;
      await page.session.open();
      await settle();
      assert.deepEqual([left(), page.asked, page.sent], [["open", "start", draft, link], ["check"], []], about);
      // And forward again.
      page.asked.length = 0;
      page.go(from === "the demo" ? "demo" : "run");
      await page.pass(MINUTE);
      assert.deepEqual([page.why(), page.asked], ["back", []], about);
      await page.session.open();
      await settle();
      assert.deepEqual([page.asked, page.sent], [["check", from === "the demo" ? "getReport" : "getRun"], []], about);
      at(page.control, "report");
      // The sign-in ends while it is hidden with all that: the next person gets none of it.
      page.control.leave(link);
      page.go("");
      assert.equal(page.why(), "back", about);
      page.says.push(problem(412, "Your sign-in changed"), page.good("b"));
      await page.session.open();
      assert.deepEqual(left(), ["changed", "start", "", ""], about);
      // The browser's own list still names that run. Leaving it again makes no link of it.
      page.go("run");
      page.go("", "?run=r1");
      page.asked.length = 0;
      await page.session.open();
      assert.deepEqual([left(), page.asked], [["open", "start", "", ""], ["check"]], about);
    }
});

test("a report that is read again stays the same one, with the edits that are kept by it, unless it changed", async () => {
  const page = await withReport();
  const kept = at(page.control, "report");
  for (let n = 0; n < 3; n++) {
    page.session.hide("hidden");
    page.asked.length = 0;
    await page.session.open();
    await settle();
    assert.deepEqual([page.why(), page.asked], ["open", ["check", "getRun"]]);
    assert.equal(at(page.control, "report"), kept);
  }
  // The smallest change makes it another one, and so does another run with the same words.
  const changed = structuredClone(report);
  changed.products[0].plans[0].name += ".";
  for (const how of ["changed", "another run"]) {
    const other = await withReport({}, [run({ status: "done", report }), run({ status: "done", report: how === "changed" ? changed : report })]);
    const before = at(other.control, "report").report;
    if (how === "changed") {
      other.session.hide("hidden");
      await other.session.open();
    } else void other.control.resume("r2");
    await settle();
    assert.notEqual(at(other.control, "report").report, before);
    assert.deepEqual(at(other.control, "report").report, how === "changed" ? changed : report);
  }
  // Gone, or for another person.
  const gone = await withReport({}, [run({ status: "done", report }), problem(404, "Missing")]);
  gone.session.hide("hidden");
  await gone.session.open();
  assert.match(at(gone.control, "running").error!, /could not be found/);
  page.session.hide("hidden");
  page.says.push(problem(412, "Your sign-in changed"));
  await page.session.open();
  assert.deepEqual(page.control.get(), { step: "start" });
});

test("only a start that the Worker surely did not send on leaves no doubt", async () => {
  for (const [said, refused] of [
    [asleep(), true],
    [problem(503, "No answer"), false], // the API's own, or a proxy's
    [problem(502, "No answer"), false],
    [new TypeError("Failed to fetch"), false],
  ] as const) {
    const answers = [said, new TypeError("Failed to fetch"), said];
    const page = await withSetup({ startRun: async () => Promise.reject(answers.shift()) });
    const start = async () => {
      void page.control.startRun();
      await settle();
      if (page.why() !== "open") await page.session.open(); // it was paused for want of capacity
      await settle();
      const { unsure, error, starting } = at(page.control, "setup");
      return [!!unsure, !!error, starting];
    };
    assert.deepEqual(await start(), [!refused, refused, false]);
    assert.deepEqual(await start(), [true, false, false]); // a lost one
    assert.deepEqual(await start(), [true, refused, false]); // says nothing about the one before
    assert.equal(answers.length, 0);
  }
});

test("five minutes without a hand hides it, whatever else goes on", async () => {
  const news = Array.from({ length: 400 }, () => run());
  const page = tab({}, news);
  void page.control.resume("r1");
  await page.session.open();
  for (let n = 0; n < 299; n++) {
    await page.pass(1000);
    page.naps.shift()?.(); // another look at the run, with news each time
  }
  assert.equal(page.why(), "open");
  assert.ok(page.asked.filter((name) => name === "getRun").length > 250);
  await page.pass(1000);
  assert.equal(page.why(), "idle");
  page.asked.length = 0;
  page.naps.forEach((done) => done());
  await page.pass(60 * MINUTE);
  assert.deepEqual(page.asked, []);

  const used = await withReport();
  for (let n = 0; n < 10; n++) {
    await used.pass(4 * MINUTE);
    used.session.touch();
  }
  assert.equal(used.why(), "open");
});

test("a hidden page asks nothing, and Resume checks and reads once before it shows anything", async () => {
  const page = await withReport();
  page.session.hide("hidden");
  assert.equal(page.why(), "hidden");
  await page.pass(60 * MINUTE);
  page.session.touch();
  assert.deepEqual(page.asked, []);

  const seen: string[] = [];
  page.session.subscribe(() => seen.push(`${page.why()} after ${page.asked}`));
  await page.session.open();
  assert.deepEqual(seen, ["checking after ", "open after check,getRun"]);
  assert.deepEqual(page.sent, []); // no research

  // Hidden again before that was done: the late answers open nothing.
  page.session.hide("hidden");
  const slow = Promise.withResolvers<Checked>();
  page.says.push(slow.promise);
  const opening = page.session.open();
  page.session.hide("hidden");
  slow.resolve(page.good());
  await opening;
  assert.equal(page.why(), "hidden");
});

test("a Resume without capacity says so, with the time if known, and asks once", async () => {
  const page = await withReport();
  page.session.hide("idle");
  page.says.push(asleep({ at: 5_000_000 }));
  await page.session.open();
  assert.deepEqual(page.session.get(), { state: "paused", why: "capacity", at: 5_000_000 });
  await page.pass(60 * MINUTE);
  assert.deepEqual(page.asked, ["check"]);
  // The check can also pass, and the read not.
  const other = await withReport({}, [run({ status: "done", report }), asleep()]);
  other.session.hide("hidden");
  await other.session.open();
  assert.deepEqual([other.why(), other.asked], ["capacity", ["check", "getRun"]]);
});

test("research that was not sent when the page was hidden is never sent by Resume", async () => {
  for (const how of ["the check is cut off", "the check still ends well", "the check fails", "hidden twice"]) {
    const page = await withSetup();
    const slow = Promise.withResolvers<Checked>();
    page.clock.now += 31_000; // so the start has to wait for a check
    page.says.push(slow.promise);
    void page.control.startRun();
    await settle();
    assert.deepEqual([page.asked, at(page.control, "setup").starting], [["check"], true]);
    if (how !== "the check fails") page.session.hide("hidden");
    if (how === "the check still ends well") slow.resolve(page.good());
    else slow.reject(new DOMException("cut off", "AbortError"));
    await page.pass(MINUTE);
    if (how === "hidden twice") {
      const again = Promise.withResolvers<Checked>();
      page.says.push(again.promise);
      void page.session.open();
      page.session.hide("hidden");
      again.resolve(page.good());
      await settle();
    }
    await page.session.open();
    await settle();
    await page.pass(20_000);
    assert.deepEqual([page.why(), page.sent.length], ["open", 0], how);
    const { starting, unsure, error } = at(page.control, "setup");
    assert.ok(!starting && !unsure, how); // nothing went, so no run can be going
    assert.match(error!, /did not start. Viewing was paused/, how);
    await page.control.startRun(); // only when asked again
    assert.equal(page.sent.length, 1, how);
    at(page.control, "report");
  }
  // The sign-in changes while it waits. And a project is not saved either.
  const other = await withSetup();
  other.clock.now += 31_000;
  other.says.push(new Promise(() => {}));
  void other.control.startRun();
  await settle();
  other.session.heard({ mark: "b" });
  other.says.push(other.good("b"));
  await other.session.open();
  await settle();
  assert.deepEqual([other.sent.length, other.control.get()], [0, { step: "start" }]);

  const reading = await withSetup();
  reading.clock.now += 31_000;
  const cut = Promise.withResolvers<Checked>();
  reading.says.push(cut.promise);
  reading.control.write("Another app");
  void reading.control.readProject("Another app");
  await settle();
  reading.session.hide("hidden");
  cut.reject(new DOMException("cut off", "AbortError"));
  await reading.session.open();
  await settle();
  assert.ok(!reading.asked.includes("createProject"));
  assert.match(at(reading.control, "start").error!, /paused before that was done/);
  assert.equal(reading.control.draft(), "Another app");
  // Nor what is first asked for while the page is hidden.
  reading.session.hide("hidden");
  const late = assert.rejects(reading.session.guard(async () => assert.fail("it was sent"), { onPause: "finish" }), /paused/);
  await reading.session.open();
  await late;
});

test("Resume of a run is its one next check, and what that says counts", async () => {
  type Step = [string, Run | Error, (page: Awaited<ReturnType<typeof withSetup>>) => void, number];
  const steps: Step[] = [
    ["it still runs", run({ cost_usd: 0.2 }), ({ control }) => assert.equal(at(control, "running").run!.cost_usd, 0.2), 1],
    ["it is done", run({ status: "done", report }), ({ control }) => assert.ok(at(control, "report").setup), 0],
    ["it failed", run({ status: "failed" }), ({ control }) => assert.equal(at(control, "running").run!.status, "failed"), 0],
    ["its report is missing", run({ status: "done" }), ({ control }) => assert.match(at(control, "running").error!, /missing/), 0],
    ["it is gone", problem(404, "No such run"), ({ control }) => {
      const { error, run: left, setup } = at(control, "running");
      assert.match(error!, /could not be found/);
      assert.deepEqual([left, setup], [undefined, undefined]);
    }, 0],
  ];
  for (const first of ["not read yet", "read", "read, then offline"]) {
    for (const [what, news, check, more] of steps) {
      const why = `${first}, ${what}`;
      const early = Promise.withResolvers<Run>();
      const answers: (Run | Error | Promise<Run>)[] =
        first === "not read yet" ? [early.promise] : first === "read" ? [run()] : [run(), new TypeError("offline")];
      const page = await withSetup({
        getRun: async () => {
          const next = await (answers.shift() ?? run());
          if (next instanceof Error) throw next;
          return next;
        },
      });
      void page.control.startRun();
      await settle();
      if (first === "read, then offline") await page.wake();
      assert.equal(at(page.control, "running").offline, first === "read, then offline");
      page.session.hide("hidden");
      page.asked.length = 0;
      early.resolve(run({ cost_usd: 0.4 })); // too late to count
      await page.wake();
      await page.pass(MINUTE);
      assert.deepEqual(page.asked, [], why);

      const slow = Promise.withResolvers<Run>();
      answers.push(slow.promise);
      const opening = page.session.open();
      await page.wake();
      assert.deepEqual([page.asked, page.why()], [["check", "getRun"], "checking"], why); // not shown before it is read
      if (news instanceof Error) slow.reject(news);
      else slow.resolve(news);
      await opening;
      await settle();
      assert.deepEqual([page.asked, page.why()], [["check", "getRun"], "open"], why);
      check(page);
      if (page.control.get().step === "running") assert.equal(at(page.control, "running").offline, false);
      page.asked.length = 0;
      for (let n = 1; n < 4; n++) {
        await page.wake();
        assert.equal(page.asked.length, n * more, why); // one loop, or none
      }
      assert.equal(page.sent.length, 1);
    }
  }
});

test("a Resume of a run that is stopped halfway changes nothing, and the next one goes on", async () => {
  const slow = Promise.withResolvers<Run>();
  const answers: (Run | Error | Promise<Run>)[] = [run(), slow.promise, new TypeError("offline")];
  const page = await withSetup({
    getRun: async () => {
      const next = await (answers.shift() ?? run());
      if (next instanceof Error) throw next;
      return next;
    },
  });
  void page.control.startRun();
  await settle();
  page.session.hide("hidden");
  void page.session.open();
  await settle();
  page.session.hide("hidden"); // while the run is read
  slow.resolve(run({ status: "done", report }));
  await page.wake();
  assert.deepEqual([page.why(), at(page.control, "running").run!.status], ["hidden", "running"]);
  await page.session.open(); // no answer
  assert.equal(page.why(), "unchecked");
  page.asked.length = 0;
  await page.wake();
  await page.pass(60 * MINUTE);
  assert.deepEqual(page.asked, []);
  await page.session.open();
  assert.deepEqual([page.why(), page.asked], ["open", ["check", "getRun"]]);
  await page.wake();
  assert.equal(page.asked.length, 3);
  // Back to an empty page while the run is read, which then turns out to be gone.
  const lost = Promise.withResolvers<Run>();
  const reads = [run(), lost.promise];
  const gone = await withSetup({ getRun: async () => reads.shift()! });
  void gone.control.startRun();
  await settle();
  gone.session.hide("back");
  const opening = gone.session.open();
  await settle();
  gone.control.reset();
  lost.reject(problem(404, "No such run"));
  await opening;
  assert.deepEqual([gone.why(), gone.control.get()], ["open", { step: "start" }]);
  // The sign-in changes while the run is read.
  page.session.hide("hidden");
  answers.push(new Promise(() => {}));
  void page.session.open();
  await settle();
  page.session.heard({ mark: "b" });
  await settle();
  assert.deepEqual([page.why(), page.control.get(), page.sent.length], ["changed", { step: "start" }, 1]);
});

test("a run that is followed when capacity ends is hidden and asked about no more. Any other trouble passes", async () => {
  const page = await withSetup({}, [run(), asleep({ at: 5_000_000 }), asleep()]);
  void page.control.startRun();
  await settle();
  page.asked.length = 0;
  await page.wake();
  assert.deepEqual(page.session.get(), { state: "paused", why: "capacity", at: 5_000_000 });
  for (let n = 0; n < 5; n++) {
    await page.wake();
    await page.pass(10 * MINUTE);
  }
  assert.deepEqual(page.asked, ["getRun"]);
  await page.session.open(); // still none, and the check itself went well
  await page.wake();
  assert.deepEqual([page.why(), page.asked], ["capacity", ["getRun", "check", "getRun"]]);
  await page.session.open();
  assert.equal(at(page.control, "report").runId, "r1");
  assert.equal(page.sent.length, 1);

  for (const trouble of [problem(503, "Too many people are asking"), problem(502, "No answer"), problem(429, "Too many"), new TypeError("offline")]) {
    const other = await withSetup({}, [run(), trouble, trouble]);
    void other.control.startRun();
    await settle();
    await other.wake();
    await other.wake();
    assert.deepEqual([other.why(), at(other.control, "running").offline], ["open", true]);
    await other.wake();
    at(other.control, "report");
  }

  // A start is asked for once, also when there is no capacity for it.
  let starts = 0;
  const start = await withSetup({ startRun: async () => (starts++, Promise.reject(asleep())) });
  void start.control.startRun();
  await settle();
  assert.equal(start.why(), "capacity");
  await start.session.open();
  await start.pass(20_000);
  assert.deepEqual([starts, at(start.control, "setup").starting], [1, false]);
});

test("a draft is as private as a report", async () => {
  for (const [said, why, left] of [
    [problem(412, "Your sign-in changed"), "changed", ""],
    [{ mark: "b", lasts: MINUTE }, "changed", ""],
    [problem(401, "Sign in again"), "signed out", ""],
    [problem(403, "You are not a member"), "not a member", ""],
    [new TypeError("offline"), "unchecked", "A's draft."],
    [asleep(), "capacity", "A's draft."],
  ] as const) {
    const page = tab(); // the only thing on it, and no other tab tells it anything
    await page.session.open();
    page.asked.length = 0;
    page.control.write("A's draft");
    page.says.push(page.good(), page.good(), said);
    for (let n = 0; n < 89; n++) {
      await page.pass(1000);
      page.session.touch(); // whoever goes on typing
    }
    assert.deepEqual([page.why(), page.asked.length, page.session.isWatched()], ["open", 2, true]);
    page.control.write("A's draft.");
    await page.pass(1000);
    assert.deepEqual([page.why(), page.control.draft()], [why, left]);
    await page.pass(60 * MINUTE);
    assert.equal(page.asked.length, 3);
  }
  // Without an answer it lasts no longer than anything else, and neither after sleep or for ever.
  const slow = tab();
  await slow.session.open();
  slow.control.write("A's draft");
  slow.says.push(new Promise(() => {}));
  await slow.pass(44_000);
  assert.equal(slow.why(), "open");
  await slow.pass(1000);
  assert.equal(slow.why(), "unchecked");
  for (const [away, why] of [[45_000, "unchecked"], [5 * MINUTE, "idle"]] as const) {
    const page = tab();
    await page.session.open();
    page.control.write("A's draft");
    await page.pass(1000);
    page.asked.length = 0;
    page.clock.now += away;
    page.session.tick();
    assert.deepEqual([page.why(), page.asked], [why, []]);
  }
});

test("a link to an earlier run, or an error, is not an empty page", async () => {
  for (const kept of ["the link", "the error"]) {
    for (const [said, why, stays] of [
      [undefined, "open", true],
      [problem(412, "Your sign-in changed"), "changed", false],
      [problem(401, "Sign in again"), "signed out", false],
      [problem(403, "You are not a member"), "not a member", false],
      [new TypeError("offline"), "unchecked", true],
    ] as const) {
      const projects = [report.project]; // the second cannot be read
      const createProject = async () => projects.pop() ?? Promise.reject(problem(422, "Nothing was found in A's project"));
      const page = await withSetup({ createProject }, [run()]);
      if (kept === "the link") {
        void page.control.startRun();
        await settle();
        page.control.leave("?run=r1"); // as page.tsx does for Back
        page.control.reset();
      } else {
        page.control.write("A's project");
        await page.control.readProject("A's project");
      }
      page.control.write("Another");
      page.control.write(""); // all else that could be seen is gone by hand
      const left = () => page.control.earlier() || (page.control.get() as { error?: string }).error;
      assert.deepEqual([page.control.get().step, !!left()], ["start", true]);
      page.asked.length = 0;
      if (said) page.says.push(said);
      await page.pass(30_000);
      assert.deepEqual([page.why(), !!left(), page.asked], [why, stays, ["check"]], `${kept}, ${why}`);
      page.session.hide("hidden");
      if (stays && !said) assert.equal(page.why(), "hidden");
      page.asked.length = 0;
      await page.pass(60 * MINUTE);
      assert.deepEqual(page.asked, []);
      if (!stays) continue;
      // Another tab says it is over.
      page.session.heard({ over: "a" });
      assert.deepEqual([page.why(), !!left()], ["changed", false]);
    }
  }
});

test("the first words on a page that was empty for long are hidden until a real check says yes", async () => {
  async function empty(lasts = MINUTE, away = 60 * MINUTE) {
    const page = tab();
    page.says.push(page.good("a", lasts));
    await page.session.open();
    page.asked.length = 0;
    await page.pass(away);
    assert.deepEqual([page.why(), page.asked, page.session.isWatched()], ["open", [], false]);
    page.session.touch();
    return page;
  }
  for (const [lasts, away] of [[MINUTE, 60 * MINUTE], [MINUTE, 45_000], [12_000, 12_000]]) {
    for (const [said, why, left] of [
      [undefined, "open", "New"],
      [problem(412, "Your sign-in changed"), "changed", ""],
      [problem(401, "Sign in again"), "signed out", ""],
      [asleep(), "capacity", "New"],
      [new TypeError("offline"), "unchecked", "New"],
    ] as const) {
      const page = await empty(lasts, away);
      const answer = Promise.withResolvers<Checked>();
      page.says.push(answer.promise);
      const seen: string[] = [];
      page.session.subscribe(() => seen.push(page.why()));
      page.control.write("N");
      assert.deepEqual([page.why(), page.asked], ["checking", ["check"]]); // before anything is painted
      page.control.write("New");
      await page.pass(20_000);
      assert.deepEqual([page.why(), page.asked], ["checking", ["check"]]);
      if (said) answer.reject(said);
      else answer.resolve(page.good());
      await settle();
      assert.deepEqual([seen, page.control.draft()], [["checking", why], left]);
      await page.pass(9000);
      assert.deepEqual([page.why(), page.asked.length], [why, 1]);
    }
  }
  // Hidden while it waits.
  const hidden = await empty();
  const late = Promise.withResolvers<Checked>();
  hidden.says.push(late.promise);
  hidden.control.write("New");
  hidden.session.hide("hidden");
  late.resolve(hidden.good());
  await hidden.pass(MINUTE);
  assert.deepEqual([hidden.why(), hidden.asked, hidden.control.draft()], ["hidden", ["check"], "New"]);
  // Hidden and resumed while it waits: the check that was cut off neither opens the page nor stops Resume.
  const twice = await empty();
  const [first, second] = [Promise.withResolvers<Checked>(), Promise.withResolvers<Checked>()];
  twice.says.push(first.promise, second.promise);
  twice.control.write("New");
  twice.session.hide("hidden");
  const opening = twice.session.open();
  first.resolve(twice.good());
  await settle();
  assert.equal(twice.why(), "checking");
  second.resolve(twice.good());
  await opening;
  assert.deepEqual([twice.why(), twice.control.draft()], ["open", "New"]);
  // Nor does one from before a pause that ends only now, when the page has been empty since.
  const old = Promise.withResolvers<Checked>();
  twice.says.push(old.promise);
  await twice.pass(31_000);
  twice.session.hide("hidden");
  await twice.session.open();
  twice.control.write("");
  await twice.pass(60 * MINUTE);
  twice.session.touch();
  twice.control.write("Newer");
  old.resolve(twice.good());
  await settle();
  assert.equal(twice.why(), "unchecked");
  // Typed while the last check still holds: seen, and for no longer than that check allows.
  for (const [lasts, left] of [[MINUTE, 5000], [42_000, 2000]]) {
    const page = await empty(lasts, 40_000);
    page.says.push(new Promise(() => {}));
    page.control.write("New");
    await page.pass(left - 1000);
    assert.equal(page.why(), "open");
    await page.pass(1000);
    assert.deepEqual([page.why(), page.asked], ["unchecked", ["check"]]);
  }
  // What is asked for first, waits for that same check.
  for (const [ask, call] of [["openDemo", "getReport"], ["readProject", "createProject"]] as const) {
    const page = await empty();
    const answer = Promise.withResolvers<Checked>();
    page.says.push(answer.promise);
    void page.control[ask]("An app");
    await page.pass(5000);
    assert.deepEqual([page.why(), page.asked], ["checking", ["check"]]);
    answer.resolve(page.good());
    await settle();
    assert.deepEqual([page.why(), page.asked.slice(0, 2)], ["open", ["check", call]]);
    // Empty again, it is quiet again.
    page.control.reset();
    page.control.write("");
    page.asked.length = 0;
    await page.pass(60 * MINUTE);
    assert.deepEqual([page.why(), page.asked], ["open", []]);
  }
});

test("only for the first words can their box stay, and what is typed on in it is kept or dropped as they are", async () => {
  async function pending() {
    const page = tab();
    await page.session.open();
    await page.pass(60 * MINUTE);
    page.session.touch();
    page.asked.length = 0;
    const answer = Promise.withResolvers<Checked>();
    page.says.push(answer.promise);
    page.control.write("d");
    assert.deepEqual(page.session.get(), { state: "checking", first: true });
    return { ...page, answer };
  }
  /** One key or paste at the end of the dots. */
  const add = ({ control }: Awaited<ReturnType<typeof tab>>, more: string) => {
    const value = dots(control.draft()) + more;
    control.write(edited(control.draft(), value, value.length, [...control.draft()].length));
  };
  for (const [said, why, left] of [
    [undefined, "open", "draft and a paste"],
    [problem(412, "Your sign-in changed"), "changed", ""],
    [problem(401, "Sign in again"), "signed out", ""],
    [new TypeError("offline"), "unchecked", "draft and a paste"],
    [asleep(), "capacity", "draft and a paste"],
  ] as const) {
    const page = await pending();
    for (const more of [..."raft", " and a paste"]) {
      add(page, more);
      await page.doze(500);
    }
    assert.deepEqual([page.why(), page.asked], ["checking", ["check"]]); // one, however much is typed
    if (said) page.answer.reject(said);
    else page.answer.resolve(page.good());
    await settle();
    assert.deepEqual([page.why(), page.control.draft(), page.control.get()], [why, left, { step: "start" }]);
  }
  // Cleared by hand while it waits: a yes leaves an empty page, which is quiet, and the next first words wait again.
  const cleared = await pending();
  cleared.control.write(edited("d", "", 0, 0));
  cleared.answer.resolve(cleared.good());
  await settle();
  assert.deepEqual([cleared.why(), cleared.control.draft(), cleared.session.due()], ["open", "", undefined]);
  cleared.asked.length = 0;
  await cleared.doze(60 * MINUTE);
  assert.deepEqual([cleared.why(), cleared.asked], ["open", []]);
  cleared.session.touch();
  cleared.says.push(new Promise(() => {}));
  cleared.control.write("n");
  assert.deepEqual(cleared.session.get(), { state: "checking", first: true });
  // An input method cannot go on over dots, so that ends in a pause that keeps the words.
  const typing = await pending();
  typing.session.hide("typing", true);
  typing.answer.resolve(typing.good());
  await settle();
  assert.deepEqual([typing.why(), typing.control.draft(), typing.asked], ["typing", "d", ["check"]]);
  await typing.session.open();
  assert.deepEqual([typing.why(), typing.control.draft()], ["open", "d"]);
  // Any other check hides all of the page.
  assert.deepEqual(tab().session.get(), { state: "checking" });
  void typing.session.hide("hidden");
  typing.says.push(new Promise(() => {}));
  void typing.session.open();
  assert.deepEqual(typing.session.get(), { state: "checking" });
});

test("an edit of the dots is the same edit of the words", () => {
  const cut = (text: string, from: number, to?: number) => [...text].slice(from, to).join("");
  const words = ["a", "é", "👩‍🚀", "\n", "two words", "https://a.example", "", "• one"];
  let draft = "";
  for (let n = 1, seed = 1; n < 3000; n++) {
    const next = (below: number) => (seed = (seed * 48271) % 2147483647) % below;
    const size = [...draft].length;
    const from = next(size + 1);
    const to = Math.min(size, from + (n % 3 ? 0 : next(4))); // a key, a selection that is replaced, or cut
    const added = words[next(words.length)];
    const value = cut(dots(draft), 0, from) + added + cut(dots(draft), to);
    const expected = cut(draft, 0, from) + added + cut(draft, to);
    // Backspace takes the letter before the caret: nothing was selected then.
    const caret = !added && to === from + 1 && n % 2 ? to : from;
    draft = edited(draft, value, from + added.length, caret);
    assert.equal(draft, expected);
    if (size > 60) draft = "";
  }
  assert.equal(edited("ABC", "•cost", 5, 0), "•cost"); // all of it, for a line of a list
  assert.equal(edited("ABC", "all new", 7, 3), "all new"); // by a script, which selects nothing
  assert.equal(dots("a👍b"), "•••");
});

test("five minutes with tokens of a minute, each replaced after 45 seconds, take ten checks after the first", async () => {
  const page = tab();
  let born = page.clock.now;
  const checks: number[] = [];
  const began = page.clock.now;
  /** As Clerk's script does it. A check sees the token that the browser has then. */
  const next = () => {
    checks.push((page.clock.now - began) / 1000);
    if (page.clock.now - born >= 45_000) born = page.clock.now;
    return page.good("a", MINUTE - (page.clock.now - born) - 1000); // as `checkSession` counts it
  };
  page.says.shift = () => next();
  void page.control.resume("r1");
  await page.session.open();
  at(page.control, "report");
  await page.pass(5 * MINUTE - 1000);
  assert.equal(page.why(), "open");
  assert.deepEqual(checks, [0, 30, 54, 84, 108, 138, 162, 192, 216, 246, 270]);
  await page.pass(1000);
  assert.equal(page.why(), "idle");
  await page.pass(60 * MINUTE);
  assert.equal(checks.length, 11);
});

test("a report that is no longer theirs is gone after Resume", async () => {
  const page = await withReport({}, [run({ status: "done", report }), problem(404, "No such run")]);
  page.session.hide("hidden");
  await page.session.open();
  const { run: left, error } = at(page.control, "running");
  assert.equal(left, undefined);
  assert.match(error!, /could not be found/);
});

test("signed out, no longer a member or another sign-in: nothing of the last one stays", async () => {
  for (const [said, why] of [
    [problem(401, "Sign in again"), "signed out"],
    [problem(403, "You are not a member"), "not a member"],
    [problem(412, "Your sign-in changed"), "changed"],
    [{ mark: "b", lasts: MINUTE }, "changed"], // the page's own look, if the server did not
  ] as const) {
    for (const when of ["shown", "on Resume"]) {
      const page = await withReport();
      Object.assign(page.storage, { "scenario:a:r1:x": "A", "chart:a:r1": "A", "scenario:r1:x": "old", "chart:r1": "old", theme: "dark" });
      page.control.write("A's draft");
      page.says.push(said);
      if (when === "shown") await page.pass(30_000);
      else {
        page.session.hide("hidden"); // it was revoked just before Resume
        await page.session.open();
      }
      assert.equal(page.why(), why);
      assert.deepEqual(page.asked, ["check"]);
      assert.deepEqual([page.control.get(), page.control.draft()], [{ step: "start" }, ""]);
      assert.deepEqual({ ...page.storage }, { theme: "dark" });
      assert.deepEqual(page.told, [{ mark: "a" }, { over: "a" }]);
      assert.equal(page.session.mark(), undefined);
      await page.pass(60 * MINUTE);
      assert.equal(page.asked.length, 1);

      page.says.push(page.good("b"));
      await page.session.open();
      assert.deepEqual([page.why(), page.session.mark(), page.control.get()], ["open", "b", { step: "start" }]);
    }
  }
});

test("a refusal of any call ends it, not only of a check", async () => {
  const page = await withReport({ getReport: async () => Promise.reject(problem(401, "Sign in again")) });
  void page.control.openDemo();
  await settle();
  assert.deepEqual([page.why(), page.control.get()], ["signed out", { step: "start" }]);
});

test("what a tab kept is only for the same sign-in, also after a reload", async () => {
  const page = tab();
  Object.assign(page.storage, { "scenario:a:r1:x": "A", "scenario:b:r1:x": "B", "chart:r1": "old", "chart:a:r1": "A" });
  await page.session.open();
  assert.deepEqual({ ...page.storage }, { "scenario:a:r1:x": "A", "chart:a:r1": "A" });
});

test("the other tabs are told, and forget at once, also when they are hidden", async () => {
  const second = await withReport();
  const third = await withReport();
  const page = await withReport({}, [], [second.session, third.session]);
  third.session.hide("hidden");
  second.control.write("A's draft");
  page.says.push(problem(401, "Sign in again"));
  await page.pass(30_000);
  for (const other of [second, third]) {
    assert.deepEqual([other.why(), other.control.get(), other.control.draft()], ["changed", { step: "start" }, ""]);
    assert.deepEqual([other.asked, other.told], [[], [{ mark: "a" }]]); // and do not pass it on
  }
  // Someone else signs in, in a new tab. Another tab of the same sign-in changes nothing.
  const mine = await withReport();
  await tab({}, [], [mine.session]).session.open();
  assert.equal(mine.why(), "open");
  const theirs = tab({}, [], [mine.session]);
  theirs.says.push(theirs.good("b"));
  await theirs.session.open();
  assert.deepEqual([mine.why(), mine.control.get()], ["changed", { step: "start" }]);
  mine.session.heard({ mark: "c" }); // it is about nobody now
  assert.equal(mine.why(), "changed");
});

test("an answer that comes after the sign-in changed is never shown", async () => {
  const late = Promise.withResolvers<Report>();
  const page = await withReport({ getReport: () => late.promise });
  void page.control.openDemo();
  await settle();
  assert.deepEqual(page.asked, ["getReport"]);
  page.session.heard({ mark: "b" });
  page.says.push(page.good("b"));
  await page.session.open();
  late.resolve(report);
  await settle();
  assert.deepEqual([page.why(), page.control.get()], ["open", { step: "start" }]);
});

test("what was asked for one person is not sent or answered for the next, also when nobody cuts it off", async () => {
  const page = await withReport();
  const late = Promise.withResolvers<string>();
  const sent = page.session.guard(() => late.promise, { onPause: "finish" });
  await settle();
  page.session.hide("hidden");
  const waiting = page.session.guard(async () => assert.fail("it was sent"), { onPause: "again" });
  page.session.heard({ mark: "b" });
  page.says.push(page.good("b"));
  const both = Promise.all([sent, waiting].map((call) => assert.rejects(call, { name: "AbortError" })));
  await page.session.open();
  assert.equal(page.why(), "open");
  late.resolve("A's");
  await both;
});

test("a read is cut off by hiding and asked again after Resume. A late answer counts for nothing", async () => {
  const answers = [Promise.withResolvers<Report>(), Promise.withResolvers<Report>()];
  let n = 0;
  const page = tab({ getReport: () => answers[n++].promise });
  await page.session.open();
  void page.control.openDemo();
  await settle();
  page.session.hide("hidden");
  answers[0].resolve({ ...report, id: "late" });
  await settle();
  assert.deepEqual([at(page.control, "reading").what, n], ["demo", 1]);
  await page.session.open();
  await settle();
  answers[1].resolve(report);
  await settle();
  assert.equal(at(page.control, "report").report.id, report.id);
});

test("a start in doubt is kept for its own sign-in, and never sent again by itself", async () => {
  const { startRun, starts } = answering(lost(), lost(), lost(), "r1", lost(), lost());
  const page = await withSetup({ startRun });
  const start = async () => (void page.control.startRun(), settle());
  await start();
  for (const why of ["hidden", "idle", "unchecked"] as const) {
    page.session.hide(why);
    await page.pass(10 * MINUTE);
    await page.session.open(); // Resume
    await page.pass(20_000);
    assert.equal(starts.length, 1, why);
  }
  await start();
  assert.deepEqual(starts[1], starts[0]);

  // Neither the key nor the project is where another person, or a reload, could find it.
  assert.doesNotMatch(JSON.stringify([page.storage, page.told, page.asked]), new RegExp(`${starts[0].key}|${report.project.id}`));

  const ends = [
    () => page.session.heard({ mark: "b" }),
    () => (page.says.push(problem(401, "Sign in first")), page.pass(MINUTE)),
    () => page.control.reset(),
  ];
  for (const [i, end] of ends.entries()) {
    const sent = starts.length;
    await end();
    assert.deepEqual(page.control.get(), { step: "start" });
    await page.control.startRun();
    if (page.why() !== "open") await page.session.open();
    await page.control.readProject("An app"); // the same project, and the same inputs
    assert.deepEqual([startToRepeat(at(page.control, "setup").setup), !!at(page.control, "setup").unsure], [undefined, false]);
    assert.equal(starts.length, sent);
    await start();
    assert.equal(new Set(starts.map((s) => s.key)).size, i + 2);
    if (page.control.get().step === "report") page.control.back();
  }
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

test("a start that was sent before the page was hidden is not lost, sent twice or followed unseen", async () => {
  const accepted = Promise.withResolvers<Run>();
  let starts = 0;
  const page = tab({ startRun: () => (starts++, accepted.promise) });
  await page.session.open();
  await page.control.readProject("An app");
  void page.control.startRun();
  await settle();
  page.session.hide("hidden");
  page.asked.length = 0;
  accepted.resolve(run());
  await page.pass(60 * MINUTE);
  assert.deepEqual([page.asked, at(page.control, "setup").starting], [[], true]);
  await page.session.open();
  await settle();
  assert.equal(at(page.control, "report").runId, "r1");
  assert.equal(starts, 1);
  assert.deepEqual(page.asked.slice(-2), ["getSizes", "getRun"]); // all that is shown was read after Resume

  // No answer came, so nobody knows. It says so, and never starts another by itself.
  const lost = Promise.withResolvers<Run>();
  const unsure = tab({ startRun: () => (starts++, lost.promise) });
  await unsure.session.open();
  await unsure.control.readProject("An app");
  void unsure.control.startRun();
  await settle();
  unsure.session.hide("hidden");
  lost.reject(new TypeError("Failed to fetch"));
  await settle();
  await unsure.session.open();
  await unsure.pass(20_000);
  assert.deepEqual([at(unsure.control, "setup").unsure, at(unsure.control, "setup").starting, starts], [true, false, 2]);

  // For another person its answer is thrown away.
  const other = Promise.withResolvers<Run>();
  const gone = tab({ startRun: () => other.promise });
  await gone.session.open();
  await gone.control.readProject("An app");
  void gone.control.startRun();
  await settle();
  gone.session.heard({ mark: "b" });
  other.resolve(run());
  gone.says.push(gone.good("b"));
  await gone.session.open();
  await settle();
  assert.deepEqual(gone.control.get(), { step: "start" });
});

test("reading a project stops when the page is hidden, and its late answer is not kept", async () => {
  const late = Promise.withResolvers<Report["project"]>();
  const page = tab({ createProject: () => late.promise });
  await page.session.open();
  page.control.write("An app");
  void page.control.readProject("An app");
  await settle();
  page.session.hide("hidden");
  late.resolve(report.project);
  await settle();
  assert.match(at(page.control, "start").error!, /paused before that was done/); // so already before Resume
  page.asked.length = 0;
  await page.session.open();
  await settle();
  assert.deepEqual([page.asked, page.control.draft()], [["check"], "An app"]);
});

test("a token that ran out hides everything and keeps it. That is no sign-out", async () => {
  for (const [over, why, draft] of [["a", "unchecked", "A's draft"], ["b", "signed out", ""]]) {
    const page = await withReport();
    page.control.write("A's draft");
    page.says.push(Object.assign(problem(401, "Sign in first"), { over }));
    await page.pass(30_000);
    assert.deepEqual([page.why(), page.control.draft()], [why, draft]);
    assert.equal(page.told.length, over === "a" ? 1 : 2);
    await page.session.open();
    assert.equal(page.control.get().step, over === "a" ? "report" : "start");
  }
});

test("tabs that all hear each other end after one word from each", async () => {
  const all: { heard(m: Message): void }[] = [];
  const pages = [await withReport({}, [], all), await withReport({}, [], all), await withReport({}, [], all)];
  let heard = 0;
  all.push(...pages.map(({ session }) => ({ heard: (m: Message) => (heard++, session.heard(m)) })));
  pages[0].says.push(problem(401, "Sign in again"));
  await pages[0].pass(30_000);
  assert.deepEqual([heard, pages.map((p) => p.why())], [3, ["signed out", "changed", "changed"]]);
  for (const page of pages) {
    page.says.push(page.good("b"));
    await page.session.open();
  }
  await settle();
  assert.deepEqual([heard, pages.map((p) => p.why())], [12, ["open", "open", "open"]]);
});

test("looking at the clock before each frame changes nothing on the page until it must", async () => {
  const page = await withReport();
  let changes = 0;
  page.session.subscribe(() => changes++);
  page.control.subscribe(() => changes++);
  for (let frame = 1; frame < 5 * 60 * 60; frame++) {
    page.clock.now += 1000 / 60;
    page.session.tick();
    if (frame % 60 === 0) await settle();
  }
  // One each 30 seconds, as every answer here comes with a new token.
  assert.deepEqual([changes, page.asked.length, page.session.isWatched()], [0, 9, true]);
  page.clock.now += 1000;
  page.session.tick();
  assert.deepEqual([changes, page.why(), page.session.isWatched()], [1, "idle", false]); // and the frames end
});

test("only the Worker's own word means that there is no capacity", async () => {
  const real = globalThis.fetch;
  try {
    for (const [headers, capacity] of [[{ "x-no-capacity": "1" }, true], [{ "retry-after": "30" }, false]] as const) {
      globalThis.fetch = async () => Response.json({ detail: "Not now" }, { status: 503, headers });
      for (const call of [() => getRun("r1"), () => checkSession("a")]) await assert.rejects(call, { status: 503, capacity });
    }
  } finally {
    globalThis.fetch = real;
  }
});

test("every call says which sign-in it is for, and none leaves a hidden page", async () => {
  const real = globalThis.fetch;
  const seen: [string, unknown, Record<string, unknown>][] = [];
  globalThis.fetch = async (url, init) => {
    const sent = init?.body ? JSON.parse(String(init.body)) : {};
    seen.push([String(url), (init?.headers as Record<string, string>)["x-session-mark"], sent]);
    return Response.json({ id: "r9", events: [], cost_usd: 1 });
  };
  const page = tab();
  await page.session.open();
  guardWith(page.session.guard);
  try {
    const { inputs } = report.decision;
    await getRun("r1");
    await decide("r1", inputs);
    await getHints("r1", inputs, report.sizes, 0);
    assert.deepEqual(seen.map(([url, mark]) => [url, mark]), [["/api/runs/r1", "a"], ["/api/decide", "a"], ["/api/decide", "a"]]);
    const [, first, hints] = seen.map(([, , sent]) => sent);
    assert.deepEqual(hints, { ...first, turn: Number(first.turn) + 1, hints: { sizes: report.sizes, page: 0 } });
    assert.match(String(first.tab), /^[0-9a-f-]{36}$/);
    // Of an accepted start only its id is kept.
    assert.deepEqual(await startRun({} as StartRequest, crypto.randomUUID()), { id: "r9" });
    seen.pop();
    page.control.write("a draft");
    page.session.hide("hidden");
    const stop = new AbortController();
    const waiting = decide("r1", inputs, stop.signal);
    await settle();
    assert.equal(seen.length, 3);
    stop.abort();
    await assert.rejects(waiting, { name: "AbortError" });
  } finally {
    globalThis.fetch = real;
    guardWith((work, { signal }) => work(undefined, signal ?? new AbortController().signal));
  }
});

test("a service that is starting is asked again by itself, four times, and only while the page is seen", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  let seen = true;
  const page: Awaited<ReturnType<typeof withSetup>> = await withSetup({
    startRun: async () => Promise.reject(starting()),
  });
  const starting = () => asleep({ at: page.clock.now + 5000 });
  const retry = retryStart(page.session, () => seen, () => page.clock.now);
  page.session.subscribe(retry.look);
  const pass = async (ms = 5000) => (t.mock.timers.tick(ms), await settle());
  const checks = () => page.asked.filter((call) => call === "check").length;

  void page.control.startRun(); // refused, as nothing runs yet
  await settle();
  assert.deepEqual([page.why(), retry.trying()], ["capacity", true]);
  page.says.push(...Array.from({ length: 4 }, starting));
  await pass(4999);
  assert.equal(checks(), 0); // not before it said
  await pass(1);
  assert.equal(checks(), 1);
  for (let more = 0; more < 6; more++) await pass();
  assert.deepEqual([checks(), page.why(), retry.trying()], [4, "capacity", false]); // then the button is left
  assert.deepEqual(page.asked.filter((call) => call !== "check"), ["startRun"]); // no try started research

  await page.session.open(); // a press, which opens it
  await settle(); // and the refusal reaches the setup
  assert.deepEqual([page.why(), retry.trying()], ["open", true]);

  // Not while nobody sees it, and at once when it is seen again after its time.
  seen = false;
  void page.control.startRun();
  await settle();
  assert.equal(page.why(), "capacity");
  page.asked.length = 0;
  await pass();
  assert.equal(checks(), 0);
  page.clock.now += 5000;
  seen = true;
  retry.look(); // as page.tsx does when the page is seen
  await pass(1);
  assert.deepEqual([checks(), page.why()], [1, "open"]);

  // A press while it waits is the only check.
  void page.control.startRun();
  await settle();
  assert.equal(page.why(), "capacity");
  page.asked.length = 0;
  page.says.push(new Promise<Checked>(() => {}));
  void page.session.open();
  await pass();
  assert.equal(checks(), 1);

  // Never for another reason of a pause, also with a time, and never after a sign-out.
  for (const signsOut of [false, true]) {
    const other = await withSetup();
    const again = retryStart(other.session, () => true, () => other.clock.now);
    other.session.subscribe(again.look);
    other.session.hide("idle");
    const late = { at: other.clock.now + 5000 };
    other.says.push(signsOut ? asleep(late) : Object.assign(problem(429, "Too often"), late));
    await other.session.open();
    assert.equal(other.why(), signsOut ? "capacity" : "unchecked");
    if (signsOut) other.session.leave();
    other.asked.length = 0;
    await pass();
    assert.deepEqual(other.asked, []);
  }
});
