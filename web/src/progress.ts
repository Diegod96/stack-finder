// Turns a run's events into steps. The order is fixed by the workflow.
import type { Run, RunEvent } from "./api";

const STAGES = [
  ["first_tool", "Check one tool first"],
  ["other_tools", "Check the other tools"],
  ["rechecking", "Read the top prices again"],
  ["deciding", "Pick the winner by rule"],
  ["explaining", "Write a short explanation"],
] as const;

export type Stage = {
  step: RunEvent["step"];
  label: string;
  state: "done" | "now" | "waiting" | "stopped";
};

export function stages(events: RunEvent[], status: Run["status"]): Stage[] {
  const reached = Math.max(0, ...events.map((e) => STAGES.findIndex(([step]) => step === e.step)));
  return STAGES.map(([step, label], i) => {
    if (status === "done" || i < reached) return { step, label, state: "done" };
    if (i > reached) return { step, label, state: "waiting" };
    return { step, label, state: status === "running" ? "now" : "stopped" };
  });
}

/** What was spent on the first tool, once it is finished. Each event holds the total so far. */
export function firstToolCost(events: RunEvent[]): number | null {
  const own = events.filter((e) => e.step === "first_tool");
  if (!own.length || (own.length === events.length && own.length < 2)) return null;
  return Math.max(...own.map((e) => e.cost_usd ?? 0));
}
