// Questions for /api/decide about what else could happen. The API works out every answer.
import type { Decision, DecisionInputs, Flip, GrowthStep, Metric, Need, Size } from "./api";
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

/** The same inputs, but only one amount is unsure, and only on one side. The API's `flip` is
 *  then the nearest change on that side. */
export function oneSide(
  inputs: DecisionInputs,
  start: Size,
  metric: Metric,
  side: "below" | "above",
): DecisionInputs | null {
  const { low, high } = rangeOf(metric, inputs.size, start);
  const { value } = inputs.size.usage[metric];
  const range = side === "below" ? { low, high: value } : { low: value, high };
  if (range.low === range.high) return null;
  const usage = Object.fromEntries(
    Object.entries(inputs.size.usage).map(([m, { value: v }]) => [m, { value: v, low: v, high: v }]),
  ) as Size["usage"];
  usage[metric] = { value, ...range };
  return { ...inputs, size: { ...inputs.size, usage } };
}

/** As if the person had given this answer, which settles the need's question. */
function withLevel(inputs: DecisionInputs, id: string, level: Need["level"]): DecisionInputs {
  const needs = inputs.needs.map((n) =>
    n.id === id ? { ...n, level, source: "person" as const, question: null } : n,
  );
  return { ...inputs, needs };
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

export async function askWhatIf(
  decision: Decision,
  startSizes: Size[],
  sizes: Size[],
  decide: (inputs: DecisionInputs) => Promise<Decision>,
): Promise<WhatIf> {
  const { inputs } = decision;
  const start = startSizes.find((s) => s.name === inputs.size.name) ?? inputs.size;
  const found: WhatIf = { zones: {}, questions: {}, sizes: {}, noBudget: null };
  const matters = inputs.needs.filter((n) => n.categories.includes(inputs.category));
  const budgets = matters.filter((n) => n.test.type === "budget" && n.level === "must");

  await Promise.all([
    ...ABOUT[inputs.category].sliders.map(async (metric) => {
      const [below, above] = await Promise.all(
        (["below", "above"] as const).map(async (side) => {
          const asked = oneSide(inputs, start, metric, side);
          return asked && (await decide(asked)).flip;
        }),
      );
      found.zones[metric] = { ...rangeOf(metric, inputs.size, start), below, above };
    }),
    ...matters
      .filter((n) => n.question && n.test.type === "feature")
      .map(async (n) => {
        const [yes, no] = await Promise.all([
          decide(withLevel(inputs, n.id, "must")),
          decide(withLevel(inputs, n.id, "not_needed")),
        ]);
        found.questions[n.id] = { yes, no };
      }),
    ...sizes
      .filter((s) => s.name !== inputs.size.name)
      .map(async (size) => {
        found.sizes[size.name] = await decide({ ...inputs, size });
      }),
    ...(decision.outcome === "no_verified_fit" && budgets.length
      ? [
          (async () => {
            found.noBudget = await decide(
              budgets.reduce((all, n) => withLevel(all, n.id, "not_needed"), inputs),
            );
          })(),
        ]
      : []),
  ]);
  return found;
}

/** The plan's step in the answer for another size. There is none when that answer leaves the plan out. */
export function stepIn(best: Decision | undefined, id: string, size: Size["name"]): GrowthStep | undefined {
  return best?.results.find((r) => r.plan_id === id)?.growth.find((g) => g.size === size);
}
