import { useRef, useState, type ReactNode } from "react";
import type { Category, Decision, Flip, Metric, Need, Product, Project, Size } from "@/api";
import {
  amount,
  COUNTED,
  headline,
  METRICS,
  neverSleeps,
  noTeams,
  number,
  planName,
  SOURCES,
} from "@/facts";
import { ABOUT } from "@/categories";
import { holds, rangeOf, sameAmounts, type WhatIf, type Zone } from "@/what-if";
import { Choice, Icon, NumberBox, Out, type IconName } from "./ui";

const SOURCE_ICONS: Record<Need["source"], IconName> = {
  code: "code",
  site: "site",
  guess: "guess",
  person: "pen",
};
const LEVEL_OPTIONS = [
  { value: "must", label: "Must" },
  { value: "nice", label: "Nice" },
  { value: "not_needed", label: "Off" },
] as const;

/** The answer so far. Left out before the first run, when nothing has been compared yet. */
type Known = {
  decision: Decision;
  products: Product[];
  whatIf?: WhatIf;
  /** False while the answer is for earlier choices. */
  current: boolean;
};

export function Needs(props: {
  needs: Need[];
  original: Need[];
  category: Category;
  unknowns: string[];
  known?: Known;
  onChange: (need: Need) => void;
}) {
  const matters = props.needs.filter((n) => n.categories.includes(props.category));
  const others = props.needs.filter(
    (n) => !n.categories.includes(props.category) && n.categories.some((c) => ABOUT[c].shared),
  );
  const list = (needs: Need[], known?: Known) => (
    <ul className="needs">
      {needs.map((need) => (
        <NeedRow
          key={need.id}
          need={need}
          original={props.original.find((n) => n.id === need.id)}
          known={known}
          onChange={props.onChange}
        />
      ))}
    </ul>
  );
  return (
    <section className="card pad" aria-labelledby="needs">
      <h2 id="needs">Project needs</h2>
      <p className="sub">Only a must-have rules a plan out. Change anything that looks wrong.</p>
      {matters.length > 0 ? (
        list(matters, props.known)
      ) : (
        <p className="empty">Nothing found for this kind of tool.</p>
      )}
      {others.length > 0 && (
        <details>
          <summary>
            {others.length} more, not used to pick {ABOUT[props.category].article}{" "}
            {ABOUT[props.category].noun}
          </summary>
          {list(others)}
        </details>
      )}
      {props.unknowns.length > 0 && (
        <div className="foot-note">
          <p>We could not work out:</p>
          <ul className="bullets">
            {props.unknowns.map((u) => (
              <li key={u}>{u}</li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

const plans = (n: number) => `${n} ${n === 1 ? "plan" : "plans"}`;

/** What this need does to the plans, counted from the API's own checks. */
function effect(need: Need, decision: Decision): string {
  if (need.level === "nice") return "Counts toward needs met.";
  if (need.level === "not_needed") return "Not used in the pick.";
  if (need.level === "unknown") return "Not set.";
  const checks = decision.results.flatMap((r) => r.checks.filter((c) => c.need_id === need.id));
  const fail = checks.filter((c) => c.status === "fail").length;
  const unknown = checks.filter((c) => c.status === "unknown").length;
  const parts = [fail && `Rules out ${plans(fail)}`, unknown && `no proof for ${plans(unknown)}`];
  const text = parts.filter(Boolean).join(", ");
  return text ? `${text[0].toUpperCase()}${text.slice(1)}.` : "Every plan here has it.";
}

function NeedRow(props: {
  need: Need;
  original?: Need;
  known?: Known;
  onChange: (need: Need) => void;
}) {
  const { need, original, known } = props;
  const { test } = need;
  const budget = test.type === "budget" ? test.max_usd_per_month : null;
  const unset = budget !== null && need.level === "unknown";
  const id = `need-${need.id}`;
  // An answer from the person settles the question.
  const edit = (change: Partial<Need>) =>
    props.onChange({ ...need, ...change, source: "person", question: null });
  const title = useRef<HTMLHeadingElement>(null);
  /** An open yes-or-no question takes the place of the switch. */
  const asked = !!need.question && budget === null;
  function answer(level: "must" | "nice" | "not_needed") {
    edit({ level });
    title.current?.focus();
  }
  const answers = known?.whatIf?.questions[need.id];
  return (
    <li className={`need ${need.source}`}>
      <div className="spread">
        <h3 id={id} ref={title} tabIndex={-1}>{need.label}</h3>
        <span className="source">
          <Icon name={SOURCE_ICONS[need.source]} />
          {SOURCES[need.source]}
        </span>
      </div>
      <p className="why">{need.why}</p>
      {need.evidence.map((e) => (
        <p key={e.url} className="ref">
          <Out href={e.url} className="file">
            {e.path}:{e.line}
          </Out>
          <code>{e.snippet}</code>
        </p>
      ))}
      {!asked && <div className="need-edit">
        {!unset && (
          <Choice
            small
            legend={`How much ${need.label} matters`}
            name={`level-${need.id}`}
            value={need.level === "unknown" ? null : need.level}
            options={[...LEVEL_OPTIONS]}
            onChange={(level) => edit({ level })}
          />
        )}
        {budget !== null && (
          <NumberBox
            id={`budget-${need.id}`}
            label="Monthly budget in dollars"
            before="$"
            after="a month"
            value={unset ? null : budget}
            placeholder="No limit"
            onCommit={(value) =>
              edit({
                test: { type: "budget", max_usd_per_month: value },
                level: need.level === "nice" ? "nice" : "must",
                why: "You set this budget.",
              })
            }
          />
        )}
        <span className="effect" style={{ visibility: known?.current === false ? "hidden" : undefined }}>
          {known ? effect(need, known.decision) : need.level === "unknown" && "Not set"}
        </span>
        {need.source === "person" && original && original.source !== "person" && (
          <button type="button" className="link" onClick={() => props.onChange(original)}>
            Undo<span className="sr"> your change to {need.label}</span>
          </button>
        )}
      </div>}
      {need.question && (
        <div className="question">
          <p>
            <Icon name="help" />
            {need.question}
          </p>
          {budget === null && (
            <div className="row">
              <button type="button" className="small" onClick={() => answer("must")}>
                Yes, must have
              </button>
              <button type="button" className="small" onClick={() => answer("nice")}>
                Nice to have
              </button>
              <button type="button" className="small" onClick={() => answer("not_needed")}>
                No
              </button>
            </div>
          )}
          {known && answers && <p className="sub">{afterAnswers(answers, known)}</p>}
        </div>
      )}
    </li>
  );
}

function afterAnswers(answers: { yes: Decision; no: Decision }, { decision, products }: Known): string {
  const now = decision.pick;
  const moved = (["yes", "no"] as const).filter(
    (a) =>
      answers[a].pick !== now ||
      answers[a].outcome !== decision.outcome ||
      answers[a].tied?.join() !== decision.tied?.join(),
  );
  if (!moved.length) return "Either answer keeps the same result at this size.";
  return moved
    .map((a) => `${a === "yes" ? "Yes" : "No"} changes it to ${headline(answers[a], products)}.`)
    .join(" ");
}

/** How several processes count, where the app's own memory matters. */
const MANY_ASK: Partial<Record<Category, string>> = {
  server: ", added up as its processes share one server",
  app_hosting: ". The largest counts, as each process gets its own machine",
};

export function Amounts(props: {
  sizes: Size[];
  /** The size in use, with the person's edits. */
  size: Size;
  start: Size;
  /** What the project's own files ask for. The starting memory already counts it. */
  memory: Project["memory"];
  category: Category;
  known?: Known;
  onSize: (name: Size["name"]) => void;
  /** `dragging` while the hand may still be moving the handle. */
  onChange: (metric: Metric, value: number, dragging?: boolean) => void;
  onReset: () => void;
}) {
  const { size, start, known } = props;
  const { amounts, sliders, more } = ABOUT[props.category];
  const edited = !sameAmounts(size, start);
  const memory = MANY_ASK[props.category] ? (props.memory ?? []) : [];
  return (
    <section className="card pad" aria-labelledby="amounts">
      <div className="size-head">
        <div>
          <div className="row">
            <h2 id="amounts">Project size</h2>
            {edited && (
              <button type="button" className="link" onClick={props.onReset}>
                Reset amounts
              </button>
            )}
          </div>
          <p className="sub">
            These amounts are guesses{memory.length > 0 && ", except memory the project asks for"}. The numbers at
            a slider’s ends are its likely range. Drag or type to change one, and it counts as exact.
            {sliders.some((metric) => known?.whatIf?.zones[metric]) &&
              (known!.decision.outcome === "no_verified_fit"
                ? " Nothing fits at any amount in the brown stretch."
                : " The blue stretch is where today’s answer holds.")}
          </p>
        </div>
        <Choice
          legend="Project size"
          name="size"
          value={size.name}
          options={props.sizes.map((s) => ({ value: s.name, label: s.label }))}
          onChange={props.onSize}
        />
      </div>
      <ul className="amounts">
        {sliders.map((metric) => (
          <Slider
            // A new size starts with a clean box and handle.
            key={`${size.name}-${metric}`}
            metric={metric}
            size={size}
            start={start}
            known={known}
            onChange={(v, dragging) => props.onChange(metric, v, dragging)}
          >
            {metric === "memory_gb" && memory.length > 0 && (
              <>
                <p className="why">
                  We start with at least what the project’s own files ask for
                  {memory.length > 1 && MANY_ASK[props.category]}.
                </p>
                {memory.map(({ evidence: e }) => (
                  <p key={e.url} className="ref">
                    <Out href={e.url} className="file">
                      {e.path}:{e.line}
                    </Out>
                    <code>{e.snippet}</code>
                  </p>
                ))}
              </>
            )}
          </Slider>
        ))}
      </ul>
      {more && (
        <details>
          <summary>{more}</summary>
          <ul className="amounts">
            {amounts.filter((m) => !sliders.includes(m)).map((metric) => (
              <Typed
                key={`${size.name}-${metric}`}
                metric={metric}
                size={size}
                known={known}
                onChange={(v) => props.onChange(metric, v)}
              />
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}

/** An amount without a slider. */
function Typed({ metric, size, known, onChange }: { metric: Metric; size: Size; known?: Known; onChange: (value: number) => void }) {
  const [problem, setProblem] = useState("");
  return (
    <li>
      <div className="spread">
        <label htmlFor={`amount-${metric}`}>{METRICS[metric].name}</label>
        <AmountBox metric={metric} size={size} onChange={onChange} onProblem={setProblem} />
      </div>
      <p id={`${metric}-range`} className="sub">
        {problem ? (
          <span role="alert" className="error">{problem}</span>
        ) : metric === "active_hours" && known && neverSleeps(known.decision.inputs) ? (
          "Not used now. The project must never sleep, so all 730 hours count."
        ) : (
          likely(metric, size)
        )}
      </p>
    </li>
  );
}

function AmountBox({ metric, size, onChange, onProblem }: {
  metric: Metric;
  size: Size;
  onChange: (value: number) => void;
  /** A refused number is said on the line below the amount, which is always there. */
  onProblem: (text: string) => void;
}) {
  return (
    <NumberBox
      onProblem={onProblem}
      id={`amount-${metric}`}
      value={size.usage[metric].value}
      before={metric === "payment_usd" ? "$" : undefined}
      after={METRICS[metric].box || undefined}
      max={metric === "active_hours" ? 730 : undefined}
      describedBy={`${metric}-range`}
      onCommit={(v) => onChange(COUNTED.includes(metric) ? Math.round(v) : v)}
    />
  );
}

function likely(metric: Metric, size: Size): string {
  const { low, high } = size.usage[metric];
  return low === high ? "Set exactly." : `Likely ${metric === "payment_usd" ? amount(metric, low) : number(low)} to ${amount(metric, high)}.`;
}

function Slider(props: {
  metric: Metric;
  size: Size;
  start: Size;
  known?: Known;
  onChange: (value: number, dragging?: boolean) => void;
  children?: ReactNode;
}) {
  const { metric, size, start, known, onChange } = props;
  const { value } = size.usage[metric];
  // The ends stay put while the handle is in use, so a drag can always go back.
  const [held, setHeld] = useState<{ low: number; high: number }>();
  const now = rangeOf(metric, size, start);
  const low = Math.min(now.low, held?.low ?? now.low);
  const high = Math.max(now.high, held?.high ?? now.high);
  const zone = known?.whatIf?.zones[metric];
  const [problem, setProblem] = useState("");
  const unused = metric === "teams" && known && noTeams(known.decision.inputs);
  const exact = size.usage[metric].low === size.usage[metric].high;

  function drag(to: number) {
    setHeld({ low, high });
    const span = high - low;
    const round = span > 100 || COUNTED.includes(metric) ? 1 : span > 5 ? 10 : 100;
    onChange(Math.min(high, Math.max(low, Math.round(to * round) / round)), true);
  }

  return (
    <li>
      <div className="spread">
        <label htmlFor={`amount-${metric}`}>{METRICS[metric].name}</label>
        <AmountBox metric={metric} size={size} onChange={onChange} onProblem={setProblem} />
      </div>
      <div className="slider">
        <span className="track">
          {zone && <Holds zone={zone} ends={{ low, high }} none={known.decision.outcome === "no_verified_fit"} />}
        </span>
        <input
          type="range"
          min={low}
          max={high}
          step="any"
          value={value}
          aria-label={`${METRICS[metric].name} slider`}
          aria-valuetext={amount(metric, value)}
          aria-describedby={`${metric}-range`}
          onChange={(e) => drag(Number(e.target.value))}
          onBlur={() => setHeld(undefined)}
        />
      </div>
      <div className="ends" aria-hidden="true">
        <span>{amount(metric, low)}</span>
        <span>{amount(metric, high)}</span>
      </div>
      <p id={`${metric}-range`} className="sub">
        {problem ? (
          <span role="alert" className="error">{problem}</span>
        ) : unused ? (
          "Not used now. Teams count only when they are a must-have."
        ) : (
          <>
            {/* The ends already show the range. */}
            <span className={exact ? undefined : "sr"}>{likely(metric, size)}</span>{" "}
            {zone && known && changes(zone, known.products)}
          </>
        )}
      </p>
      {props.children}
    </li>
  );
}

function Holds({ zone, ends, none }: { zone: Zone; ends: { low: number; high: number }; none: boolean }) {
  const { left, width } = holds(zone, ends);
  return <i className={none ? "none" : undefined} style={{ left: `${left}%`, width: `${width}%` }} />;
}

function changes(zone: Zone, products: Product[]): string {
  const say = (flip: Flip) =>
    `At ${amount(flip.metric, flip.to_value)}: ${
      flip.new_pick ? planName(products, flip.new_pick) : flip.tied?.length ? "a tie" : "nothing fits"
    }.`;
  const found = [zone.below, zone.above].filter((f) => f !== null);
  return found.length ? found.map(say).join(" ") : "Same answer across the range.";
}
