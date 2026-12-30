"use client";

import { useEffect, useRef, useState } from "react";
import type { Decision, PlanResult, Product } from "@/api";
import { ABOUT, type Side } from "@/categories";
import { amount, costCell, findPlan, METRICS, money, number, planName, RESULTS } from "@/facts";
import { Choice, Icon, Logo, type IconName } from "./ui";

type Dot = {
  id: string;
  product: Product;
  name: string;
  cost: number;
  gets: number;
  extra: number;
  best: boolean;
};

const HEIGHT = 340;
const PAD = { left: 60, right: 20, top: 46, bottom: 48 };

const nameOf = (side: Side) => (side === "needs_met" ? "Needs met" : METRICS[side].name);

/** Beside the lines of the chart, where only a short label fits. */
function mark(side: Side, value: number): string {
  if (side === "needs_met" || !value) return number(value);
  if (side.endsWith("_gb")) {
    return `${new Intl.NumberFormat("en-US", { notation: "compact", maximumSignificantDigits: 3 }).format(value)} GB`;
  }
  if (side === "prompt_ktok") value *= 1000;
  return new Intl.NumberFormat("en-US", { notation: "compact" }).format(value);
}

function gives(side: Side, value: number): string {
  return side === "needs_met" ? `${number(value)} met` : amount(side, value);
}

export const RESULT_ICONS: Record<PlanResult["status"], IconName> = {
  fits: "check",
  fails: "no",
  missing_proof: "help",
  price_too_old: "clock",
};

/** Why plans are left out of the chart, said of one plan and of more. */
const LEFT_OUT: Record<PlanResult["status"], [string, string]> = {
  fits: ["has no amount to plot", "have no amount to plot"],
  fails: ["does not fit", "do not fit"],
  missing_proof: ["lacks proof", "lack proof"],
  price_too_old: ["has too old a price", "have too old a price"],
};

function verdict(dot: Dot): string {
  return dot.best ? "Best buy" : `${money(dot.extra)} extra`;
}

export function Chart(props: {
  products: Product[];
  /** Under which this tab remembers what is plotted. */
  storageKey: string;
  decision: Decision;
  onProof: (planId: string, column: string, origin: HTMLButtonElement) => void;
}) {
  const { products, decision } = props;
  const sides = ABOUT[decision.inputs.category].chart;
  const [side, setSide] = useState<Side>(() => {
    try {
      return sides.find((s) => s === sessionStorage.getItem(props.storageKey)) ?? sides[0];
    } catch {
      return sides[0];
    }
  });
  const [chosen, setChosen] = useState<string>();
  const dots: Dot[] = [];
  const out: { row: PlanResult; why: string; column: string }[] = [];
  const must = new Set(decision.inputs.needs.filter((n) => n.level === "must").map((n) => n.id));
  for (const row of decision.results) {
    const point = row.chart?.[side];
    const { product, plan } = findPlan(products, row.plan_id);
    if (row.status === "fits" && point && row.bill.usd !== null) {
      dots.push({
        id: row.plan_id,
        product,
        name: planName(products, row.plan_id),
        cost: row.bill.usd,
        gets: point.gets,
        extra: point.extra_usd,
        best: point.best_buy,
      });
    } else if (row.status === "fits") {
      const metered = plan.prices.some((p) => p.metric === side && (p.price?.value || p.percent?.value));
      const what = nameOf(side).toLowerCase();
      out.push({
        row,
        why: metered ? `You pay for all ${what}, so there is no set amount to plot.` : `No ${what} amount is stated.`,
        column: side === "needs_met" ? "result" : side,
      });
    } else {
      // The proof that rules it out, not a fact that is only unknown.
      const wanted = row.status === "fails" ? "fail" : "unknown";
      const blocked = row.checks.find((c) => c.status === wanted && must.has(c.need_id));
      const column = row.status === "price_too_old" ? "age" : blocked ? `need:${blocked.need_id}` : "result";
      out.push({ row, why: row.reasons.join(" "), column });
    }
  }
  const active = dots.find((d) => d.id === chosen) ?? dots.find((d) => d.id === decision.pick) ?? dots[0];
  const samePoint = dots.filter((d) => d.cost === active.cost && d.gets === active.gets);
  const counts = (Object.keys(LEFT_OUT) as PlanResult["status"][]).map((status) => {
    const count = out.filter(({ row }) => row.status === status).length;
    return count ? `${count} ${LEFT_OUT[status][count === 1 ? 0 : 1]}` : "";
  }).filter(Boolean);
  return (
    <section className="card pad" aria-labelledby="value">
      <div className="spread">
        <div>
          <h2 id="value">Best buys</h2>
          <p className="sub">
            {dots.length} of {decision.results.length} plans plotted. No other plan on the chart costs less than a
            best buy and gives as much.<span className="sr"> Use arrow keys to explore points or the plan list.</span>
          </p>
        </div>
        {sides.length > 1 && (
          <Choice
            small
            legend="What to compare with cost"
            name="side"
            value={side}
            options={sides.map((value) => ({ value, label: nameOf(value) }))}
            onChange={(next) => {
              setSide(next);
              try {
                sessionStorage.setItem(props.storageKey, next);
              } catch {
                // Chart selection still works when tab storage is disabled.
              }
            }}
          />
        )}
      </div>
      {active ? (
        <div className="chart-row">
          <Plot dots={dots} side={side} pick={decision.pick} active={active} onChoose={setChosen} />
          <div>
            <div className={active.best ? "callout" : "callout extra"} aria-live="polite">
              <h3 className="named">
                <Logo product={active.product} />
                {active.name}
              </h3>
              <p className="big">
                {money(active.extra)}
                <small> extra you pay</small>
              </p>
              <p>
                {active.best
                  ? `Best buy. No other plan on the chart gives ${gives(side, active.gets)} or more for less.`
                  : `That is above the cheapest plan on the chart with at least ${gives(side, active.gets)}.`}
              </p>
            </div>
            {samePoint.length > 1 && (
              <div className="row">
                <span>{samePoint.length} plans share this point</span>
                {samePoint.map((d) => (
                  <button type="button" key={d.id} className="small" aria-pressed={d === active} onClick={() => setChosen(d.id)}>
                    {d.name}
                  </button>
                ))}
              </div>
            )}
            <ul className="dots" aria-label="Plans on the chart">
              {dots.map((d, index) => (
                <li key={d.id}>
                  <button type="button" aria-pressed={d === active} onClick={() => setChosen(d.id)}
                    tabIndex={d === active ? 0 : -1}
                    onKeyDown={(e) => {
                      if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return;
                      e.preventDefault();
                      const next = (index + (e.key === "ArrowUp" ? -1 : 1) + dots.length) % dots.length;
                      setChosen(dots[next].id);
                      e.currentTarget.closest("ul")!.querySelectorAll("button")[next].focus();
                    }}>
                    <Logo product={d.product} />
                    <span>{d.name}</span>
                    <span className="nums">
                      <strong>{money(d.cost)}</strong>
                      <small>
                        {gives(side, d.gets)}, {verdict(d).toLowerCase()}
                      </small>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        </div>
      ) : (
        <p className="empty">No plan can be plotted here. The reasons are below.</p>
      )}
      {out.length > 0 && (
        <details className="left-out" id="left-out">
          <summary>
            {out.length} {out.length === 1 ? "plan is" : "plans are"} not on the chart: {counts.join(", ")}.
          </summary>
          <ul>
            {out.map(({ row, why, column }) => {
              const { product, plan } = findPlan(products, row.plan_id);
              return (
                <li key={row.plan_id}>
                  <Logo product={product} />
                  <span>
                    <strong>{planName(products, row.plan_id)}</strong>
                    <span className="sub">
                      {row.bill.usd === null ? "Unknown bill" : `${costCell(row, plan).text} a month`}
                    </span>
                  </span>
                  <span>
                    <span className={`verdict ${row.status}`}>
                      <Icon name={RESULT_ICONS[row.status]} />
                      {RESULTS[row.status]}.
                    </span>{" "}
                    {why}
                  </span>
                  <button type="button" className="link" onClick={(e) => props.onProof(row.plan_id, column, e.currentTarget)}>
                    See proof<span className="sr"> for {planName(products, row.plan_id)}</span>
                  </button>
                </li>
              );
            })}
          </ul>
        </details>
      )}
      <a href="#plans">Compare all plans</a>
    </section>
  );
}

function Plot(props: {
  dots: Dot[];
  side: Side;
  pick: string | null;
  active: Dot;
  onChoose: (id: string) => void;
}) {
  const { dots, side, pick } = props;
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const [shown, setShown] = useState<string>();
  useEffect(() => {
    const watch = new ResizeObserver(([entry]) => setWidth(Math.round(entry.contentRect.width)));
    watch.observe(box.current!);
    return () => watch.disconnect();
  }, []);

  // Both sides are stretched at the low end, where most plans sit.
  const topCost = Math.max(10, ...dots.map((d) => d.cost)) * 1.1;
  const across = (cost: number) => Math.log1p(cost / 10) / Math.log1p(topCost / 10);
  const amounts = [...new Set(dots.map((d) => d.gets))].sort((a, b) => a - b);
  const small = amounts.find((a) => a > 0) ?? 1;
  const top = Math.max(small, amounts[amounts.length - 1]);
  const up = (value: number) => Math.log1p(value / small) / Math.log1p(top / small);
  const x = (cost: number) => PAD.left + across(cost) * (width - PAD.left - PAD.right);
  const y = (value: number) => HEIGHT - PAD.bottom - up(value) * (HEIGHT - PAD.top - PAD.bottom);

  // Every dot sits on a labelled line, unless two lines would touch.
  const rows: number[] = [];
  for (const a of [...amounts.filter((v) => v > 0).reverse(), 0]) {
    if (!rows.length || y(a) - y(rows[rows.length - 1]) >= 18) rows.push(a);
  }
  const ticks: number[] = [];
  for (const t of [0, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000, 10000]) {
    if (t <= topCost && (!ticks.length || x(t) - x(ticks[ticks.length - 1]) >= 40)) ticks.push(t);
  }

  const line = dots.filter((d) => d.best).sort((a, b) => a.cost - b.cost || a.gets - b.gets);
  const path = line
    .map((d, i) => (i ? `H${x(d.cost)}V${y(d.gets)}` : `M${x(d.cost)},${y(d.gets)}`))
    .join("");

  // Nothing beats a best buy, so the space above and to its left is free for its name.
  const names: { text: string; left: number; right: number; y: number }[] = [];
  const named = [...line.filter((d) => d.id === pick), ...line.filter((d) => d.id !== pick)];
  for (const d of named) {
    const text = d.id === pick ? `Pick: ${d.name}` : d.name;
    const long = text.length * 8;
    if (long + PAD.left + 8 > width) continue;
    const left = Math.min(Math.max(PAD.left, x(d.cost) - long - 6), width - long - 4);
    const label = { text, left, right: left + long, y: y(d.gets) - 17 };
    const clash = names.some(
      (n) => Math.abs(n.y - label.y) < 17 && n.left < label.right + 6 && label.left < n.right + 6,
    );
    if (!clash) names.push(label);
  }

  // Plans at the same coordinates share a target. Activation cycles through them.
  const groups = new Map<string, Dot[]>();
  for (const dot of dots) {
    const key = `${dot.cost}:${dot.gets}`;
    groups.set(key, [...(groups.get(key) ?? []), dot]);
  }
  const active = dots.find((d) => d.id === shown);
  const marked = active ?? props.active;
  // Draw the API’s “extra you pay” back from the plan it belongs to.
  const gap = marked.best ? null : { from: x(marked.cost - marked.extra), to: x(marked.cost), y: y(marked.gets) };

  const near = active
    ? dots.filter(
        (d) => Math.abs(x(d.cost) - x(active.cost)) < 8 && Math.abs(y(d.gets) - y(active.gets)) < 8,
      )
    : [];

  return (
    <div className="plot-box">
      <ul className="key">
        <li><span className="dot best" /> Best buy</li>
        <li><span className="dot" /> Beaten by another plan</li>
        <li><span className="gap-key" /> Extra you pay</li>
      </ul>
      <div ref={box} className="plot" style={{ height: HEIGHT }}>
        {width > 0 && (
          <svg
            width={width}
            height={HEIGHT}
            role="group"
            aria-label={`${nameOf(side)} against monthly cost. The list next to it has the same numbers.`}
          >
            <g aria-hidden="true">
              <text className="axis" x={0} y={12}>
                {nameOf(side)}, low end stretched
              </text>
              {rows.map((a) => (
                <g key={a}>
                  <line className="grid" x1={PAD.left} x2={width} y1={y(a)} y2={y(a)} />
                  <text className="axis" x={PAD.left - 12} y={y(a) + 4} textAnchor="end">
                    {mark(side, a)}
                  </text>
                </g>
              ))}
              {ticks.map((t) => (
                <text key={t} className="axis" x={x(t)} y={HEIGHT - PAD.bottom + 24} textAnchor="middle">
                  ${number(t)}
                </text>
              ))}
              <text className="axis" x={width} y={HEIGHT - 4} textAnchor="end">
                Cost a month, low end stretched
              </text>
              <path className="best-line" d={path} />
              {gap && <path className="gap" d={`M${gap.from} ${gap.y - 5}v10M${gap.from} ${gap.y}H${gap.to}`} />}
              <circle className="ring" cx={x(marked.cost)} cy={y(marked.gets)} r={12} />
              {names.map((n) => (
                <text key={n.text} className="name" x={n.left} y={n.y}>
                  {n.text}
                </text>
              ))}
            </g>
            {[...groups.values()]
              .sort(([a], [b]) => Number(a.best) - Number(b.best))
              .map((group, index, points) => {
                const d = group[0];
                const selected = group.includes(props.active);
                const choose = () => props.onChoose(group[(group.indexOf(props.active) + 1) % group.length].id);
                return (
                  <g
                    key={d.id}
                    className="point"
                    tabIndex={selected ? 0 : -1}
                    role="button"
                    aria-label={`${group.map((item) => item.name).join(", ")}: ${gives(side, d.gets)}, ${money(d.cost)} a month. ${verdict(d)}`}
                    aria-pressed={selected}
                    onClick={choose}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        choose();
                      } else if (["ArrowLeft", "ArrowRight", "ArrowDown", "ArrowUp"].includes(e.key)) {
                        e.preventDefault();
                        const delta = e.key === "ArrowLeft" || e.key === "ArrowUp" ? -1 : 1;
                        const next = (index + delta + points.length) % points.length;
                        props.onChoose(points[next][0].id);
                        e.currentTarget.ownerSVGElement!.querySelectorAll<SVGGElement>(".point")[next].focus();
                      }
                    }}
                    onPointerEnter={() => setShown(d.id)}
                    onPointerLeave={() => setShown(undefined)}
                    onFocus={() => setShown(d.id)}
                    onBlur={() => setShown(undefined)}
                  >
                    <circle cx={x(d.cost)} cy={y(d.gets)} r={14} fill="transparent" />
                    <circle
                      className={d.best ? "dot-mark best" : "dot-mark"}
                      cx={x(d.cost)}
                      cy={y(d.gets)}
                      r={d.best ? 6.5 : 5}
                    />
                    {group.length > 1 && (
                      <text x={x(d.cost) + 8} y={y(d.gets) - 7}>{group.length}</text>
                    )}
                  </g>
                );
              })}
          </svg>
        )}
        {active && (
          <div
            className="pop"
            aria-hidden="true"
            style={{
              maxWidth: "100%",
              overflowWrap: "anywhere",
              left: Math.max(0, Math.min(width - 230, x(active.cost) - 115)),
              ...(y(active.gets) > HEIGHT / 2
                ? { bottom: HEIGHT - y(active.gets) + 16 }
                : { top: y(active.gets) + 16 }),
            }}
          >
            {near.map((d) => (
              <p key={d.id}>
                <strong>{money(d.cost)} a month</strong>
                <span>{d.name}</span>
                <span>
                  {gives(side, d.gets)}. {verdict(d)}
                </span>
              </p>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
