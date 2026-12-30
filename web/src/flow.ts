// From a link to a report: start, reading, setup, running, report. No React here, so tests can
// walk through every step. Each new action cancels the one before it.
import type {
  Category,
  Metric,
  Need,
  Product,
  Project,
  ProjectSource,
  Report,
  Run,
  Size,
  StartRequest,
} from "./api";
import { needEdits, wait } from "./api.ts";
import { ABOUT } from "./categories/index.ts";
import { isOlder, listen, LONGEST_RUN_MS, remainingOf, revisionOf, type Known, type Watch } from "./live.ts";

export type Setup = {
  project: Project;
  /** The person's edits. `project.needs` keeps what was found. */
  needs: Need[];
  /** The kinds of tool there is something to choose from. */
  categories: Category[];
  category: Category;
  /** One for each size, with the amounts of every category and the person's edits. `startSizes` keeps the starting amounts. */
  sizes: Size[];
  startSizes: Size[];
  size: Size["name"];
  products: { state: "loading" } | { state: "failed"; why: string } | { state: "ready"; list: Product[] };
  /** Left out by the person, for each category. */
  skipped: string[];
  fromRun?: string;
  /** Starts that got no clear answer, including a reload during a start. */
  unanswered?: Start[];
};

/** One start that the person asked for, as it was sent. */
export type Start = { key: string; request: StartRequest };

type Step =
  | { step: "start"; error?: string }
  | { step: "reading"; what: "project" | "demo"; projectId?: string }
  | {
      step: "setup";
      setup: Setup;
      starting: boolean;
      error?: string;
      /** The last start got no clear answer, so a run may be going that this page cannot see. */
      unsure?: boolean;
    }
  | {
      step: "running";
      runId: string;
      run?: Run;
      /** Missing after the page was reloaded in the middle of a run. */
      setup?: Setup;
      /** The last check for news failed. The run itself goes on. */
      offline: boolean;
      error?: string;
      /** The API says there is no such run. */
      gone?: boolean;
    }
  | { step: "report"; report: Report; runId?: string; setup?: Setup };

export type Flow = Step & { replacing?: "project" | "setup" | "demo"; readError?: string; openError?: string };

/** Leaving during a POST can lose the only copy of the run ID. */
export function busy(flow: Flow): boolean {
  return !!flow.replacing || flow.step === "reading" || (flow.step === "setup" && flow.starting) ||
    (flow.step === "running" && !flow.error && (!flow.run || flow.run.status === "running"));
}

export type FlowApi = {
  getProject(id: string, signal: AbortSignal): Promise<Project>;
  createProject(source: ProjectSource, signal: AbortSignal): Promise<Project>;
  getSizes(projectId: string, category: Category, signal: AbortSignal): Promise<Size[]>;
  getCategories(signal: AbortSignal): Promise<Category[]>;
  getProducts(category: Category, signal: AbortSignal): Promise<Product[]>;
  startRun(request: StartRequest, key: string, signal: AbortSignal): Promise<Pick<Run, "id">>;
  getRun(id: string, signal: AbortSignal): Promise<Run>;
  getReport(id: string, signal: AbortSignal): Promise<Report>;
  /** Only tests have one. Without it a run is asked about every two seconds. */
  watch?: Watch;
};

const POLL_MS = 2000; // two open tabs stay within the API's calls of a minute
const SLOWEST_POLL_MS = 8000;
const LONGEST_SILENCE_MS = 10_000; // from a source of news, before a run is read anyway

/** A GitHub link, a site or a description. The API checks links properly. */
export function toSource(text: string): ProjectSource {
  const clean = text.trim();
  if (/^(https?:\/\/)?(www\.)?github\.com\/\S+$/i.test(clean)) {
    return { kind: "github", text: withScheme(clean) };
  }
  // "Node.js" is a word, not a site.
  const bare = /^[\w-]+(\.[\w-]+)*\.[a-z]{2,}(:\d+)?(\/\S*)?$/i.test(clean) && !/\.js$/i.test(clean);
  if (bare || /^https?:\/\/\S+$/i.test(clean)) return { kind: "site", text: withScheme(clean) };
  return { kind: "description", text: clean };
}

function withScheme(link: string): string {
  return /^https?:\/\//i.test(link) ? link : `https://${link}`;
}

export function chosen(setup: Setup): Product[] {
  if (setup.products.state !== "ready") return [];
  return setup.products.list.filter((p) => !setup.skipped.includes(p.id));
}

/** Every size with only the amounts of the chosen category, as a run and its report hold them. */
export function sizesFor({ sizes, category }: Setup): Size[] {
  return sizes.map((size) => ({
    ...size,
    usage: Object.fromEntries(ABOUT[category].amounts.map((m) => [m, size.usage[m]])) as Size["usage"],
  }));
}

/** Other starting amounts, as each kind of tool has its own. What the person changed stays. */
function startFrom({ sizes, startSizes }: Setup, start: Size[]): Pick<Setup, "sizes" | "startSizes"> {
  const named = (list: Size[], size: Size) => list.find((s) => s.name === size.name)!.usage;
  return {
    startSizes: start,
    sizes: start.map((size) => {
      const [mine, before] = [named(sizes, size), named(startSizes, size)];
      const kept = (Object.keys(size.usage) as Metric[]).filter(
        (m) => mine[m].value !== before[m].value || mine[m].low !== before[m].low || mine[m].high !== before[m].high,
      );
      return { ...size, usage: { ...size.usage, ...Object.fromEntries(kept.map((m) => [m, mine[m]])) } };
    }),
  };
}

function toRequest(setup: Setup): StartRequest {
  return {
    project_id: setup.project.id,
    needs: needEdits(setup.needs),
    category: setup.category,
    size: sizesFor(setup).find((s) => s.name === setup.size)!,
    product_ids: chosen(setup).map((p) => p.id),
  };
}

/** The same for the same inputs, in whatever order they come. */
const inAnyOrder = (request: StartRequest) =>
  JSON.stringify(request, (_, value) => {
    if (Array.isArray(value)) return [...value].sort((a, b) => (JSON.stringify(a) < JSON.stringify(b) ? -1 : 1));
    return value && typeof value === "object" ? Object.fromEntries(Object.entries(value).sort()) : value;
  });

/** The start without a clear answer that these very inputs were sent with. To ask for it again can never
 *  begin a second run. With any other inputs it is another start, which can. */
export function startToRepeat(setup: Setup): Start | undefined {
  if (!setup.unanswered?.length) return undefined;
  const now = inAnyOrder(toRequest(setup));
  return setup.unanswered.find((start) => inAnyOrder(start.request) === now);
}

const words = (error: unknown) => (error instanceof Error ? error.message : "Something went wrong.");
const statusOf = (error: unknown) => (error as { status?: number }).status;

/** The API's reasons for a link that reaches nothing we may read, as `projects/` words them. */
const NOT_OPEN = /project is private|private or does not exist|could not be found|link is not valid|not a link to a GitHub|with error (401|403|404|410)\./;

/** Why a project was not read. The API says other reasons in whole sentences. */
function unread(error: unknown) {
  const said = words(error);
  if (statusOf(error) === 422 && NOT_OPEN.test(said))
    return "We couldn’t read that project. It may be private, or the link may be wrong.";
  return said.endsWith(".") ? said : `We couldn’t read that project. ${said}.`;
}

type ReportEdits = Pick<Setup, "needs" | "sizes" | "size">;
type Saved = Pick<Setup, "category" | "sizes" | "size" | "skipped" | "unanswered" | "fromRun"> & {
  needs: ReturnType<typeof needEdits>;
  unsure?: boolean;
};

// Store edits in this tab only. The project, its source and vendor data always come from the API.
function saveSetup(setup: Setup, unsure?: boolean) {
  const { category, sizes, size, skipped, unanswered, fromRun } = setup;
  const saved: Saved = { category, sizes, size, skipped, unanswered, fromRun, unsure, needs: needEdits(setup.needs) };
  try {
    sessionStorage.setItem(`setup:${setup.project.id}`, JSON.stringify(saved));
  } catch {
    // This setup still works in memory when the browser disallows storage.
  }
}

function readSetup(id: string): Saved | undefined {
  try {
    const saved: Saved = JSON.parse(sessionStorage.getItem(`setup:${id}`) ?? "null");
    if (!saved || !Array.isArray(saved.sizes) || !Array.isArray(saved.needs) || !Array.isArray(saved.skipped)) return;
    if (saved.unanswered && !Array.isArray(saved.unanswered)) return;
    return saved;
  } catch {
    // A missing draft can still be reopened from the original project.
  }
}

export function createFlow(api: FlowApi, sleep: typeof wait = wait, now: () => number = Date.now) {
  let flow: Flow = { step: "start" };
  let draft = "";
  let earlier = "";
  try {
    const id = sessionStorage.getItem("earlier-run");
    if (id) earlier = `?run=${encodeURIComponent(id)}`;
  } catch {
    // The link still works in memory when storage is unavailable.
  }
  let task = new AbortController();
  let list = new AbortController();
  /** Whose run is being read right now. */
  let asking: AbortSignal | undefined;
  let known: Known | undefined;
  const listeners = new Set<() => void>();

  function set(next: Flow) {
    flow = next;
    if (next.step === "setup") saveSetup(next.setup, next.unsure);
    listeners.forEach((l) => l());
  }

  /** Cancels whatever was going on, so a late answer can never replace a newer one. */
  function begin(): AbortSignal {
    task.abort();
    list.abort();
    task = new AbortController();
    return task.signal;
  }

  function edit(change: Partial<Setup>) {
    if (flow.step !== "setup" || busy(flow)) return;
    set({ ...flow, error: undefined, readError: undefined, setup: { ...flow.setup, ...change } });
  }

  async function loadProducts() {
    if (flow.step !== "setup") return;
    list.abort();
    list = new AbortController();
    const { signal } = list;
    const { category, project } = flow.setup;
    edit({ products: { state: "loading" } });
    let products: Setup["products"];
    try {
      const [list, start] = await Promise.all([
        api.getProducts(category, signal),
        api.getSizes(project.id, category, signal),
      ]);
      if (!signal.aborted && flow.step === "setup") edit(startFrom(flow.setup, start));
      products = { state: "ready", list };
    } catch (error) {
      products = { state: "failed", why: words(error) };
    }
    if (!signal.aborted) edit({ products });
  }

  const hasEnded = () =>
    flow.step === "running" && flow.run !== undefined && flow.run.status !== "running";

  /** Reads a run until it ends or must have ended, one read at a time. */
  async function follow(runId: string, signal: AbortSignal, setup?: Setup) {
    let asked = now();
    if (known?.runId !== runId) known = { runId, due: asked + LONGEST_RUN_MS, revision: -1 };
    const mine = known;
    // Before the first read of the run, so that nothing falls between the two.
    const link = listen(hasEnded() || asked >= mine.due ? undefined : api.watch, mine, signal, sleep);
    let retry = POLL_MS;
    try {
      for (; !signal.aborted; asked = now()) {
        const isLast = asked >= mine.due;
        let pause = POLL_MS;
        let isQuiet = false;
        try {
          link.reading();
          asking = signal;
          const answer = await api.getRun(runId, signal);
          if (signal.aborted) return;
          asking = undefined;
          let run: Run | undefined = answer;
          if (isOlder(answer, hasEnded(), mine)) {
            // Late, or from a copy that lags. It takes nothing back.
            run = flow.step === "running" ? flow.run : undefined;
          } else mine.revision = Math.max(mine.revision, revisionOf(answer) ?? -1);
          if (run?.status === "done" && run.report) {
            return set({ step: "report", report: run.report, runId, setup });
          }
          const isGoing = !run || run.status === "running";
          const error = run?.status === "done"
            ? "The run finished, but its report is missing."
            : isGoing && isLast ? "The run should have ended by now, but we have not heard that it did." : undefined;
          set({ step: "running", runId, run, setup, offline: false, error });
          if (!isGoing || isLast) return;
          mine.due = Math.min(mine.due, asked + (remainingOf(answer) ?? Infinity));
          isQuiet = link.covers(answer);
          retry = POLL_MS;
        } catch (error) {
          if (signal.aborted) return;
          asking = undefined;
          const run = flow.step === "running" ? flow.run : undefined;
          const isGone = statusOf(error) === 404;
          // Nothing runs that could answer, so asking on would tell nothing. The person can ask again.
          const isBusy = (error as { capacity?: boolean }).capacity;
          if (isGone || isLast || isBusy) {
            const why = isGone ? "That run could not be found." : isBusy ? words(error).replace(/\.?$/, ".") : "The run should have ended by now, but we could not reach the server.";
            return set({ step: "running", runId, run, setup, offline: false, error: why, gone: isGone });
          }
          set({ step: "running", runId, run, setup, offline: true });
          pause = retry;
          retry = Math.min(retry * 2, SLOWEST_POLL_MS);
        }
        const left = () => Math.max(0, mine.due - now());
        let more = pause;
        if (isQuiet) {
          await sleep(Math.min(LONGEST_SILENCE_MS, left()), link.news());
          more = Math.min(POLL_MS, Math.max(0, asked + POLL_MS - now())); // however fast the news comes
        }
        if (more && !signal.aborted) await sleep(Math.min(more, left()), signal);
      }
    } finally {
      link.stop();
    }
  }

  async function reopen(id: string, from?: Extract<Step, { step: "report" }>, edits?: ReportEdits) {
    const signal = begin();
    const saved = readSetup(id);
    set(from ? { ...from, replacing: "setup", readError: undefined, openError: undefined } : { step: "reading", what: "project", projectId: id });
    try {
      const [project, categories] = await Promise.all([api.getProject(id, signal), api.getCategories(signal)]);
      if (signal.aborted) return;
      const category = from?.report.decision.inputs.category ?? saved?.category ?? categories[0];
      if (!categories.includes(category)) throw new Error("This kind of tool is no longer available.");
      const [startSizes, products] = await Promise.all([api.getSizes(id, category, signal), api.getProducts(category, signal)]);
      if (signal.aborted) return;
      const chosen = from?.report.products.map((p) => p.id);
      const values = edits ?? saved;
      const sizes = startSizes.map((size) => {
        const kept = values?.sizes.find((s) => s.name === size.name);
        return { ...size, usage: { ...size.usage, ...kept?.usage } };
      });
      const size = sizes.find((s) => s.name === (values?.size ?? "side_project")) ?? sizes[0];
      const setup: Setup = {
        project, categories, category, startSizes, sizes, size: size.name,
        needs: edits?.needs ?? project.needs.map((need) => {
          const edit = saved?.needs.find((n) => n.id === need.id);
          if (!edit) return need;
          const test = need.test.type === "budget" && edit.max_usd_per_month != null
            ? { ...need.test, max_usd_per_month: edit.max_usd_per_month } : need.test;
          const why = test === need.test ? need.why : "You set this budget.";
          return { ...need, level: edit.level, source: "person", question: null, test, why };
        }),
        products: { state: "ready", list: products },
        skipped: chosen ? products.map((p) => p.id).filter((p) => !chosen.includes(p)) : saved?.skipped ?? [],
        fromRun: from?.runId ?? saved?.fromRun,
        unanswered: saved?.unanswered,
      };
      set({ step: "setup", setup, starting: false, unsure: saved?.unsure });
    } catch (error) {
      if (signal.aborted) return;
      const message = `Could not reopen this setup. ${words(error)}`;
      set(from ? { ...from, readError: undefined, openError: message } : { step: "start", openError: message });
    }
  }

  return {
    reopen,
    get: () => flow,
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => void listeners.delete(listener);
    },

    /** A failed read leaves the text available to correct. */
    draft: () => draft,
    write(text: string) {
      draft = text;
      if (flow.step === "start" && flow.error) return set({ step: "start" });
      if (flow.readError) return set({ ...flow, readError: undefined });
      listeners.forEach((l) => l());
    },

    /** The address of a run that was left while it went on, for the link back to it. */
    earlier: () => earlier,
    leave(address: string) {
      earlier = address;
      try {
        // Save the ID before navigating, even if the next page is reloaded mid-request.
        sessionStorage.setItem("earlier-run", new URLSearchParams(address).get("run") ?? "");
      } catch {
        // Keep the in-memory link.
      }
      listeners.forEach((l) => l());
    },

    /** Clears the page, without touching a run that is still going on the server. */
    reset() {
      begin();
      set({ step: "start" });
    },

    async readProject(text: string) {
      if (busy(flow)) return;
      if (!text.trim()) {
        // An empty box never replaces a run or a report that is on the page.
        if (flow.step === "start") set({ step: "start", error: "Paste a link or describe your project first." });
        return;
      }
      const before = flow;
      const signal = begin();
      set(before.step === "start" ? { step: "reading", what: "project" } : { ...before, replacing: "project", readError: undefined, openError: undefined });
      try {
        const [project, categories] = await Promise.all([
          api.createProject(toSource(text), signal),
          api.getCategories(signal),
        ]);
        if (signal.aborted) return; // or the tools are asked for with nobody to cancel it
        if (!categories.length) throw new Error("There are no tools available to compare yet.");
        list = new AbortController(); // as in loadProducts, so that another category ends this one
        const first = list.signal;
        const tools: Promise<Setup["products"]> = api.getProducts(categories[0], first).then(
          (found) => ({ state: "ready", list: found }),
          (error) => ({ state: "failed", why: words(error) }),
        );
        const sizes = await api.getSizes(project.id, categories[0], signal);
        if (signal.aborted) return;
        const setup: Setup = {
          project,
          needs: project.needs,
          categories,
          category: categories[0],
          sizes,
          startSizes: sizes,
          size: sizes.find((s) => s.name === "side_project")?.name ?? sizes[0].name,
          products: { state: "loading" },
          skipped: [],
        };
        draft = "";
        set({ step: "setup", setup, starting: false });
        const products = await tools;
        if (!first.aborted) edit({ products });
      } catch (error) {
        if (signal.aborted) return;
        begin(); // the other call can still be waiting
        if (before.step === "start") set({ step: "start", error: unread(error) });
        else {
          set({ ...before, readError: unread(error), openError: undefined });
          if (before.step === "setup" && before.setup.products.state === "loading") void loadProducts();
        }
      }
    },

    async openDemo() {
      if (busy(flow)) return;
      const before = flow;
      const signal = begin();
      set(before.step === "start" ? { step: "reading", what: "demo" } : { ...before, replacing: "demo", readError: undefined, openError: undefined });
      try {
        const report = await api.getReport("demo", signal);
        if (!signal.aborted) set({ step: "report", report });
      } catch (error) {
        if (signal.aborted) return;
        const openError = `The demo did not open. ${words(error)}`;
        set(before.step === "start" ? { step: "start", openError } : { ...before, readError: undefined, openError });
        if (before.step === "setup" && before.setup.products.state === "loading") void loadProducts();
      }
    },

    edit,
    loadProducts,
    setCategory(category: Category) {
      edit({ category });
      return loadProducts();
    },

    /** `shown` is the start that the pressed button said it repeats, or null for a new one. Leaving a
     *  box can change that in the middle of the press, and then nothing is sent. */
    async startRun(shown?: Start | null) {
      if (flow.step !== "setup" || busy(flow)) return;
      const { setup, unsure } = flow;
      if (!chosen(setup).length) return set({ ...flow, error: "Choose at least one tool to compare." });
      const repeated = startToRepeat(setup);
      if (shown !== undefined && shown !== (repeated ?? null)) return;
      const start = repeated ?? { key: crypto.randomUUID(), request: toRequest(setup) };
      const others = setup.unanswered?.filter((other) => other !== start);
      const signal = begin();
      set({ step: "setup", setup, starting: true, unsure });
      saveSetup({ ...setup, unanswered: [...(others ?? []), start] }, true);
      try {
        // Asked for once only. A run spends money, so it is never sent again without being asked, unless
        // the service was only starting and surely took nothing. Then api.ts sends the very same one.
        const { id } = await api.startRun(start.request, start.key, signal);
        if (signal.aborted) return;
        const settled = { ...setup, fromRun: undefined, unanswered: others };
        saveSetup(settled, Boolean(others?.length));
        set({ step: "running", runId: id, setup: settled, offline: false });
        await follow(id, signal, settled);
      } catch (error) {
        if (signal.aborted) return;
        // Only a clear refusal means nothing started. A lost answer may hide a run that did.
        const status = statusOf(error) ?? 0;
        // The Worker says that there is no capacity before it sends anything on, and only then.
        const { capacity } = error as { capacity?: boolean };
        const refused = (status >= 400 && status < 500) || capacity;
        set({
          step: "setup",
          setup: repeated || refused ? setup : { ...setup, unanswered: [...(others ?? []), start] },
          starting: false,
          // A refusal now says nothing about an earlier start that got no answer.
          unsure: unsure || !refused,
          // Nor about the run of the start that it was asked for again.
          error: refused ? `${repeated ? "That try did not go through." : "The run did not start."} ${words(error)}` : undefined,
        });
      }
    },

    /** Picks up a run, after the page was reloaded or when the person asks to check again. That only
     *  ever reads it, and not when it is being read already. */
    async resume(runId: string) {
      const before = flow.step === "running" && flow.runId === runId ? flow : undefined;
      if (before?.offline && asking === task.signal) return;
      const signal = begin();
      set({ step: "running", runId, run: before?.run, setup: before?.setup, offline: before?.offline ?? false });
      await follow(runId, signal, before?.setup);
    },

    /** Back to the needs and tools, with every edit kept, also those made in the report. */
    back(edits?: ReportEdits) {
      if (busy(flow)) return;
      if (flow.step === "report" && flow.runId && !flow.setup) {
        return reopen(flow.report.project.id, flow, edits);
      }
      if ((flow.step !== "running" && flow.step !== "report") || !flow.setup) return;
      const before = flow.setup;
      const setup = { ...before, ...edits, fromRun: flow.step === "report" ? flow.runId : undefined };
      // A report has the amounts of its own category only. The others stay as they were.
      setup.sizes = setup.sizes.map((size) => {
        const all = before.sizes.find((s) => s.name === size.name);
        return { ...size, usage: { ...all?.usage, ...size.usage } };
      });
      const isGoing = flow.step === "running" && (!flow.run || flow.run.status === "running");
      const unsure = isGoing || Boolean(setup.unanswered?.length);
      begin();
      set({ step: "setup", setup, starting: false, unsure });
    },
  };
}
