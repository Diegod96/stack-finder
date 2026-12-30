import type { components } from "./api-types";

// Shapes come from api/src/stack_finder/shapes.py. Run `make types` after it changes.
type Shapes = components["schemas"];
export type RecentReport = Shapes["RecentReport"];
export type Report = Shapes["Report"];
export type Decision = Shapes["Decision"];
export type DecisionInputs = Shapes["DecisionInputs"];
export type Run = Shapes["Run"];
export type Project = Shapes["Project"];
export type ProjectSource = Shapes["ProjectSource"];
export type Need = Shapes["Need"];
export type Size = Shapes["Size"];
export type Product = Shapes["Product"];
export type Plan = Shapes["Plan"];
export type Limit = Shapes["Limit"];
export type Price = Shapes["Price"];
export type PlanResult = Shapes["PlanResult"];
export type GrowthStep = Shapes["GrowthStep"];
export type Evidence = Shapes["Evidence"];
export type Money = Shapes["Money"];
export type Metric = Shapes["Break"]["metric"];
export type Category = DecisionInputs["category"];
export type NeedEdit = Shapes["NeedEdit"];
export type StartRequest = Shapes["StartRequest"];
export type RunEvent = Shapes["RunEvent"];
export type Story = Shapes["Story"];
export type Flip = Shapes["Flip"];
export type Hints = Shapes["Hints"];
export type CellStatus = Shapes["NumberFact"]["status"];
export type FailureReason = NonNullable<Shapes["NumberFact"]["failure"]>;

const NO_CAPACITY = "x-no-capacity"; // as in cloud/src/admit.js

class ApiError extends Error {
  status: number;
  /** Nothing runs that could answer, and asking again starts nothing. Any other 503 can pass. */
  capacity: boolean;
  /** In how many ms to ask again, when nothing runs yet but is being started. Nothing was accepted. */
  startsIn?: number;
  constructor({ status, headers }: Response, detail: unknown) {
    super(typeof detail === "string" ? detail : `The server answered ${status}`);
    this.status = status;
    this.capacity = headers.has(NO_CAPACITY);
    const seconds = headers.get("retry-after");
    if (this.capacity && seconds) this.startsIn = Number(seconds) * 1000;
  }
}

const MOST_TRIES = 8; // the service says every 5 seconds, so for twice as long as it usually takes
export const STARTING = "Stack Finder is starting. This usually takes 10 to 20 seconds.";

let waiting = 0;
const listeners = new Set<() => void>();
function count(change: 1 | -1) {
  waiting += change;
  listeners.forEach((l) => l());
}
/** Whether a call waits for the service to start. */
export const isStarting = () => waiting > 0;
export function onStarting(listener: () => void) {
  listeners.add(listener);
  return () => void listeners.delete(listener);
}

export function wait(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((done) => {
    const timer = setTimeout(done, ms);
    signal.addEventListener("abort", () => (clearTimeout(timer), done()), { once: true });
  });
}

export function getProject(id: string, signal: AbortSignal): Promise<Project> {
  return get(`/api/projects/${encodeURIComponent(id)}`, signal);
}

export function getRecent(signal: AbortSignal): Promise<RecentReport[]> {
  return get("/api/reports", signal);
}

export async function getReport(id: string, signal?: AbortSignal): Promise<Report> {
  return get(`/api/reports/${encodeURIComponent(id)}`, signal);
}

/** The starting amounts, with at least the memory that the project's own files ask for. */
export async function getSizes(projectId: string, category: Category, signal?: AbortSignal): Promise<Size[]> {
  return get(`/api/sizes?project_id=${encodeURIComponent(projectId)}&category=${category}`, signal);
}

/** The kinds of tool there is something to choose from. */
export async function getCategories(signal?: AbortSignal): Promise<Category[]> {
  return get("/api/categories", signal);
}

export async function getProducts(category: Category, signal?: AbortSignal): Promise<Product[]> {
  return get(`/api/products?category=${category}`, signal);
}

export async function createProject(source: ProjectSource, signal?: AbortSignal): Promise<Project> {
  return post("/api/projects", source, signal);
}

/** Only the id. What the run says is then read with `getRun`, like any other time. The same `key` with the
 *  same request is the same start: the API answers with the run that it began, if it did. */
export async function startRun(request: StartRequest, key: string, signal?: AbortSignal): Promise<Pick<Run, "id">> {
  const { id } = await post<Run>("/api/runs", request, signal, { "idempotency-key": key });
  // Something was accepted, but nobody can say what. That is no clear answer.
  if (typeof id !== "string" || !/^[\w-]{1,128}$/.test(id)) throw new Error("The answer names no run");
  return { id };
}

const LONGEST_READ_MS = 30_000;

/** Fails when no answer comes, as nothing else is asked about a run until then. The time that the service
 *  takes to start does not count, so this is not for the caller to do. */
export async function getRun(id: string, signal?: AbortSignal): Promise<Run> {
  return get(`/api/runs/${encodeURIComponent(id)}`, signal, LONGEST_READ_MS);
}

// One open page. Its newest edit stops what is still worked out for the ones before.
// The calls are counted, because they can pass each other on the way.
const TAB = crypto.randomUUID();
let turn = 0;

function asked(reportId: string, { needs, size, preferred_plan_id }: DecisionInputs): Shapes["DecideRequest"] {
  return { report_id: reportId, needs: needEdits(needs), size, preferred_plan_id, tab: TAB, turn: ++turn };
}

export async function decide(reportId: string, inputs: DecisionInputs, signal?: AbortSignal): Promise<Decision> {
  return post("/api/decide", asked(reportId, inputs), signal);
}

/** What would change that same answer. `sizes` are all three, with the person's edits. */
export async function getHints(
  reportId: string,
  inputs: DecisionInputs,
  sizes: Size[],
  page: number,
  signal?: AbortSignal,
): Promise<Hints> {
  return post("/api/decide", { ...asked(reportId, inputs), hints: { sizes, page } }, signal);
}

/** Only the person's answers. The API has the needs themselves, with their proof. */
export function needEdits(needs: Need[]): NeedEdit[] {
  return needs.flatMap(({ id, level, source, question, test }) =>
    source !== "person" || question || level === "unknown"
      ? []
      : [{ id, level, max_usd_per_month: test.type === "budget" ? test.max_usd_per_month : null }],
  );
}

function get<T>(url: string, signal?: AbortSignal, longest?: number): Promise<T> {
  return call(url, { cache: "no-store" }, signal, longest);
}

function post<T>(url: string, body: unknown, signal?: AbortSignal, more?: Record<string, string>): Promise<T> {
  const headers = { "content-type": "application/json", ...more };
  return call(url, { method: "POST", headers, body: JSON.stringify(body) }, signal);
}

/** While the service is starting, the very same call is sent again when it said to, a few times in a row.
 *  Never after any other answer, or none, as something may have been accepted then. */
async function call<T>(url: string, init: RequestInit, signal = new AbortController().signal, longest?: number): Promise<T> {
  let isCounted = false;
  try {
    for (let tries = 0; ; tries += 1) {
      const ends = longest ? AbortSignal.any([signal, AbortSignal.timeout(longest)]) : signal;
      try {
        return await read<T>(await fetch(url, { ...init, signal: ends }));
      } catch (error) {
        if (!(error instanceof ApiError) || error.startsIn === undefined || tries === MOST_TRIES) throw error;
        signal.throwIfAborted();
        if (!isCounted) count(1);
        isCounted = true;
        await wait(error.startsIn, signal);
        signal.throwIfAborted();
      }
    }
  } finally {
    if (isCounted) count(-1);
  }
}

async function read<T>(response: Response): Promise<T> {
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new ApiError(response, body?.detail);
  }
  return response.json();
}
