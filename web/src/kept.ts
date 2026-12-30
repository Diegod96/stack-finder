// The report's choices, kept in this tab so that a reload does not lose them. Only confirmed choices
// are written, under the sign-in's own key, which clearTab in session.ts removes.
import type { DecisionInputs, Report, Size } from "./api";

export type Choices = { inputs: DecisionInputs; sizes: Size[] };

export const keptKey = (owner: string, report: Pick<Report, "id" | "created_at">) =>
  `scenario:${owner}:${report.id}:${report.created_at}`;

/** Null when nothing is kept, or when what is there does not fit this report. */
export function readKept(storage: () => Storage, key: string, first: Choices): Choices | null {
  try {
    const stored = storage().getItem(key);
    if (!stored) return null;
    const copy: Choices = JSON.parse(stored);
    if (copy.inputs.category !== first.inputs.category || !Array.isArray(copy.inputs.needs)) return null;
    if (!copy.inputs.size?.usage) return null;
    if (!first.sizes.every((size) => copy.sizes.some((s) => s.name === size.name && s.usage))) return null;
    return copy;
  } catch {
    return null;
  }
}

/** The first choices are not kept, as the report shows them by itself. Throws when storage does. */
export function keep(storage: () => Storage, key: string, choices: Choices, first: Choices): void {
  if (JSON.stringify(choices) === JSON.stringify(first)) storage().removeItem(key);
  else storage().setItem(key, JSON.stringify(choices));
}
