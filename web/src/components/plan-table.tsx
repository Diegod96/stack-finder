"use client";

import { Fragment, useEffect, useRef } from "react";
import type { Decision, Metric, Need, PlanResult, Report } from "@/api";
import {
  amount,
  amountCell,
  CATEGORIES,
  costCell,
  day,
  findPlan,
  LEVELS,
  METRICS,
  money,
  needCell,
  number,
  oldPrice,
  planLabel,
  planName,
  RESULTS,
  SOURCES,
  STATUSES,
  tableMetrics,
  vendorCurrencies,
  type Cell,
} from "@/facts";
import { RESULT_ICONS } from "./chart";
import { Icon, Logo, Out, Status } from "./ui";

/** One open cell. `jump` is new each time a link elsewhere on the page asks for it. */
export type OpenCell = { planId: string; column: string; jump: number };

type Column =
  | { id: string; title: string; kind: "result" }
  | { id: string; title: string; kind: "cost" }
  | { id: string; title: string; kind: "age" }
  | { id: string; title: string; kind: "need"; need: Need }
  | { id: string; title: string; kind: "amount"; metric: Metric };

function columnsFor(report: Report, decision: Decision): Column[] {
  const { category, needs } = decision.inputs;
  return [
    { id: "result", title: "Result", kind: "result" },
    { id: "cost", title: "Monthly cost", kind: "cost" },
    ...needs
      .filter((n) => n.categories.includes(category))
      .map((need) => ({ id: `need:${need.id}`, title: need.label, kind: "need", need }) as const),
    ...tableMetrics(report.products).map(
      (metric) => ({ id: metric, title: METRICS[metric].name, kind: "amount", metric }) as const,
    ),
    { id: "age", title: "Price checked", kind: "age" },
  ];
}

function cellFor(column: Column, row: PlanResult, report: Report): Cell {
  const { plan } = findPlan(report.products, row.plan_id);
  switch (column.kind) {
    case "result":
      return { status: null, text: RESULTS[row.status], quotes: [], notes: row.reasons };
    case "need":
      return needCell(row, plan, column.need);
    case "amount":
      return amountCell(plan, column.metric);
    case "age":
      return {
        status: null,
        text: plan.prices_checked_at ? day(plan.prices_checked_at) : "Never",
        quotes: costCell(row, plan).quotes,
        notes: [],
      };
    default:
      return costCell(row, plan);
  }
}

export function PlanTable(props: {
  report: Report;
  decision: Decision;
  open?: OpenCell;
  onOpen: (cell?: OpenCell) => void;
}) {
  const { report, decision, open, onOpen } = props;
  const { products } = report;
  const columns = columnsFor(report, decision);
  const scroll = useRef<HTMLDivElement>(null);
  const opener = useRef<HTMLButtonElement>(null);
  const jump = open?.jump ?? 0;

  // A "See proof" link somewhere else on the page brings the person here.
  useEffect(() => {
    if (!jump) return;
    const box = scroll.current;
    const cell = opener.current;
    if (!box || !cell) return;
    const fixed = box.querySelector("th")!.offsetWidth;
    box.scrollLeft = cell.parentElement!.offsetLeft - fixed - 8;
    const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
    cell.focus({ preventScroll: true });
    cell.scrollIntoView({ block: "center", inline: "nearest", behavior: still ? "auto" : "smooth" });
  }, [jump]);

  function close() {
    opener.current?.focus({ preventScroll: true });
    onOpen(undefined);
  }

  const fits = decision.results.filter((r) => r.status === "fits").length;
  return (
    <section className="card" aria-labelledby="plans">
      <div className="pad">
        <h2 id="plans">Compare all plans</h2>
        <p className="sub">
          {fits} of {decision.results.length} plans fit. We compared {products.map((p) => p.name).join(", ")}. Open
          any cell to see your need beside the vendor’s own words.
        </p>
        {decision.results.map((row) => {
          const old = oldPrice(row);
          return (
            old && (
              <p key={row.plan_id} className="aged">
                <Icon name="clock" />
                <span>
                  <strong>{planName(products, row.plan_id)}:</strong> {old.toLowerCase()}. After 30 days a plan
                  cannot be picked.
                </span>
              </p>
            )
          );
        })}
        <ul className="key">
          <li><Status status="verified">: quote found on the vendor’s page</Status></li>
          <li><Status status="unknown">: not stated</Status></li>
          <li><Status status="conflict">: the vendor’s pages disagree</Status></li>
          <li><Status status="failed">: the page did not load</Status></li>
        </ul>
      </div>
      <div ref={scroll} className="scroll" role="region" aria-labelledby="plans" tabIndex={0}>
        <table className="plans">
          <thead>
            <tr>
              <th scope="col">Plan</th>
              {columns.map((c) => (
                <th scope="col" key={c.id}>
                  {c.title}
                  {c.kind === "need" && <small>{LEVELS[c.need.level]}</small>}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {decision.results.map((row) => {
              const { plan, product } = findPlan(products, row.plan_id);
              const shown = open?.planId === row.plan_id ? columns.find((c) => c.id === open.column) : undefined;
              return (
                <Fragment key={row.plan_id}>
                  <tr className={row.plan_id === decision.pick ? "picked" : undefined}>
                    <th scope="row">
                      <span className="named">
                        <Logo product={product} />
                        <span>
                          {product.name} <span className="plan-label">{planLabel(product, plan)}</span>
                          {plan.region && <small>{plan.region}</small>}
                          {row.plan_id === decision.pick && <span className="badge blue">Pick</span>}
                          {row.plan_id === decision.runner_up && <span className="badge">Runner-up</span>}
                        </span>
                      </span>
                    </th>
                    {columns.map((column) => {
                      const cell = cellFor(column, row, report);
                      const here = shown === column;
                      const old = column.kind === "age" && oldPrice(row);
                      return (
                        <td key={column.id}>
                          <button
                            type="button"
                            ref={here ? opener : undefined}
                            className="cell"
                            aria-expanded={here}
                            aria-controls={here ? "proof" : undefined}
                            onClick={() =>
                              onOpen(here ? undefined : { planId: row.plan_id, column: column.id, jump: 0 })
                            }
                          >
                            <span className="sr">
                              {planName(products, row.plan_id)}, {column.title}:{" "}
                            </span>
                            {column.kind === "result" ? (
                              <span className={`verdict ${row.status}`}>
                                <Icon name={RESULT_ICONS[row.status]} />
                                {cell.text}
                              </span>
                            ) : (
                              <span className={/^(No|Over budget)$/.test(cell.text) ? "no" : "value"}>
                                {cell.status && cell.text === STATUSES[cell.status] ? (
                                  <Status status={cell.status} />
                                ) : (
                                  cell.text
                                )}
                              </span>
                            )}
                            {column.kind === "cost" &&
                              vendorCurrencies(plan).map((c) => <small key={c}>Billed in {c}</small>)}
                            {old && <span className="warning"><Icon name="clock" />{old}</span>}
                            {cell.status && cell.text !== STATUSES[cell.status] && <Status status={cell.status} />}
                          </button>
                        </td>
                      );
                    })}
                  </tr>
                  {shown && (
                    <tr className="proof-row">
                      <td colSpan={columns.length + 1}>
                        <Proof row={row} column={shown} report={report} decision={decision} onClose={close} />
                      </td>
                    </tr>
                  )}
                </Fragment>
              );
            })}
          </tbody>
        </table>
      </div>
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
  const { row, column, report, decision, onClose } = props;
  const cell = cellFor(column, row, report);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  });
  return (
    <div id="proof" className="proof" role="region" aria-label="Proof">
      <div className="spread">
        <h3>
          {planName(report.products, row.plan_id)}: {column.title}
        </h3>
        <button type="button" className="small" onClick={onClose}>
          <Icon name="close" />
          Close
        </button>
      </div>
      <div className="sides">
        <section>
          <h4>{column.kind === "cost" ? "How the bill adds up" : "Your project"}</h4>
          <ProjectSide column={column} row={row} decision={decision} />
        </section>
        <section>
          <h4>{column.kind === "result" ? "What the rules found" : "What the vendor says"}</h4>
          {cell.status ? <Status status={cell.status} /> : column.kind === "result" && <p className="lead">{cell.text}</p>}
          {cell.quotes.map(({ about, evidence, price }, i) => (
            <figure key={i}>
              <figcaption className="sub">{about}</figcaption>
              <blockquote>{evidence.quote}</blockquote>
              {price && <p>{price}</p>}
              <p className="sub">
                {evidence.section && `Under “${evidence.section}”. `}Checked {day(evidence.checked_at)}.{" "}
                <Out href={evidence.url}>{evidence.url.replace(/^https?:\/\//, "")}</Out>
              </p>
            </figure>
          ))}
          {cell.notes.map((n) => (
            <p key={n}>{n}</p>
          ))}
          {column.kind === "result"
            ? !cell.notes.length && <p>Every must-have is proven, and the prices are recent enough.</p>
            : !cell.quotes.length && <p className="sub">There is no quote to show.</p>}
        </section>
      </div>
    </div>
  );
}

function ProjectSide({ column, row, decision }: { column: Column; row: PlanResult; decision: Decision }) {
  const { size, needs, category } = decision.inputs;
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
          <dt>Total a month, {size.label.toLowerCase()}</dt>
          <dd>{row.bill.usd === null ? "Unknown" : money(row.bill.usd)}</dd>
        </div>
      </dl>
    );
  }
  if (column.kind === "amount") {
    const { value, low, high } = size.usage[column.metric];
    return (
      <>
        <p className="lead">
          {amount(column.metric, value)} for {size.label.toLowerCase()}
        </p>
        <p className="sub">
          {low === high ? "Set exactly." : `Our guess. Likely ${number(low)} to ${number(high)}.`}
        </p>
      </>
    );
  }
  if (column.kind === "age") {
    return (
      <>
        <p className="lead">{row.price_age_days == null ? "Never checked" : (oldPrice(row) ?? "Checked in the last 7 days")}</p>
        <p>We warn you after 7 days. After 30 days a plan cannot be picked until its price is checked again.</p>
      </>
    );
  }
  if (column.kind === "result") {
    const must = needs.filter((n) => n.level === "must" && n.categories.includes(category));
    return (
      <>
        <p className="lead">
          Must-haves for the {CATEGORIES[category]}
        </p>
        {must.length ? (
          <ul className="bullets">
            {must.map((n) => (
              <li key={n.id}>{n.label}</li>
            ))}
          </ul>
        ) : (
          <p>None set.</p>
        )}
      </>
    );
  }
  const { need } = column;
  return (
    <>
      <p className="lead">
        {need.label}
        {need.test.type === "budget" &&
          need.level !== "unknown" &&
          `: up to ${money(need.test.max_usd_per_month)} a month`}
      </p>
      <p className="sub">
        {LEVELS[need.level]}. {SOURCES[need.source]}.
      </p>
      <p>{need.why}</p>
      {need.evidence.map((e) => (
        <figure key={e.url}>
          <pre tabIndex={0}>{e.snippet}</pre>
          <p className="sub">
            <Out href={e.url}>
              {e.path}:{e.line}
            </Out>
          </p>
        </figure>
      ))}
    </>
  );
}
