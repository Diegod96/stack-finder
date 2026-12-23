import type { Decision, Report } from "@/api";
import {
  costCell,
  day,
  explanationFor,
  findPlan,
  oldPrice,
  planName,
  priceWords,
  result,
  RESULTS,
  vendorCurrencies,
} from "@/facts";
import { Out } from "./ui";

export function Answer(props: {
  report: Report;
  decision: Decision;
  onPrefer: (planId: string | null) => void;
}) {
  const { report, decision } = props;
  const { products } = report;
  const cost = (id: string) => costCell(result(decision, id), findPlan(products, id).plan).text;

  if (decision.outcome === "tie") {
    return (
      <section className="answer" aria-labelledby="answer">
        <h3 id="answer">It’s a tie. Which do you prefer?</h3>
        <p>{decision.summary}</p>
        <div className="tied">
          {decision.tied.map((id) => (
            <button key={id} onClick={() => props.onPrefer(id)}>
              <strong>{planName(products, id)}</strong>
              <span>{cost(id)} a month</span>
            </button>
          ))}
        </div>
      </section>
    );
  }

  if (!decision.pick) {
    return (
      <section className="answer" aria-labelledby="answer">
        <h3 id="answer">No verified fit</h3>
        <p>{decision.summary}</p>
        <ul className="reasons">
          {decision.results.map((row) => (
            <li key={row.plan_id}>
              <strong>{planName(products, row.plan_id)}</strong> <em>{RESULTS[row.status]}</em>
              <span>{row.reasons.join(" ")}</span>
            </li>
          ))}
        </ul>
      </section>
    );
  }

  const { plan, product } = findPlan(products, decision.pick);
  const row = result(decision, decision.pick);
  const words = explanationFor(report, decision);
  const old = oldPrice(row);
  return (
    <section className="answer" aria-labelledby="answer">
      <div className="pick">
        <p className="kicker">Use this</p>
        <h3 id="answer">{planName(products, decision.pick)}</h3>
        <p className="price">
          <strong>{cost(decision.pick)}</strong> a month
        </p>
        <p className="muted small">
          {vendorCurrencies(plan).length > 0 &&
            plan.prices.map(
              (p) => p.price.value && <span key={p.id}>{`${p.label}: ${priceWords(p)}. `}</span>,
            )}
          {plan.prices_checked_at
            ? `Prices checked ${day(plan.prices_checked_at)}.`
            : "Prices were never checked."}{" "}
          <Out href={product.url}>Visit {product.name}</Out>
        </p>
        {old && <p className="warning">⚠ {old}. Check them before you buy.</p>}
        <p>{decision.summary}</p>
        {words?.why && <p>{words.why}</p>}
        {decision.decided_by === "person" && (
          <button onClick={() => props.onPrefer(null)}>You settled a tie. Choose again</button>
        )}
      </div>
      <dl>
        <div>
          <dt>Setup tip</dt>
          <dd>
            {!words ? (
              "None written for this pick yet."
            ) : words.setup_tip_url ? (
              <Out href={words.setup_tip_url}>{words.setup_tip}</Out>
            ) : (
              words.setup_tip
            )}
          </dd>
        </div>
        <div>
          <dt>Runner-up</dt>
          <dd>
            {decision.runner_up
              ? `${planName(products, decision.runner_up)}, ${cost(decision.runner_up)} a month`
              : "No plan from another tool fits."}
          </dd>
        </div>
        <div>
          <dt>What would change the pick</dt>
          <dd>{decision.flip?.sentence ?? "No amount in its likely range changes it."}</dd>
        </div>
      </dl>
    </section>
  );
}
