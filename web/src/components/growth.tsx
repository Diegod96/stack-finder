"use client";

import { useState } from "react";
import type { Decision, GrowthStep, Limit, Plan, Report, Size } from "@/api";
import { ABOUT } from "@/categories";
import { amount, amountCell, findPlan, headline, METRICS, money, planName, result, SIZE_METRICS } from "@/facts";
import { sameAmounts, stepIn, type WhatIf } from "@/what-if";

const NEXT = {
  cutoff: "It stops there.",
  pause: "It pauses there.",
  next_size: "Past it, you pay for the next size.",
  pay_as_you_go: "You pay for the extra.",
  unknown: "What happens then is not stated.",
};

function Breaks({ step: { breaks_first: b } }: { step: GrowthStep }) {
  if (!b) return <p>No known limit is passed.</p>;
  const { name } = METRICS[b.metric];
  return (
    <p>
      <strong>{name} {name.endsWith("s") ? "break" : "breaks"} first.</strong> Needs {amount(b.metric, b.usage)}, the plan has{" "}
      {amount(b.metric, b.limit)}. {!SIZE_METRICS.includes(b.metric) && NEXT[b.past_limit]}
    </p>
  );
}

export function Growth(props: {
  report: Report;
  decision: Decision;
  /** Every size with the person's edits, as the switch button sends them. */
  sizes: Size[];
  whatIf?: WhatIf;
  onSize: (name: Size["name"]) => void;
}) {
  const { report, decision, whatIf } = props;
  const { products } = report;
  const [chosen, setChosen] = useState("");
  const first = decision.pick ?? decision.tied?.[0] ?? decision.results[0]?.plan_id;
  const id = decision.results.some((r) => r.plan_id === chosen) ? chosen : first;
  if (!id) return null;
  const { plan, product } = findPlan(products, id);
  return (
    <section className="card pad" aria-labelledby="growth">
      <div className="spread">
        <div>
          <h2 id="growth">As you grow</h2>
          <p className="sub">What breaks first at each size, and the new bill.</p>
        </div>
        <label className="sub start-on">
          Start on
          <select value={id} onChange={(e) => setChosen(e.target.value)}>
            {decision.results.map((r) => (
              <option key={r.plan_id} value={r.plan_id}>
                {planName(products, r.plan_id)}
                {r.plan_id === decision.pick && " (pick)"}
              </option>
            ))}
          </select>
        </label>
      </div>
      <ol className="steps">
        {result(decision, id).growth.map((starting) => {
          const now = starting.size === decision.inputs.size.name;
          const best = now ? decision : whatIf?.sizes[starting.size];
          // An answer for a size has its real amounts. The current one only knows the starting amounts.
          const found = stepIn(best, id, starting.size);
          const step = found ?? starting;
          const size = best && found ? best.inputs.size : report.sizes.find((s) => s.name === step.size);
          const mine = props.sizes.find((s) => s.name === step.size);
          if (!found && mine && size && !sameAmounts(mine, size)) {
            return (
              <li key={step.size}>
                <h3>{size.label}</h3>
                <p className="sub">
                  {best ? "This plan is not compared at the amounts you set." : "Not worked out yet for the amounts you set."}
                </p>
                {best && <p className="step-best">Answer at this size: {headline(best, products)}.</p>}
              </li>
            );
          }
          return (
            <li key={step.size} aria-current={now || undefined}>
              <div className="spread">
                <h3>{size?.label ?? step.size}</h3>
                {now ? (
                  <span className="badge blue">Your size now</span>
                ) : (
                  <button type="button" className="small" onClick={() => props.onSize(step.size)}>
                    Switch<span className="sr"> to {size?.label}</span>
                  </button>
                )}
              </div>
              <div>
                <p className="big">
                  {step.bill?.usd != null ? (
                    <>
                      {money(step.bill.usd)}
                      <small> a month</small>
                    </>
                  ) : step.bill ? (
                    "Unknown bill"
                  ) : (
                    "No fit"
                  )}
                </p>
                <p className="sub">
                  {!step.bill
                    ? `No ${product.name} plan is proven to fit this size.`
                    : step.moves_to
                      ? `Move to ${planName(products, step.moves_to)}`
                      : `Stay on ${planName(products, id)}`}
                </p>
                {step.bill?.usd === null && <p className="sub">{step.bill.missing?.join(". ")}.</p>}
              </div>
              {size && (
                <ul className="meters">
                  {ABOUT[decision.inputs.category].columns.map((metric) => (
                    <Meter key={metric} plan={plan} metric={metric} used={size.usage[metric].value} />
                  ))}
                </ul>
              )}
              <Breaks step={step} />
              {best && (
                <p className="step-best">
                  {best.pick === id ? "Also the pick at this size." : `Answer at this size: ${headline(best, products)}.`}
                </p>
              )}
            </li>
          );
        })}
      </ol>
    </section>
  );
}

function Meter({ plan, metric, used }: { plan: Plan; metric: Limit["metric"]; used: number }) {
  // An included amount comes before a ceiling, since it is the first one reached.
  const known = plan.limits
    .filter((l) => l.metric === metric)
    .flatMap((l) => (l.value.status === "verified" && l.value.value != null ? [l.value.value] : []));
  const limit = known.length ? Math.min(...known) : null;
  if (limit === null) {
    const cell = amountCell(plan, metric);
    return (
      <li>
        <span>{METRICS[metric].name}</span>
        <span>
          {amount(metric, used)}, plan: {cell.text}
        </span>
      </li>
    );
  }
  const over = used > limit;
  const top = Math.max(used, limit) || 1;
  return (
    <li className={over ? "over" : undefined}>
      <span>{METRICS[metric].name}</span>
      <span>
        {amount(metric, used)} of {amount(metric, limit)}
        {over && ", over"}
      </span>
      <span className="meter" aria-hidden="true">
        <i style={{ width: `${(Math.min(used, limit) / top) * 100}%` }} />
        {over && <i className="extra" style={{ width: `${((used - limit) / top) * 100}%` }} />}
      </span>
    </li>
  );
}
