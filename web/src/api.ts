import type { components } from "./api-types";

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
export type CellStatus = Shapes["NumberFact"]["status"];
export type FailureReason = NonNullable<Shapes["NumberFact"]["failure"]>;

class ApiError extends Error {
  status: number;
  constructor(status: number, detail: unknown) {
    super(typeof detail === "string" ? detail : `The server answered ${status}`);
    this.status = status;
  }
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

export async function decide(
  reportId: string,
  inputs: DecisionInputs,
  signal?: AbortSignal,
): Promise<Decision> {
  const { needs, size, preferred_plan_id } = inputs;
  const body: Shapes["DecideRequest"] = {
    report_id: reportId,
    needs: needEdits(needs),
    size,
    preferred_plan_id,
  };
  return post("/api/decide", body, signal);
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
  return read(await fetch(url, { signal, cache: "no-store" }));
}

async function post<T>(url: string, body: unknown, signal?: AbortSignal): Promise<T> {
  const response = await fetch(url, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
    signal,
  });
  return read(response);
}

async function read<T>(response: Response): Promise<T> {
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new ApiError(response.status, body?.detail);
  }
  return response.json();
}
