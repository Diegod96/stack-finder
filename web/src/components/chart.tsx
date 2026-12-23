"use client";

import { useEffect, useRef, useState } from "react";
import type { Decision, PlanResult, Product } from "@/api";
import { amount, money, number, planName, RESULTS } from "@/facts";
import { Choice } from "./ui";

const SIDES = {
  memory_gb: "Memory",
  storage_gb: "Storage",
  transfer_gb: "Data transfer",
  needs_met: "Needs met",
};
type Side = keyof typeof SIDES;
type Dot = {
  id: string;
  name: string;
  cost: number;
  gets: number;
  extra: number;
  best: boolean;
};

const HEIGHT = 380;
const PAD = { left: 64, right: 20, top: 58, bottom: 48 };

function gives(side: Side, value: number): string {
  return side === "needs_met" ? `${number(value)} met` : amount(side, value);
}

function verdict(dot: Dot): string {
  return dot.best ? "Best buy" : `${money(dot.extra)} extra`;
}

export function Chart({ products, decision }: { products: Product[]; decision: Decision }) {
  const [side, setSide] = useState<Side>("memory_gb");
  const dots: Dot[] = [];
  const out: { row: PlanResult; why: string }[] = [];
  for (const row of decision.results) {
    const point = row.chart[side];
    if (row.status === "fits" && point && row.bill.usd !== null) {
      dots.push({
        id: row.plan_id,
        name: planName(products, row.plan_id),
        cost: row.bill.usd,
        gets: point.gets,
        extra: point.extra_usd,
        best: point.best_buy,
      });
    } else {
      const why =
        row.status === "fits"
          ? `It fits, but no ${SIDES[side].toLowerCase()} amount is stated.`
          : row.reasons.join(" ");
      out.push({ row, why });
    }
  }
  return (
    <section aria-labelledby="value">
      <h3 id="value">What you get for the money</h3>
      <p className="muted">
        Nothing else that fits costs less and gives as much as a best buy. “Extra” is what a plan
        costs above the cheapest one that gives at least as much.
      </p>
      <Choice
        legend="What to compare with cost"
        name="side"
        value={side}
        options={(Object.keys(SIDES) as Side[]).map((value) => ({ value, label: SIDES[value] }))}
        onChange={setSide}
      />
      {dots.length ? (
        <div className="chart-row">
          <Plot dots={dots} side={side} pick={decision.pick} />
          <table className="extra">
            <thead>
              <tr>
                <th scope="col">Plan</th>
                <th scope="col">{SIDES[side]}</th>
                <th scope="col">Cost a month</th>
                <th scope="col">Extra you pay</th>
              </tr>
            </thead>
            <tbody>
              {dots.map((d) => (
                <tr key={d.id}>
                  <th scope="row">{d.name}</th>
                  <td>{side === "needs_met" ? number(d.gets) : amount(side, d.gets)}</td>
                  <td>{money(d.cost)}</td>
                  <td>{d.best ? "Best buy" : money(d.extra)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="empty">No plan can be plotted here. The reasons are below.</p>
      )}
      {out.length > 0 && (
        <>
          <h4>Not on the chart</h4>
          <ul className="reasons">
            {out.map(({ row, why }) => (
              <li key={row.plan_id}>
                <strong>{planName(products, row.plan_id)}</strong> <em>{RESULTS[row.status]}</em>
                <span>{why}</span>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}

function Plot({ dots, side, pick }: { dots: Dot[]; side: Side; pick: string | null }) {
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
    const long = text.length * 6.8;
    const left = Math.min(Math.max(2, x(d.cost) - long - 6), width - long);
    const label = { text, left, right: left + long, y: y(d.gets) - 12 };
    const clash = names.some(
      (n) => Math.abs(n.y - label.y) < 17 && n.left < label.right + 6 && label.left < n.right + 6,
    );
    if (!clash) names.push(label);
  }

  const active = dots.find((d) => d.id === shown);
  const near = active
    ? dots.filter(
        (d) => Math.abs(x(d.cost) - x(active.cost)) < 8 && Math.abs(y(d.gets) - y(active.gets)) < 8,
      )
    : [];

  return (
    <div className="plot-box">
      <ul className="key">
        <li><span className="dot best" /> Best buy</li>
        <li><span className="dot" /> Not a best buy</li>
      </ul>
      <div ref={box} className="plot" style={{ height: HEIGHT }}>
        {width > 0 && (
          <svg
            width={width}
            height={HEIGHT}
            role="group"
            aria-label={`${SIDES[side]} against monthly cost. The table next to it has the same numbers.`}
          >
            <g aria-hidden="true">
              <text className="axis" x={0} y={12}>
                {SIDES[side]}
              </text>
              {rows.map((a) => (
                <g key={a}>
                  <line className="grid" x1={PAD.left} x2={width} y1={y(a)} y2={y(a)} />
                  <text className="axis" x={PAD.left - 12} y={y(a) + 4} textAnchor="end">
                    {side === "needs_met" || !a ? number(a) : amount(side, a)}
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
              {names.map((n) => (
                <text key={n.text} className="name" x={n.left} y={n.y}>
                  {n.text}
                </text>
              ))}
            </g>
            {[...dots]
              .sort((a, b) => Number(a.best) - Number(b.best))
              .map((d) => (
                <g
                  key={d.id}
                  className="point"
                  tabIndex={0}
                  role="img"
                  aria-label={`${d.name}: ${gives(side, d.gets)}, ${money(d.cost)} a month. ${verdict(d)}`}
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
                </g>
              ))}
          </svg>
        )}
        {active && (
          <div
            className="tip"
            aria-hidden="true"
            style={{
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
