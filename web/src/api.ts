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

const MARK = "x-session-mark"; // as in gate.ts

class ApiError extends Error {
  status: number;
  /** When it can be tried again, if the service said so. */
  at?: number;
  constructor(status: number, detail: unknown, seconds: string | null) {
    super(typeof detail === "string" ? detail : `The server answered ${status}`);
    this.status = status;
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
  return post("/api/projects", source, signal);
}

export async function startRun(request: StartRequest, signal?: AbortSignal): Promise<Run> {
  return post("/api/runs", request, signal);
}

export async function getRun(id: string, signal?: AbortSignal): Promise<Run> {
  return get(`/api/runs/${encodeURIComponent(id)}`, signal);
}

// One open page. Its newest edit stops what is still worked out for the ones before.
const TAB = crypto.randomUUID();

function asked(reportId: string, { needs, size, preferred_plan_id }: DecisionInputs): Shapes["DecideRequest"] {
  return { report_id: reportId, needs: needEdits(needs), size, preferred_plan_id, tab: TAB };
}

export async function decide(reportId: string, inputs: DecisionInputs, signal?: AbortSignal): Promise<Decision> {
  return post("/api/decide", asked(reportId, inputs), signal, true);
}

/** What would change that same answer. `sizes` are all three, with the person's edits. */
export async function getHints(
  reportId: string,
  inputs: DecisionInputs,
  sizes: Size[],
  page: number,
  signal?: AbortSignal,
): Promise<Hints> {
  return post("/api/decide", { ...asked(reportId, inputs), hints: { sizes, page } }, signal, true);
}

/** Only the person's answers. The API has the needs themselves, with their proof. */
export function needEdits(needs: Need[]): NeedEdit[] {
  return needs.flatMap(({ id, level, source, question, test }) =>
    source !== "person" || question || level === "unknown"
      ? []
      : [{ id, level, max_usd_per_month: test.type === "budget" ? test.max_usd_per_month : null }],
  );
}

async function get<T>(url: string, signal?: AbortSignal): Promise<T> {
  return guard(
    async (mark, signal) =>
      read<T>(await fetch(url, { signal, cache: "no-store", headers: mark ? { [MARK]: mark } : {} })),
    { signal, again: true },
  );
}

/** `again` when it changes nothing. Then it can be cut off and sent once more. */
async function post<T>(url: string, body: unknown, signal?: AbortSignal, again = false): Promise<T> {
  return guard(
    async (mark, signal) =>
      read<T>(
        await fetch(url, {
          method: "POST",
          headers: { "content-type": "application/json", ...(mark && { [MARK]: mark }) },
          body: JSON.stringify(body),
          signal,
        }),
      ),
    { signal, again },
  );
}

async function read<T>(response: Response): Promise<T> {
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new ApiError(response.status, body?.detail, response.headers.get("retry-after"));
  }
  return response.json();
}
