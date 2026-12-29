import type { components } from "./api-types";
import type { Checked, Guard } from "./session";

// Shapes come from api/src/stack_finder/shapes.py. Run `make types` after it changes.
type Shapes = components["schemas"];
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

const MARK = "x-session-mark"; // both as in gate.ts
const OVER = "x-session-over";
const NO_CAPACITY = "x-no-capacity"; // as in cloud/src/admit.js

class ApiError extends Error {
  status: number;
  /** When it can be tried again, if the service said so. */
  at?: number;
  /** Whose token has run out, when nothing else was wrong with it. */
  over?: string;
  /** Nothing runs that could answer, and asking again starts nothing. Any other 503 can pass. */
  capacity: boolean;
  constructor({ status, headers }: Response, detail: unknown) {
    super(typeof detail === "string" ? detail : `The server answered ${status}`);
    this.status = status;
    this.over = headers.get(OVER) ?? undefined;
    this.capacity = headers.has(NO_CAPACITY);
    const seconds = headers.get("retry-after");
    if (seconds) this.at = Date.now() + Number(seconds) * 1000;
  }
}

// Every call goes through this. The page puts its session here, which says when it may go.
let guard: Guard = (work, { signal }) => work(undefined, signal ?? new AbortController().signal);
export const guardWith = (next: Guard) => void (guard = next);

/** Whether the person may still see their things. Also the only call that says which sign-in it is. */
export async function checkSession(mark: string | undefined, signal?: AbortSignal): Promise<Checked> {
  const response = await fetch("/api/session", { signal, cache: "no-store", headers: mark ? { [MARK]: mark } : {} });
  const { expires_at } = await read<Shapes["Session"]>(response);
  // This computer's clock can be wrong, and the date in the answer is up to a second old.
  const now = Date.parse(response.headers.get("date") ?? "") || Date.now();
  return { mark: response.headers.get(MARK), lasts: expires_at * 1000 - now - 1000 };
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
  return post("/api/projects", source, signal, "stop");
}

/** Only the id. It can be the one trace of a run we pay for, so it is waited for also when the page is
 *  hidden. What the run says is then read with `getRun`, like any other time. The same `key` with the
 *  same request is the same start: the API answers with the run that it began, if it did. */
export async function startRun(request: StartRequest, key: string, signal?: AbortSignal): Promise<Pick<Run, "id">> {
  return guard(async (mark, signal) => {
    const { id } = await send<Run>("/api/runs", request, mark, signal, { "idempotency-key": key });
    // Something was accepted, but nobody can say what. That is no clear answer.
    if (typeof id !== "string" || !/^[\w-]{1,128}$/.test(id)) throw new Error("The answer names no run");
    return { id };
  }, { signal, onPause: "finish" });
}

const LONGEST_READ_MS = 30_000; // the service may have to start first

/** Fails when no answer comes, as nothing else is asked about a run until then. The time that the page
 *  is paused does not count, so this is not for the caller to do. */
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
  return post("/api/decide", asked(reportId, inputs), signal, "again");
}

/** What would change that same answer. `sizes` are all three, with the person's edits. */
export async function getHints(
  reportId: string,
  inputs: DecisionInputs,
  sizes: Size[],
  page: number,
  signal?: AbortSignal,
): Promise<Hints> {
  return post("/api/decide", { ...asked(reportId, inputs), hints: { sizes, page } }, signal, "again");
}

/** Only the person's answers. The API has the needs themselves, with their proof. */
export function needEdits(needs: Need[]): NeedEdit[] {
  return needs.flatMap(({ id, level, source, question, test }) =>
    source !== "person" || question || level === "unknown"
      ? []
      : [{ id, level, max_usd_per_month: test.type === "budget" ? test.max_usd_per_month : null }],
  );
}

async function get<T>(url: string, signal?: AbortSignal, longest?: number): Promise<T> {
  return guard(
    async (mark, cut) => {
      const signal = longest ? AbortSignal.any([cut, AbortSignal.timeout(longest)]) : cut;
      return read<T>(await fetch(url, { signal, cache: "no-store", headers: mark ? { [MARK]: mark } : {} }));
    },
    { signal, onPause: "again" },
  );
}

async function post<T>(url: string, body: unknown, signal: AbortSignal | undefined, onPause: "again" | "stop"): Promise<T> {
  return guard((mark, signal) => send<T>(url, body, mark, signal), { signal, onPause });
}

async function send<T>(
  url: string,
  body: unknown,
  mark: string | undefined,
  signal: AbortSignal,
  more?: Record<string, string>,
): Promise<T> {
  return read<T>(
    await fetch(url, {
      method: "POST",
      headers: { "content-type": "application/json", ...(mark && { [MARK]: mark }), ...more },
      body: JSON.stringify(body),
      signal,
    }),
  );
}

async function read<T>(response: Response): Promise<T> {
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new ApiError(response, body?.detail);
  }
  return response.json();
}
