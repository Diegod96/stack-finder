// What else could happen, as /api/decide says in one batch of hints. The API works out every answer.
import type { Decision, Flip, GrowthStep, Hints, Metric, Size } from "./api";
import { ABOUT } from "./categories/index.ts";

export type Zone = {
  low: number;
  high: number;
  /** The nearest amount on each side that changes the answer, or null when none does. */
  below: Flip | null;
  above: Flip | null;
};

/** The starting range, made wider when the person's own number is outside it. */
export function rangeOf(metric: Metric, size: Size, start: Size): { low: number; high: number } {
  const { value } = size.usage[metric];
  const { low, high } = start.usage[metric];
  return { low: Math.min(low, value), high: Math.max(high, value) };
}

/** Compared one by one, since the same amounts can arrive in another order. */
export function sameAmounts(a: Size, b: Size): boolean {
  return (Object.keys(a.usage) as Metric[]).every((m) =>
    (["value", "low", "high"] as const).every((k) => a.usage[m][k] === b.usage[m][k]),
  );
}

/** Where on a slider from `low` to `high` the current answer holds, in percent. */
export function holds(zone: Zone, { low, high }: { low: number; high: number } = zone): { left: number; width: number } {
  const { below, above } = zone;
  const at = (v: number) => ((v - low) / (high - low || 1)) * 100;
  const left = at(below ? below.to_value : zone.low);
  const right = at(above ? above.to_value : zone.high);
  return { left, width: right - left };
}

export type WhatIf = {
  zones: Partial<Record<Metric, Zone>>;
  /** For each open yes-or-no question: the answer after "yes" and after "no". */
  questions: Record<string, { yes: Decision; no: Decision }>;
  /** The other sizes, with the person's edits, as the switch button would send them. */
  sizes: Partial<Record<Size["name"], Decision>>;
  /** Set when nothing fits: the answer without the budget. */
  noBudget: Decision | null;
};

/** `ask` gives one page of the hints about this decision. They are shown only when all are there. */
export async function askWhatIf(
  { inputs }: Decision,
  startSizes: Size[],
  ask: (page: number) => Promise<Hints>,
): Promise<WhatIf> {
  const start = startSizes.find((s) => s.name === inputs.size.name) ?? inputs.size;
  const found: WhatIf = { zones: {}, questions: {}, sizes: {}, noBudget: null };
  for (const metric of ABOUT[inputs.category].sliders) {
    found.zones[metric] = { ...rangeOf(metric, inputs.size, start), below: null, above: null };
  }
  for (let page: number | null | undefined = 0; page != null; ) {
    const { hints, next_page }: Hints = await ask(page);
    for (const { kind, about, flip, decision } of hints) {
      if (kind === "below" || kind === "above") found.zones[about as Metric]![kind] = flip ?? null;
      else if (!decision) continue;
      else if (kind === "size") found.sizes[about as Size["name"]] = decision;
      else if (kind === "no_budget") found.noBudget = decision;
      else found.questions[about] = { ...found.questions[about], [kind]: decision };
    }
    page = next_page;
  }
  return found;
}

/** The plan's step in the answer for another size. There is none when that answer leaves the plan out. */
export function stepIn(best: Decision | undefined, id: string, size: Size["name"]): GrowthStep | undefined {
  return best?.results.find((r) => r.plan_id === id)?.growth.find((g) => g.size === size);
}
