"use client";

import { useEffect, useRef, useState } from "react";
import type { Decision, Metric, Need, PlanResult, Report } from "@/api";
import {
  amount,
  amountCell,
  costCell,
  day,
  findPlan,
  LEVELS,
  METRICS,
  money,
  needCell,
  number,
  oldPrice,
  planName,
  result,
  RESULTS,
  SOURCES,
  STATUSES,
  tableMetrics,
  vendorCurrencies,
  type Cell,
} from "@/facts";
import { Mark, Out } from "./ui";

type Column = { kind: "cost" } | { kind: "need"; need: Need } | { kind: "amount"; metric: Metric };

function title(column: Column): string {
  if (column.kind === "cost") return "Monthly cost";
  return column.kind === "need" ? column.need.label : METRICS[column.metric].name;
}

function cellFor(column: Column, row: PlanResult, report: Report): Cell {
  const { plan } = findPlan(report.products, row.plan_id);
  if (column.kind === "cost") return costCell(row, plan);
  return column.kind === "need" ? needCell(row, plan, column.need) : amountCell(plan, column.metric);
}

export function PlanTable({ report, decision }: { report: Report; decision: Decision }) {
  const [open, setOpen] = useState<{ turn: number; planId: string; column: number }>();
  const { products } = report;
  const { category, needs } = decision.inputs;
  const columns: Column[] = [
    { kind: "cost" },
    ...needs
      .filter((n) => n.categories.includes(category))
      .map((need) => ({ kind: "need", need }) as const),
    ...tableMetrics(products).map((metric) => ({ kind: "amount", metric }) as const),
  ];
  return (
    <section aria-labelledby="plans">
      <h3 id="plans">Every plan, with proof</h3>
      <p className="muted">
        We compared {decision.results.length} plans from {products.map((p) => p.name).join(", ")}. Open a
        cell to see the vendor’s own words.
      </p>
      <ul className="key">
        <li><Mark status="verified" /> Verified: quote found on the vendor’s page</li>
        <li><Mark status="unknown" /> Unknown: not stated</li>
        <li><Mark status="conflict" /> Conflict: the vendor’s pages disagree</li>
        <li><Mark status="failed" /> Failed: the page did not load</li>
      </ul>
      <div className="scroll" role="region" aria-labelledby="plans" tabIndex={0}>
        <table className="plans">
          <thead>
            <tr>
              <th scope="col">Plan</th>
              {columns.map((c) => (
                <th scope="col" key={title(c)}>
                  {title(c)}
                  {c.kind === "need" && <span className="muted small">{LEVELS[c.need.level]}</span>}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {decision.results.map((row) => {
              const { plan } = findPlan(products, row.plan_id);
              const old = oldPrice(row);
              const role =
                row.plan_id === decision.pick
                  ? "The pick"
                  : row.plan_id === decision.runner_up
                    ? "Runner-up"
                    : RESULTS[row.status];
              return (
                <tr key={row.plan_id} className={row.plan_id === decision.pick ? "picked" : undefined}>
                  <th scope="row">
                    {planName(products, row.plan_id)}
                    <span className={`small result ${row.status}`}>{role}</span>
                    {plan.region && <span className="muted small">{plan.region}</span>}
                  </th>
                  {columns.map((column, i) => {
                    const cell = cellFor(column, row, report);
                    return (
                      <td key={title(column)}>
                        <button
                          className="cell"
                          aria-haspopup="dialog"
                          onClick={() => setOpen({ turn: (open?.turn ?? 0) + 1, planId: row.plan_id, column: i })}
                        >
                          <span className="cell-main">
                            {cell.status && <Mark status={cell.status} />}
                            <span className={/^(No|Over budget)$/.test(cell.text) ? "no" : undefined}>
                              {cell.text}
                            </span>
                          </span>
                          {cell.status && cell.text !== STATUSES[cell.status] && (
                            <span className="sr">{STATUSES[cell.status]}</span>
                          )}
                          {column.kind === "cost" && (
                            <span className="small muted">
                              {vendorCurrencies(plan).map((c) => `Billed in ${c}. `)}
                              {plan.prices_checked_at
                                ? `Checked ${day(plan.prices_checked_at)}`
                                : "Never checked"}
                              {old && <span className="warning">⚠ {old}</span>}
                            </span>
                          )}
                        </button>
                      </td>
                    );
                  })}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {open && (
        // A new key each time, so a cell opens even if the last close event has not arrived yet.
        <Proof
          // Looked up again each time, so an open cell follows a new answer.
          key={open.turn}
          row={result(decision, open.planId)}
          column={columns[open.column]}
          report={report}
          decision={decision}
          onClose={() => setOpen(undefined)}
        />
      )}
    </section>
  );
}

function Proof(props: {
  row: PlanResult;
  column: Column;
  report: Report;
  decision: Decision;
  onClose: () => void;
}) {
  const { row, column, report, decision } = props;
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const element = dialog.current!;
    if (!element.open) element.showModal();
  }, []);
  const cell = cellFor(column, row, report);
  return (
    <dialog
      ref={dialog}
      aria-labelledby="proof"
      onClose={props.onClose}
      onClick={(e) => e.target === dialog.current && dialog.current.close()}
    >
      <div className="proof">
        <header>
          <div>
            <h3 id="proof">
              {title(column)}: {planName(report.products, row.plan_id)}
            </h3>
            <p className="cell-main">
              {cell.status && <Mark status={cell.status} />}
              <span>
                {cell.text}
                {cell.status && cell.text !== STATUSES[cell.status] && `, ${STATUSES[cell.status].toLowerCase()}`}
              </span>
            </p>
          </div>
          <button onClick={() => dialog.current?.close()}>Close</button>
        </header>
        <div className="sides">
          <section>
            <h4>{column.kind === "cost" ? "How the bill adds up" : "What your project needs"}</h4>
            <ProjectSide column={column} row={row} decision={decision} />
          </section>
          <section>
            <h4>What the vendor says</h4>
            {cell.quotes.map(({ about, evidence, price }, i) => (
              <figure key={i}>
                <figcaption className="small muted">{about}</figcaption>
                <blockquote>{evidence.quote}</blockquote>
                {price && <p className="small">{price}</p>}
                <p className="small muted">
                  {evidence.section && `Under “${evidence.section}”. `}Checked {day(evidence.checked_at)}.{" "}
                  <Out href={evidence.url}>Open the page</Out>
                </p>
              </figure>
            ))}
            {!cell.quotes.length && <p>No quote to show.</p>}
            {cell.notes.length > 0 && (
              <ul className="notes small">
                {cell.notes.map((n) => (
                  <li key={n}>{n}</li>
                ))}
              </ul>
            )}
          </section>
        </div>
      </div>
    </dialog>
  );
}

function ProjectSide({ column, row, decision }: { column: Column; row: PlanResult; decision: Decision }) {
  if (column.kind === "cost") {
    return (
      <dl className="bill">
        {row.bill.lines.map((line, i) => (
          <div key={i}>
            <dt>{line.label}</dt>
            <dd>{line.usd < 0 ? `-${money(-line.usd)}` : money(line.usd)}</dd>
          </div>
        ))}
        <div>
          <dt>Total a month, {decision.inputs.size.label.toLowerCase()}</dt>
          <dd>{row.bill.usd === null ? "Unknown" : money(row.bill.usd)}</dd>
        </div>
      </dl>
    );
  }
  if (column.kind === "amount") {
    const { value, low, high } = decision.inputs.size.usage[column.metric];
    return (
      <>
        <p>
          <strong>{amount(column.metric, value)}</strong> for {decision.inputs.size.label.toLowerCase()}
        </p>
        <p className="small muted">
          {low === high ? "Set exactly." : `Our guess. Likely ${number(low)} to ${number(high)}.`}
        </p>
      </>
    );
  }
  const { need } = column;
  return (
    <>
      <p>
        <strong>{need.label}</strong>
        {need.test.type === "budget" &&
          need.level !== "unknown" &&
          `: up to ${money(need.test.max_usd_per_month)} a month`}
      </p>
      <p className="small muted">
        {LEVELS[need.level]}. {SOURCES[need.source]}.
      </p>
      <p>{need.why}</p>
      {need.evidence.map((e) => (
        <figure key={e.url}>
          <pre tabIndex={0}>{e.snippet}</pre>
          <p className="small">
            <Out href={e.url}>
              {e.path}:{e.line}
            </Out>
          </p>
        </figure>
      ))}
    </>
  );
}
