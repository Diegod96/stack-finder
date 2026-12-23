import type { components } from "./api-types";

// Shapes come from api/src/stack_finder/shapes.py. Run `make types` after it changes.
type Shapes = components["schemas"];
export type Report = Shapes["Report"];
export type Decision = Shapes["Decision"];
export type DecisionInputs = Shapes["DecisionInputs"];
export type Run = Shapes["Run"];

export async function getReport(id: string): Promise<Report> {
  return read(await fetch(`/api/reports/${encodeURIComponent(id)}`));
}

export async function decide(reportId: string, inputs: DecisionInputs): Promise<Decision> {
  const body: Shapes["DecideRequest"] = { report_id: reportId, inputs };
  return read(
    await fetch("/api/decide", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(body),
    }),
  );
}

async function read<T>(response: Response): Promise<T> {
  if (!response.ok) throw new Error(`The server answered ${response.status}`);
  return response.json();
}
