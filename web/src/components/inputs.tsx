import type { DecisionInputs, Metric, Need, Size } from "@/api";
import { CATEGORIES, LEVELS, METRIC_NAMES, METRICS, number, SOURCES } from "@/facts";
import { NumberBox, Out } from "./ui";

export function Needs(props: {
  needs: Need[];
  original: Need[];
  category: DecisionInputs["category"];
  unknowns: string[];
  onChange: (need: Need) => void;
}) {
  const matters = props.needs.filter((n) => n.categories.includes(props.category));
  const others = props.needs.filter((n) => !n.categories.includes(props.category));
  const list = (needs: Need[]) => (
    <ul className="needs">
      {needs.map((need) => (
        <NeedRow
          key={need.id}
          need={need}
          original={props.original.find((n) => n.id === need.id)}
          onChange={props.onChange}
        />
      ))}
    </ul>
  );
  return (
    <section aria-labelledby="needs">
      <h3 id="needs">What your project needs</h3>
      <p className="muted">Only a must-have can rule a plan out. Change anything that looks wrong.</p>
      {list(matters)}
      {others.length > 0 && (
        <details>
          <summary>
            {others.length} more, not used to pick a {CATEGORIES[props.category]}
          </summary>
          {list(others)}
        </details>
      )}
      {props.unknowns.length > 0 && (
        <p className="muted small">We could not work out: {props.unknowns.join("; ")}.</p>
      )}
    </section>
  );
}

function NeedRow(props: { need: Need; original?: Need; onChange: (need: Need) => void }) {
  const { need, original } = props;
  const { test } = need;
  const budget = test.type === "budget" ? test.max_usd_per_month : null;
  // An answer from the person settles the question.
  const edit = (change: Partial<Need>) =>
    props.onChange({ ...need, ...change, source: "person", question: null });
  return (
    <li className={`need ${need.source}`}>
      <div>
        <p className="need-title">
          <strong id={`need-${need.id}`}>{need.label}</strong>
          <span className="source">
            <span aria-hidden="true">{{ code: "</>", site: "◉", guess: "~", person: "✎" }[need.source]}</span>{" "}
            {SOURCES[need.source]}
          </span>
        </p>
        <p className="small">{need.why}</p>
        {need.evidence.map((e) => (
          <p key={e.url} className="line-ref small">
            <Out href={e.url}>
              {e.path}:{e.line}
            </Out>
            <code>{e.snippet}</code>
          </p>
        ))}
        {need.question && <p className="question small">{need.question}</p>}
        {need.source === "person" && original && original.source !== "person" && (
          <button className="link" onClick={() => props.onChange(original)}>
            Undo your change<span className="sr"> to {need.label}</span>
          </button>
        )}
      </div>
      <div className="need-edit">
        <select
          aria-labelledby={`need-${need.id}`}
          value={need.level}
          onChange={(e) => edit({ level: e.target.value as Need["level"] })}
        >
          {Object.entries(LEVELS).map(([value, label]) => (
            // A budget needs an amount from the person before it can count.
            <option
              key={value}
              value={value}
              disabled={
                budget !== null && need.level === "unknown" && (value === "must" || value === "nice")
              }
            >
              {label}
            </option>
          ))}
        </select>
        {budget !== null && (
          <span className="with-unit">
            <label htmlFor={`budget-${need.id}`}>$</label>
            <NumberBox
              id={`budget-${need.id}`}
              value={need.level === "unknown" ? null : budget}
              placeholder="No limit"
              describedBy={`need-${need.id}`}
              onCommit={(value) =>
                edit({
                  test: { type: "budget", max_usd_per_month: value },
                  level: need.level === "unknown" ? "must" : need.level,
                  why: "You set this limit.",
                })
              }
            />
            <span>a month</span>
          </span>
        )}
      </div>
    </li>
  );
}

export function Amounts(props: {
  size: Size;
  original: Size;
  onChange: (metric: Metric, value: number) => void;
  onReset: () => void;
}) {
  const { usage, name, label } = props.size;
  const edited = JSON.stringify(props.size) !== JSON.stringify(props.original);
  return (
    <section aria-labelledby="amounts">
      <h3 id="amounts">How much it uses</h3>
      <p className="muted">
        We assume these for “{label}”. A number you change is treated as exact.
      </p>
      <ul className="amounts">
        {METRIC_NAMES.map((metric) => {
          const { value, low, high } = usage[metric];
          const id = `amount-${metric}`;
          return (
            <li key={metric}>
              <label htmlFor={id}>{METRICS[metric].name}</label>
              <span className="with-unit">
                <NumberBox
                  // A new size starts with a clean box.
                  key={name}
                  id={id}
                  value={value}
                  max={metric === "active_hours" ? 730 : undefined}
                  describedBy={`${id}-range`}
                  onCommit={(v) => props.onChange(metric, v)}
                />
                <span>{METRICS[metric].unit}</span>
              </span>
              <span id={`${id}-range`} className="muted small">
                {low === high ? "Exact" : `Likely ${number(low)} to ${number(high)}`}
              </span>
            </li>
          );
        })}
      </ul>
      {edited && (
        <button className="link" onClick={props.onReset}>
          Use the starting amounts again
        </button>
      )}
    </section>
  );
}
