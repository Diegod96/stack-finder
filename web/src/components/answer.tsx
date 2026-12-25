import { Fragment } from "react";
import type { Decision, Report } from "@/api";
import {
  costCell,
  day,
  explanationFor,
  findPlan,
  goodToKnow,
  headline,
  money,
  oldPrice,
  planLabel,
  planName,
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
  onProof: (planId: string, column: string) => void;
  onBudget: (usd: number) => void;
}) {
  const { report, decision } = props;
  const { products } = report;
  const { category, size } = decision.inputs;
  const cost = (id: string) => costCell(result(decision, id), findPlan(products, id).plan).text;
  const about = `${ABOUT[category].title}, ${size.label.toLowerCase()}`;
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
            <span className="sub">{about}</span>
          </p>
          <h2 id="answer" className="hero-title">It’s a tie. Which do you prefer?</h2>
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
            <span className="badge amber"><Icon name="split" />No verified fit</span>
            <span className="sub">{about}</span>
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
              <a href="#left-out">See what failed or is unknown</a>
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
  const old = oldPrice(row);
  const foreign = vendorCurrencies(plan).length > 0;
  const proofs = goodToKnow(plan);
  return (
    <section className="card hero" aria-labelledby="answer">
      <div className="hero-body with-art">
        <Art />
        <p className="row">
          <span className="badge green"><Icon name="check" />Use this</span>
          <span className="sub">{about}</span>
          <button type="button" className="link" onClick={() => props.onProof(plan.id, "cost")}>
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
        {old && (
          <p className="aged"><Icon name="clock" />{old}. Check them before you buy.</p>
        )}
        <p className="hero-why">
          {decision.summary} {words?.why}
        </p>
        {proofs.length > 0 && (
          <p className="sub">
            Proof:{" "}
            {proofs.map(({ evidence: { quote, url } }) => (
              // A row of a table or of the vendor's data means little on its own, so only its link.
              <Fragment key={quote}>
                {/^[A-Z]/.test(quote) && `“${quote}” `}
                <Out href={url}>{url.replace(/^https?:\/\//, "")}</Out>{" "}
              </Fragment>
            ))}
          </p>
        )}
        <p className="sub">
          Code picked the plan from saved facts.{words?.why && " AI wrote the explanation afterwards."}
        </p>
        {decision.decided_by === "person" && (
          <button type="button" className="small" onClick={() => props.onPrefer(null)}>
            You settled a tie. Choose again
          </button>
        )}
        <div className="tip">
          <Icon name="bulb" />
          <p>
            <strong>Setup tip:</strong>{" "}
            {!words ? (
              "none written for this pick yet."
            ) : words.setup_tip_url ? (
              <Out href={words.setup_tip_url}>{words.setup_tip}</Out>
            ) : (
              words.setup_tip
            )}
          </p>
        </div>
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

/** Three stacked layers. Decoration only. */
function Art() {
  return (
    <svg className="art" viewBox="0 0 320 220" aria-hidden="true">
      {[132, 98, 64].map((y) => (
        <g key={y} transform={`translate(170 ${y})`}>
          <path className="side" d="M-92 0v14L0 60l92-46V0L0 46Z" />
          <path className="top" d="M0-46 92 0 0 46-92 0Z" />
        </g>
      ))}
      <path className="edge" d="m140 64 22 11 40-24" />
    </svg>
  );
}
