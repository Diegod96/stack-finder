"use client";

import { Fragment, useEffect, useRef, useState, type RefObject } from "react";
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
  neverSleeps,
  noTeams,
  number,
  oldPrice,
  planLabel,
  planName,
  RESULTS,
  shownQuote,
  SOURCES,
  STATUSES,
  tableMetrics,
  vendorCurrencies,
  type Cell,
} from "@/facts";
import { ABOUT } from "@/categories";
import { RESULT_ICONS } from "./chart";
import { Icon, Logo, Out, Status, useNarrow } from "./ui";

/** One open cell. `jump` is new each time a link elsewhere on the page asks for it. */
export type OpenCell = { planId: string; column: string; jump: number; origin?: HTMLButtonElement };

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
      .filter((n) => n.categories.includes(category) && !noBudget(n))
      .map((need) => ({ id: `need:${need.id}`, title: need.label, kind: "need", need }) as const),
    ...tableMetrics(report.products, category).map(
      (metric) => ({ id: metric, title: METRICS[metric].name, kind: "amount", metric }) as const,
    ),
    { id: "age", title: "Price checked", kind: "age" },
  ];
}

/** What a column is styled by. */
const kindOf = (column: Column) => `col-${column.kind === "amount" ? column.metric : column.kind}`;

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

/** With no budget set, its column would say "Not set" on every row. */
const noBudget = (n: Need) => n.test.type === "budget" && n.level === "unknown";

/** The columns past the right edge, and those behind the plan names, which stay in place. One that
 *  only loses its empty side padding is not hidden. */
function hiddenColumns(box: HTMLElement): { before: HTMLElement[]; after: HTMLElement[] } {
  const [names, ...columns] = box.querySelectorAll<HTMLElement>("thead th");
  const left = names.getBoundingClientRect().right - 12;
  const right = box.getBoundingClientRect().right + 12;
  return {
    before: columns.filter((th) => th.getBoundingClientRect().left < left),
    after: columns.filter((th) => th.getBoundingClientRect().right > right),
  };
}

type Shared = {
  report: Report;
  decision: Decision;
  columns: Column[];
  open?: OpenCell;
  /** The button of the open cell. */
  opener: RefObject<HTMLButtonElement | null>;
  onOpen: (cell?: OpenCell) => void;
  onClose: () => void;
};

export function PlanTable(props: {
  report: Report;
  decision: Decision;
  open?: OpenCell;
  onOpen: (cell?: OpenCell) => void;
}) {
  const { report, decision, open, onOpen } = props;
  const { products } = report;
  const columns = columnsFor(report, decision);
  const narrow = useNarrow();
  const scroll = useRef<HTMLDivElement>(null);
  const opener = useRef<HTMLButtonElement>(null);
  const [hidden, setHidden] = useState(0);
  const [passed, setPassed] = useState(0);
  const jump = open?.jump;

  // Focus the proof itself so the next Tab reaches Close instead of the rest of the row.
  useEffect(() => {
    if (jump === undefined) return;
    const box = scroll.current;
    const cell = opener.current;
    if (!cell) return;
    if (box) box.scrollLeft = cell.parentElement!.offsetLeft - box.querySelector("th")!.offsetWidth - 8;
    const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const target = document.getElementById("proof-title") ?? cell;
    target.focus({ preventScroll: true });
    target.scrollIntoView({ block: "center", inline: "nearest", behavior: still ? "auto" : "smooth" });
  }, [jump, open?.planId, open?.column, narrow]);

  // Another size is a new answer, so the results and costs come back into view.
  const size = decision.inputs.size.name;
  useEffect(() => {
    if (scroll.current) scroll.current.scrollLeft = 0;
  }, [size]);

  // Counts the columns out of view, so the page can say they are there.
  useEffect(() => {
    const box = scroll.current;
    if (!box) return;
    const count = () => {
      const { before, after } = hiddenColumns(box);
      setHidden(after.length);
      setPassed(before.length);
    };
    const watch = new ResizeObserver(count);
    watch.observe(box);
    watch.observe(box.querySelector("table")!);
    box.addEventListener("scroll", count, { passive: true });
    return () => {
      watch.disconnect();
      box.removeEventListener("scroll", count);
      setHidden(0);
      setPassed(0);
    };
  }, [narrow]);

  function showMore() {
    const box = scroll.current!;
    // This button goes away at the last column, so the keyboard moves on to the table.
    box.focus({ preventScroll: true });
    // The first cut-off column lands just right of the plan names, which stay in place.
    const [next] = hiddenColumns(box).after;
    if (next) box.scrollLeft = next.offsetLeft - box.querySelector("th")!.offsetWidth;
  }

  function showFirst() {
    const box = scroll.current!;
    box.focus({ preventScroll: true });
    box.scrollLeft = 0;
  }

  function close() {
    const target = open?.origin?.isConnected ? open.origin : opener.current;
    target?.focus({ preventScroll: true });
    target?.scrollIntoView({ block: "center", inline: "nearest" });
    onOpen(undefined);
  }

  const fits = decision.results.filter((r) => r.status === "fits").length;
  const unset = decision.inputs.needs.some((n) => n.categories.includes(decision.inputs.category) && noBudget(n));
  // Its column can go away, for example when a budget is undone.
  const gone = !!open && !columns.some((c) => c.id === open.column);
  useEffect(() => {
    if (gone) onOpen(undefined);
  }, [gone, onOpen]);
  const warnings = new Map<string, string[]>();
  for (const row of decision.results) {
    const old = oldPrice(row);
    if (!old) continue;
    const checked = findPlan(products, row.plan_id).plan.prices_checked_at;
    const label = checked ? `${old}, checked ${day(checked)}` : old;
    warnings.set(label, [...(warnings.get(label) ?? []), planName(products, row.plan_id)]);
  }
  const shared = { report, decision, columns, open, opener, onOpen, onClose: close };
  return (
    <section className="card" aria-labelledby="plans">
      <div className="pad">
        <h2 id="plans" tabIndex={-1}>Compare all plans</h2>
        <a href="#after-plans" className="skip">Skip comparison</a>
        <p className="sub">
          {fits} of {decision.results.length} plans fit.{" "}
          {narrow
            ? "Open a plan to see its facts, then a fact to see the vendor’s own words."
            : (
              <>
                Select a value for its source.<span className="sr"> Use arrow keys to move between values.</span>
              </>
            )}
          {unset && " Budget is not set."}
        </p>
        {warnings.size > 0 && (
          <details>
            <summary className="warning">Older prices ({[...warnings.values()].flat().length} plans). Prices over 30 days old are ineligible at evaluation.</summary>
            {[...warnings].map(([label, names]) => <p key={label}>{label}: {names.join(", ")}</p>)}
          </details>
        )}
        <p className="sub">Every value has a quote from the vendor’s page unless it is marked.</p>
        <div className="table-key">
          <ul className="key">
            <li><Status status="unknown">: not stated</Status></li>
            <li><Status status="conflict">: the vendor’s pages disagree</Status></li>
            <li><Status status="failed">: the page did not load</Status></li>
          </ul>
          {/* Keeps its space when no column is hidden, so the table stays put. */}
          {!narrow && (
            <button
              type="button"
              className="small"
              style={{ visibility: hidden ? "visible" : "hidden" }}
              onClick={showMore}
            >
              {hidden} more {hidden === 1 ? "column" : "columns"}
              <Icon name="arrow" />
            </button>
          )}
        </div>
      </div>
      {narrow ? (
        <PlanList {...shared} />
      ) : (
        <div className={hidden ? "wide more" : "wide"}>
          <div ref={scroll} className="scroll" role="region" aria-labelledby="plans" tabIndex={0}>
            <WideTable {...shared} passed={passed} onFirst={showFirst} />
          </div>
        </div>
      )}
    </section>
  );
}

function WideTable(props: Shared & { passed: number; onFirst: () => void }) {
  const { report, decision, columns, open, opener, onOpen, onClose, passed } = props;
  const { products } = report;
  const [position, setPosition] = useState({ row: 0, col: 0 });
  const currentRow = Math.min(position.row, decision.results.length - 1);
  const currentColumn = Math.min(position.col, columns.length - 1);
  return (
    <table className="plans">
      <thead>
        <tr>
          <th scope="col">
            Plan{" "}
            {passed > 0 && (
              <button type="button" className="link" onClick={props.onFirst}>
                Back to the first {passed === 1 ? "column" : `${passed} columns`}
              </button>
            )}
          </th>
          {columns.map((c) => (
            <th scope="col" key={c.id} className={kindOf(c)}>
              {c.title}
              {c.kind === "need" && <small>{LEVELS[c.need.level]}</small>}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {decision.results.map((row, rowIndex) => {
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
                      <Rank row={row} decision={decision} />
                    </span>
                  </span>
                </th>
                {columns.map((column, colIndex) => {
                  const here = shown === column;
                  return (
                    <td key={column.id} className={kindOf(column)}>
                      <button
                        type="button"
                        ref={here ? opener : undefined}
                        className="cell"
                        title={column.title}
                        tabIndex={rowIndex === currentRow && colIndex === currentColumn ? 0 : -1}
                        onFocus={(e) => {
                          setPosition({ row: rowIndex, col: colIndex });
                          const box = e.currentTarget.closest(".scroll")!;
                          const left = box.querySelector("th")!.getBoundingClientRect().right;
                          const rect = e.currentTarget.getBoundingClientRect();
                          if (rect.left < left) box.scrollLeft -= left - rect.left + 4;
                          else if (rect.right > box.getBoundingClientRect().right - 30) {
                            box.scrollLeft += rect.right - box.getBoundingClientRect().right + 30;
                          }
                        }}
                        onKeyDown={(e) => {
                          if (e.key === "Escape" && here) return onClose();
                          const dx = Number(e.key === "ArrowRight") - Number(e.key === "ArrowLeft");
                          const dy = Number(e.key === "ArrowDown") - Number(e.key === "ArrowUp");
                          if ((!dx && !dy) || e.altKey || e.ctrlKey || e.metaKey) return;
                          e.preventDefault();
                          const rows = e.currentTarget.closest("tbody")!.querySelectorAll("tr:not(.proof-row)");
                          rows[rowIndex + dy]?.querySelectorAll<HTMLButtonElement>(".cell")[colIndex + dx]?.focus();
                        }}
                        aria-expanded={here}
                        aria-controls={here ? "proof" : undefined}
                        onClick={() =>
                          onOpen(here ? undefined : { planId: row.plan_id, column: column.id, jump: 0 })
                        }
                      >
                        <span className="sr">
                          {planName(products, row.plan_id)}, {column.title}:{" "}
                        </span>
                        <CellText column={column} row={row} report={report} />
                      </button>
                    </td>
                  );
                })}
              </tr>
              {shown && (
                <tr className="proof-row">
                  <td colSpan={columns.length + 1}>
                    <Proof row={row} column={shown} report={report} decision={decision} onClose={onClose} />
                  </td>
                </tr>
              )}
            </Fragment>
          );
        })}
      </tbody>
    </table>
  );
}

/** The same facts on a small screen: one plan at a time, and nothing to scroll sideways. */
function PlanList({ report, decision, columns, open, opener, onOpen, onClose }: Shared) {
  const { products } = report;
  // The pick starts open. After that, each plan stays how the person left it.
  const [chosen, setChosen] = useState<Record<string, boolean>>({});
  const choose = (id: string, show: boolean) => setChosen((now) => ({ ...now, [id]: show }));
  // A proof opens its plan, which then stays open when the proof closes or another one opens.
  if (open && !chosen[open.planId]) choose(open.planId, true);
  return (
    <ul className="plan-list">
      {decision.results.map((row) => {
        const id = row.plan_id;
        const { plan, product } = findPlan(products, id);
        const shown = open?.planId === id ? columns.find((c) => c.id === open.column) : undefined;
        const unfolded = chosen[id] ?? id === decision.pick;
        const cost = costCell(row, plan);
        return (
          <li key={id} className={id === decision.pick ? "picked" : undefined}>
            <button
              type="button"
              className="plan-head"
              aria-expanded={unfolded}
              aria-controls={unfolded ? `facts-${id}` : undefined}
              onClick={() => {
                choose(id, !unfolded);
                if (shown) onOpen(undefined);
              }}
            >
              <Logo product={product} />
              <span className="plan-words">
                <span>
                  {product.name} <span className="plan-label">{planLabel(product, plan)}</span>
                </span>
                <span className="row">
                  <Verdict row={row} />
                  <Rank row={row} decision={decision} />
                </span>
              </span>
              <span className="plan-price">
                {row.bill.usd === null ? <Status status={cost.status ?? "unknown"} /> : cost.text}
                {row.bill.usd !== null && <small>a month</small>}
                {vendorCurrencies(plan).map((c) => <small key={c}>Billed in {c}</small>)}
              </span>
              <Icon name="down" />
            </button>
            {unfolded && (
              <ul id={`facts-${id}`} className="facts" aria-label={planName(products, id)}>
                {plan.region && (
                  <li className="region">
                    <span>Region</span>
                    <span>{plan.region}</span>
                  </li>
                )}
                {columns.map((column) => {
                  const here = shown === column;
                  return (
                    <li key={column.id}>
                      <button
                        type="button"
                        ref={here ? opener : undefined}
                        className="fact"
                        onKeyDown={(e) => e.key === "Escape" && here && onClose()}
                        aria-expanded={here}
                        aria-controls={here ? "proof" : undefined}
                        onClick={() => onOpen(here ? undefined : { planId: id, column: column.id, jump: 0 })}
                      >
                        <span className="fact-name">
                          {column.title}
                          {column.kind === "need" && <small>{LEVELS[column.need.level]}</small>}
                        </span>
                        <span className="fact-value">
                          <CellText column={column} row={row} report={report} />
                        </span>
                        <Icon name="next" />
                      </button>
                      {here && (
                        <Proof row={row} column={column} report={report} decision={decision} onClose={onClose} />
                      )}
                    </li>
                  );
                })}
              </ul>
            )}
          </li>
        );
      })}
    </ul>
  );
}

function Rank({ row, decision }: { row: PlanResult; decision: Decision }) {
  if (row.plan_id === decision.pick) return <span className="badge blue">Pick</span>;
  if (row.plan_id === decision.runner_up) return <span className="badge">Runner-up</span>;
  return null;
}

function Verdict({ row }: { row: PlanResult }) {
  return (
    <span className={`verdict ${row.status}`}>
      <Icon name={RESULT_ICONS[row.status]} />
      {RESULTS[row.status]}
    </span>
  );
}

/** What a cell says before it is opened. */
function CellText({ column, row, report }: { column: Column; row: PlanResult; report: Report }) {
  if (column.kind === "result") return <Verdict row={row} />;
  const cell = cellFor(column, row, report);
  const old = column.kind === "age" && oldPrice(row);
  const bare = cell.status && cell.text === STATUSES[cell.status];
  return (
    <>
      <span className={/^(No|Over budget)$/.test(cell.text) ? "no" : "value"}>
        {bare && cell.status && cell.status !== "verified" ? (
          <Status status={cell.status} />
        ) : column.kind === "amount" ? (
          // The amount, and below it what happens past it.
          cell.text.split("; ").map((part) => {
            const [most, past] = part.split(", then ");
            return (
              <span key={part} className="part">
                {most}
                {past && <small>then {past}</small>}
              </span>
            );
          })
        ) : (
          cell.text
        )}
      </span>
      {column.kind === "cost" &&
        vendorCurrencies(findPlan(report.products, row.plan_id).plan).map((c) => <small key={c}>Billed in {c}</small>)}
      {old && <span className="warning"><Icon name="clock" />{old}</span>}
      {/* Only what is not proven is marked. The rest is still said to a screen reader. */}
      {cell.status === "verified" ? (
        <span className="sr">{STATUSES.verified}</span>
      ) : (
        cell.status && !bare && <Status status={cell.status} />
      )}
    </>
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
  return (
    <div id="proof" className="proof" role="region" aria-labelledby="proof-title"
      onKeyDown={(e) => e.key === "Escape" && onClose()}>
      <div className="spread">
        <h3 id="proof-title" tabIndex={-1}>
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
              <blockquote>{shownQuote(evidence.quote)}</blockquote>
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
            ? !cell.notes.length && <p>At evaluation, every must-have was proven and prices were recent enough.</p>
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
  if (column.kind === "amount" && column.metric === "active_hours" && neverSleeps(decision.inputs)) {
    return (
      <>
        <p className="lead">{amount("active_hours", 730)} a month</p>
        <p className="sub">The project must never sleep, so it counts as busy all month.</p>
      </>
    );
  }
  if (column.kind === "amount" && column.metric === "teams" && noTeams(decision.inputs)) {
    return <p className="sub">Not used now. Teams count only when they are a must-have.</p>;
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
        <p className="lead">{row.price_age_days == null ? "Never checked" : (oldPrice(row) ?? "Checked within 7 days of evaluation")}</p>
        <p>We warn you after 7 days. After 30 days a plan cannot be picked until its price is checked again.</p>
      </>
    );
  }
  if (column.kind === "result") {
    const must = needs.filter((n) => n.level === "must" && n.categories.includes(category));
    return (
      <>
        <p className="lead">
          Must-haves for the {ABOUT[category].noun}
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
