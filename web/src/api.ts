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
export type Price = Shapes["Price"];
export type PlanResult = Shapes["PlanResult"];
export type GrowthStep = Shapes["GrowthStep"];
export type Evidence = Shapes["Evidence"];
export type Money = Shapes["Money"];
export type Metric = Shapes["Break"]["metric"];
export type CellStatus = Shapes["NumberFact"]["status"];
export type FailureReason = NonNullable<Shapes["NumberFact"]["failure"]>;

export class ApiError extends Error {
  status: number;
  constructor(status: number, detail: unknown) {
    super(typeof detail === "string" ? detail : `The server answered ${status}`);
    this.status = status;
  }
}

export async function getReport(id: string): Promise<Report> {
  return read(await fetch(`/api/reports/${encodeURIComponent(id)}`));
}

export async function createProject(source: ProjectSource): Promise<Project> {
  return read(await post("/api/projects", source));
}

export async function decide(reportId: string, inputs: DecisionInputs): Promise<Decision> {
  const body: Shapes["DecideRequest"] = { report_id: reportId, inputs };
  return read(await post("/api/decide", body));
}

function post(url: string, body: unknown): Promise<Response> {
  return fetch(url, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
}

async function read<T>(response: Response): Promise<T> {
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new ApiError(response.status, body?.detail);
  }
  return response.json();
}
