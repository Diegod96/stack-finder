import type { Decision, GrowthStep, Product } from "@/api";
import { amount, findPlan, METRICS, money, planName, result } from "@/facts";

const SIZES = { demo: "Demo", side_project: "Side project", launch: "Launch" };
const NEXT = {
  cutoff: "It stops there.",
  pause: "It pauses there.",
  pay_as_you_go: "You pay for the extra.",
  unknown: "What happens then is not stated.",
};

function breaks({ breaks_first: b }: GrowthStep): string {
  if (!b) return "No known limit is passed.";
  const name = METRICS[b.metric].name;
  const sizes = `${name}: needs ${amount(b.metric, b.usage)}, the plan has ${amount(b.metric, b.limit)}.`;
  return b.metric === "memory_gb" || b.metric === "vcpu" ? sizes : `${sizes} ${NEXT[b.past_limit]}`;
}

export function Growth({ products, decision }: { products: Product[]; decision: Decision }) {
  const plans = decision.pick ? [decision.pick] : decision.tied;
  if (!plans.length) return null;
  return (
    <section aria-labelledby="growth">
      <h3 id="growth">If the project grows</h3>
      <p className="muted">What breaks first at each size, and the new bill.</p>
      {plans.map((id) => {
        const { product } = findPlan(products, id);
        return (
          <div key={id}>
            {plans.length > 1 && <h4>{planName(products, id)}</h4>}
            <ol className="growth">
              {result(decision, id).growth.map((step) => (
                <li key={step.size} aria-current={step.size === decision.inputs.size.name || undefined}>
                  <p className="kicker">
                    {SIZES[step.size]}
                    {step.size === decision.inputs.size.name && ", your size now"}
                  </p>
                  <p className="price">
                    {step.bill?.usd != null ? (
                      <>
                        <strong>{money(step.bill.usd)}</strong> a month
                      </>
                    ) : (
                      <strong>Unknown bill</strong>
                    )}
                  </p>
                  <p>{breaks(step)}</p>
                  {step.moves_to && <p>Move to {planName(products, step.moves_to)}.</p>}
                  {!step.bill && <p>No {product.name} plan is proven to fit this size.</p>}
                  {step.bill?.usd === null && <p>{step.bill.missing.join(". ")}.</p>}
                </li>
              ))}
            </ol>
          </div>
        );
      })}
    </section>
  );
}
