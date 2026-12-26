import { useState } from "react";
import type { Decision, Report } from "@/api";
import {
  costCell,
  day,
  explanationFor,
  findPlan,
  goodToKnow,
  headline,
  money,
  planLabel,
  planName,
  priceAgeNotice,
  priceWords,
  result,
  vendorCurrencies,
} from "@/facts";
import { ABOUT } from "@/categories";
import { Icon, Logo, Out } from "./ui";

export function Answer(props: {
  report: Report;
  decision: Decision;
  /** Set when nothing fits: what the API picks once the budget is taken away. */
  noBudget: Decision | null;
  onPrefer: (planId: string | null) => void;
  onProof: (planId: string, column: string, origin: HTMLButtonElement) => void;
  onBudget: (usd: number) => void;
}) {
  const { report, decision } = props;
  const { products } = report;
  const { category, size } = decision.inputs;
  const [openedAt] = useState(() => Date.now());
  const ageNotice = priceAgeNotice(report, decision, openedAt);
  const basis = decision === report.decision
    ? `Snapshot from ${day(report.created_at)}`
    : report.recorded ? `Recalculated as of ${day(report.created_at)}` : "Recalculated from saved prices";
  const context = (
    <>
      <span className="sub">{ABOUT[category].title}, {size.label.toLowerCase()} · {basis}</span>
      {ageNotice && <span className="aged">{ageNotice}</span>}
      <a href="#plans">Compare all plans</a>
    </>
  );
  const cost = (id: string) => costCell(result(decision, id), findPlan(products, id).plan).text;

  const openNeeds = decision.open_needs ?? [];
  const flip =
    decision.flip?.sentence ??
    (Object.values(size.usage).some(({ low, high }) => low !== high)
      ? "No amount we are unsure of changes it within its likely range."
      : `Every amount is set exactly${openNeeds.length ? "" : ", so nothing is left to test"}.`);
  const research = (
    <div>
      <dt><Icon name="coin" />Research cost</dt>
      <dd>
        <strong>{money(report.research_cost_usd)}</strong> to look all this up. Not part of the tool’s price.
      </dd>
    </div>
  );
  const change = (
    <div>
      <dt><Icon name="swap" />What would change it</dt>
      <dd>
        {openNeeds.length > 0 && (
          <ul className="bullets">
            {openNeeds.map((n) => (
              <li key={n.need_id}>{n.sentence}</li>
            ))}
          </ul>
        )}
        {flip}
      </dd>
    </div>
  );

  if (decision.outcome === "tie") {
    return (
      <section className="card hero" aria-labelledby="answer">
        <div className="hero-body">
          <p className="row">
            <span className="badge blue"><Icon name="help" />Tie for first</span>
            {context}
          </p>
          <h2 id="answer" className="hero-title">Which do you prefer?</h2>
          <p className="hero-why">{decision.summary}</p>
          <div className="row">
            {decision.tied.map((id) => (
              <button type="button" key={id} onClick={() => props.onPrefer(id)}>
                <Logo product={findPlan(products, id).product} />
                {planName(products, id)}, {cost(id)} a month
              </button>
            ))}
          </div>
        </div>
        <dl className="hero-notes two">{change}{research}</dl>
      </section>
    );
  }

  if (!decision.pick) {
    const { noBudget } = props;
    const words = explanationFor(report, decision);
    const usd = noBudget?.pick ? result(noBudget, noBudget.pick).bill.usd : null;
    return (
      <section className="card hero" aria-labelledby="answer">
        <div className="hero-body">
          <p className="row">
            {context}
          </p>
          <h2 id="answer" className="hero-title">No {ABOUT[category].noun} is proven to fit</h2>
          <p className="hero-why">{decision.summary}</p>
          <div className="tip">
            <Icon name="bulb" />
            <p>
              {noBudget && usd !== null ? (
                <>
                  <strong>Without your budget:</strong> {headline(noBudget, products)} a month fits every
                  other must-have.{" "}
                  <button type="button" className="link" onClick={() => props.onBudget(Math.ceil(usd * 100) / 100)}>
                    Raise the budget to {money(Math.ceil(usd * 100) / 100)}
                  </button>
                </>
              ) : (
                (words?.setup_tip ??
                "Try turning off a must-have you can live without, or change the project size.")
              )}{" "}
              <a href="#left-out" onClick={() => {
                const reasons = document.querySelector<HTMLDetailsElement>("#left-out");
                if (reasons) {
                  reasons.open = true;
                  reasons.querySelector("summary")?.focus();
                }
              }}>See what failed or is unknown</a>
            </p>
          </div>
        </div>
        <dl className="hero-notes two">{change}{research}</dl>
      </section>
    );
  }

  const { plan, product } = findPlan(products, decision.pick);
  const row = result(decision, decision.pick);
  const words = explanationFor(report, decision);
  const foreign = vendorCurrencies(plan).length > 0;
  const proofs = goodToKnow(plan);
  return (
    <section className="card hero" aria-labelledby="answer">
      <div className="hero-body">
        <p className="row">
          {context}
          <button type="button" className="link" onClick={(e) => props.onProof(plan.id, "cost", e.currentTarget)}>
            See the price quotes
          </button>
        </p>
        <div className="hero-pick">
          <h2 id="answer" className="hero-title">
            <Logo product={product} large />
            <span>
              {product.name} <span className="plan-label">{planLabel(product, plan)}</span>
            </span>
          </h2>
          <p className="hero-price">
            {cost(plan.id)}
            <small> a month</small>
          </p>
        </div>
        <p className="sub">
          {row.bill.lines.map((l) => `${l.label} ${l.usd < 0 ? "-" : ""}${money(Math.abs(l.usd))}`).join(" + ")}
          {row.bill.lines.length > 0 && ". "}
          {foreign &&
            plan.prices.map((p) => priceWords(p) && `${p.label}: ${priceWords(p)}. `)}
          {plan.prices_checked_at ? `Prices checked ${day(plan.prices_checked_at)}.` : "Prices were never checked."}{" "}
          <Out href={product.url}>Visit {product.name}</Out>
        </p>
        <p className="hero-why">{decision.summary}</p>
        {words?.why && (
          <details className="sub">
            <summary>How the AI explained this result</summary>
            <p>{words.why}</p>
          </details>
        )}
        {proofs.length > 0 && (
          <details className="sub">
            <summary>Supporting quotes ({proofs.length})</summary>
            {proofs.map(({ evidence }, index) => (
              <p key={index}>“{evidence.quote}” <Out href={evidence.url}>Source, {day(evidence.checked_at)}</Out></p>
            ))}
          </details>
        )}
        <p className="sub">
          {decision.decided_by === "person" ? "You chose this plan from a tie." : "Code picked the plan from saved facts."}
        </p>
        {decision.decided_by === "person" && (
          <button type="button" className="small" onClick={() => props.onPrefer(null)}>
            Choose again
          </button>
        )}
        {words?.setup_tip && (
          <div className="tip">
            <Icon name="bulb" />
            <p>
              <strong>Setup tip:</strong>{" "}
              {words.setup_tip_url ? (
                <Out href={words.setup_tip_url}>{words.setup_tip}</Out>
              ) : (
                words.setup_tip
              )}
            </p>
          </div>
        )}
      </div>
      <dl className="hero-notes">
        <div>
          <dt><Icon name="bars" />Runner-up</dt>
          <dd>
            {decision.runner_up ? (
              <span className="named">
                <Logo product={findPlan(products, decision.runner_up).product} />
                <span>
                  <strong>{planName(products, decision.runner_up)}</strong>, {cost(decision.runner_up)} a month
                </span>
              </span>
            ) : (
              "No plan from another tool fits."
            )}
          </dd>
        </div>
        {change}
        {research}
      </dl>
    </section>
  );
}
