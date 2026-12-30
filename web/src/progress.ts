// Turns a run's events into steps. The order is fixed by the workflow.
import type { Run, RunEvent } from "./api";

const STAGES = [
  ["first_tool", "Check one tool first"],
  ["other_tools", "Check the other tools"],
  ["rechecking", "Read the top prices again"],
  ["deciding", "Pick the winner by rule"],
  ["explaining", "Write a short explanation"],
] as const;

type Stage = {
  step: RunEvent["step"];
  label: string;
  /** The last two are for a run that may have been charged. It can have gone on after its last event. */
  state: "done" | "now" | "waiting" | "stopped" | "last" | "unrecorded";
};

export function stages(events: RunEvent[], status: Run["status"], isUnsure = false): Stage[] {
  const reached = Math.max(0, ...events.map((e) => STAGES.findIndex(([step]) => step === e.step)));
  return STAGES.map(([step, name], i) => {
    const label = isUnsure && step === "deciding" ? "Compare the plans by rule" : name; // it has no winner
    if (status === "done" || i < reached) return { step, label, state: "done" };
    if (i > reached) return { step, label, state: isUnsure ? "unrecorded" : "waiting" };
    return { step, label, state: isUnsure ? "last" : status === "running" ? "now" : "stopped" };
  });
}

/** What is told of the steps that can name a winner, a runner-up or a price, in place of their own words. */
const WITHOUT_RESULT: Partial<Record<RunEvent["step"], string>> = {
  rechecking: "Checked how recent the prices are",
  deciding: "Compared the plans by rule",
  explaining: "Worked on the explanation",
};

/** The events of a run that ended without a report, with each cost as it was. */
export const withoutResult = (events: RunEvent[]): RunEvent[] =>
  events.map((e) => ({ ...e, message: WITHOUT_RESULT[e.step] ?? e.message }));

/** What was spent on the first tool, once it is finished. Each event holds the total so far. */
export function firstToolCost(events: RunEvent[]): number | null {
  const own = events.filter((e) => e.step === "first_tool");
  if (!own.length || (own.length === events.length && own.length < 2)) return null;
  return Math.max(...own.map((e) => e.cost_usd ?? 0));
}

/** What a run says when nobody can tell whether a paid request went out. The API says it word for word. */
export const MAYBE_CHARGED = "Research stopped. A charge may have occurred. No retry was sent.";

/** For a run that ended that way, what the request could have cost at most as it stopped: an estimate,
 *  not a bill, and null when it is not known. Undefined for any other run. */
export function possibleCharge(run: Run): number | null | undefined {
  const { reconciliation_estimate_usd: usd } = run as Run & { reconciliation_estimate_usd?: unknown };
  const known = typeof usd === "number" && Number.isFinite(usd) && usd >= 0;
  // Either sign is enough, as the way on from any other failure could pay a second time.
  if (run.status !== "failed" || (!known && run.error !== MAYBE_CHARGED)) return undefined;
  return known ? usd : null;
}
