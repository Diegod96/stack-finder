"use client";

import { useEffect, useRef, useState } from "react";
import { decide, type DecisionInputs, type Need, type Report, type Size } from "@/api";
import { amount, CATEGORIES, day, headline, LEVELS, METRICS, money, planName } from "@/facts";
import { decisionMarkdown } from "@/markdown";
import { askWhatIf, type WhatIf } from "@/what-if";
import { Answer } from "./answer";
import { Chart } from "./chart";
import { Growth } from "./growth";
import { Amounts, Needs } from "./inputs";
import { PlanTable, type OpenCell } from "./plan-table";
import { SavePanel } from "./save";
import { Stories } from "./stories";
import { Icon, Out } from "./ui";

type Choices = { inputs: DecisionInputs; sizes: Size[] };

export function ReportView(props: {
  report: Report;
  /** Every size with the edits made before the run. Missing after a reload. */
  sizes?: Size[];
  onBack?: (edits: { needs: Need[]; sizes: Size[]; size: Size["name"] }) => void;
}) {
  const { report, onBack } = props;
  const { products, project } = report;
  const [decision, setDecision] = useState(report.decision);
  // Each size keeps its own edits while the person switches between them.
  const [first] = useState<Choices>(() => {
    const { inputs } = report.decision;
    return { inputs, sizes: (props.sizes ?? report.sizes).map((s) => (s.name === inputs.size.name ? inputs.size : s)) };
  });
  const [choices, setChoices] = useState(first);
  const [past, setPast] = useState<Choices[]>([]);
  const [change, setChange] = useState<{ label: string; before: string }>();
  const [state, setState] = useState<"ready" | "working" | "failed">("ready");
  const [asked, setAsked] = useState<{ decision: typeof decision; found: WhatIf }>();
  const [open, setOpen] = useState<OpenCell>();
  const [saving, setSaving] = useState(false);
  const jumps = useRef(0);
  const latest = useRef<AbortController>(undefined);
  // One drag of a slider: shown at once, sent when the hand rests, undone in one go.
  const drag = useRef<{ key: string; timer: ReturnType<typeof setTimeout> }>(undefined);
  const heading = useRef<HTMLHeadingElement>(null);
  const { inputs, sizes } = choices;

  useEffect(() => {
    heading.current?.focus({ preventScroll: true });
    window.scrollTo(0, 0);
    return () => {
      clearTimeout(drag.current?.timer);
      latest.current?.abort();
    };
  }, []);

  // The extra answers behind the sliders and questions. The page works without them.
  useEffect(() => {
    if (state !== "ready") return;
    const stop = new AbortController();
    const timer = setTimeout(async () => {
      try {
        const found = await askWhatIf(decision, report.sizes, sizes, (i) => decide(report.id, i, stop.signal));
        if (!stop.signal.aborted) setAsked({ decision, found });
      } catch {
        // Only the hints are missing. The answer itself is not affected.
      }
    }, 150);
    return () => {
      clearTimeout(timer);
      stop.abort();
    };
  }, [decision, report, sizes, state]);
  // Hints for an earlier answer are never shown beside a new one.
  const whatIf = state === "ready" && asked?.decision === decision ? asked.found : undefined;

  async function send(next: Choices) {
    clearTimeout(drag.current?.timer);
    drag.current = undefined;
    latest.current?.abort();
    const stop = (latest.current = new AbortController());
    setChoices(next);
    setState("working");
    try {
      const answer = await decide(report.id, next.inputs, stop.signal);
      if (stop.signal.aborted) return;
      setDecision(answer);
      setState("ready");
    } catch {
      if (!stop.signal.aborted) setState("failed");
    }
  }

  function commit(label: string, change: Partial<Choices>, dragKey?: string) {
    const next = { ...choices, ...change };
    if (!dragKey || drag.current?.key !== dragKey) setPast([...past, choices]);
    setChange({ label, before: headline(decision, products) });
    if (!dragKey) return void send(next);
    clearTimeout(drag.current?.timer);
    latest.current?.abort();
    setChoices(next);
    setState("working");
    drag.current = { key: dragKey, timer: setTimeout(() => send(next), 250) };
  }

  function setSize(label: string, size: Size, dragKey?: string) {
    const edits = {
      inputs: { ...inputs, size },
      sizes: sizes.map((s) => (s.name === size.name ? size : s)),
    };
    commit(label, edits, dragKey);
  }

  function switchSize(name: Size["name"]) {
    const size = sizes.find((s) => s.name === name)!;
    setSize(`Size set to ${size.label.toLowerCase()}`, size);
  }

  function setNeed(need: Need) {
    const label =
      need.test.type === "budget" && need.source === "person"
        ? `Budget set to ${money(need.test.max_usd_per_month)} a month, ${LEVELS[need.level].toLowerCase()}`
        : `${need.label} set to “${LEVELS[need.level].toLowerCase()}”`;
    commit(label, {
      inputs: { ...inputs, needs: inputs.needs.map((n) => (n.id === need.id ? need : n)) },
    });
  }

  function setBudget(usd: number) {
    commit(`Budget set to ${money(usd)} a month`, {
      inputs: {
        ...inputs,
        needs: inputs.needs.map((n) =>
          n.test.type === "budget" && n.level === "must"
            ? { ...n, source: "person", question: null, test: { type: "budget", max_usd_per_month: usd } }
            : n,
        ),
      },
    });
  }

  function undo() {
    setPast(past.slice(0, -1));
    setChange(undefined);
    send(past[past.length - 1]);
  }

  function startOver() {
    setPast([]);
    setChange(undefined);
    send(first);
  }

  function showProof(planId: string, column: string) {
    setOpen({ planId, column, jump: ++jumps.current });
  }

  const now = headline(decision, products);
  const start = report.sizes.find((s) => s.name === inputs.size.name) ?? first.inputs.size;
  const known = { decision, products, whatIf, current: state === "ready" };
  const file = `${project.name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "project"}-${inputs.category.replace("_", "-")}-decision.md`;
  const stale = state === "ready" ? "stack" : "stack stale";

  return (
    <article className="stack">
      <header className="spread intro">
        <div>
          <div className="row">
            <h1 ref={heading} tabIndex={-1}>
              Which {CATEGORIES[inputs.category]} for {project.name}?
            </h1>
            {report.id === "sample" ? (
              <span className="badge amber">Made-up sample. Vendors, prices and quotes are invented</span>
            ) : (
              report.recorded && <span className="badge">Recorded run from {day(report.created_at)}</span>
            )}
          </div>
          <p className="sub">
            {project.summary} Read {day(project.read_at)}
            {project.commit && ` at commit ${project.commit.slice(0, 7)}`}.
            {project.source.kind !== "description" && (
              <>
                {" "}
                <Out href={project.source.text}>Open the project</Out>
              </>
            )}
          </p>
        </div>
        <div className="row">
          {onBack && (
            <button type="button" onClick={() => onBack({ needs: inputs.needs, sizes, size: inputs.size.name })}>
              Change tools
            </button>
          )}
          <button
            type="button"
            className="primary"
            aria-expanded={saving}
            aria-controls="save"
            disabled={state !== "ready"}
            onClick={() => setSaving(!saving)}
          >
            <Icon name={saving ? "close" : "save"} />
            {saving ? "Close the file" : "Save decision"}
          </button>
        </div>
      </header>

      {saving && state === "ready" && <SavePanel key={now} name={file} text={decisionMarkdown(report, decision)} />}

      <div className={stale} aria-busy={state === "working"}>
        <Answer
          report={report}
          decision={decision}
          noBudget={whatIf?.noBudget ?? null}
          onPrefer={(id) =>
            commit(id ? `You chose ${planName(products, id)}` : "Your choice was cleared", {
              inputs: { ...inputs, preferred_plan_id: id },
            })
          }
          onProof={showProof}
          onBudget={setBudget}
        />
      </div>

      <div role="status" className={change && state !== "failed" ? "change" : "sr"}>
        {change && state !== "failed" && (
          <>
            <p>
              <strong>{change.label}.</strong>{" "}
              {state === "working"
                ? "Working it out."
                : now === change.before
                  ? "Same answer, same bill."
                  : `Was ${change.before}. Now ${now}.`}
            </p>
            <span className="row">
              <button type="button" className="link" onClick={undo}>Undo</button>
              <button type="button" className="link" onClick={startOver}>Start over</button>
            </span>
          </>
        )}
      </div>
      {state === "failed" && (
        <div role="alert" className="change bad">
          <p>
            <strong>Your last change did not go through.</strong> The answer here is for your earlier choices.
          </p>
          <button type="button" onClick={() => send(choices)}>Try again</button>
        </div>
      )}

      <div className="columns">
        <Amounts
          sizes={sizes}
          size={inputs.size}
          start={start}
          known={known}
          onSize={switchSize}
          onChange={(metric, value, dragging) =>
            setSize(
              `${METRICS[metric].name} set to ${amount(metric, value)}`,
              { ...inputs.size, usage: { ...inputs.size.usage, [metric]: { value, low: value, high: value } } },
              dragging ? metric : undefined,
            )
          }
          onReset={() => setSize("Amounts reset", start)}
        />
        <Needs
          needs={inputs.needs}
          original={project.needs}
          category={inputs.category}
          unknowns={project.unknowns ?? []}
          known={known}
          onChange={setNeed}
        />
      </div>

      <div className={stale} aria-busy={state === "working"}>
        <Chart products={products} decision={decision} onProof={showProof} />
        <Growth report={report} decision={decision} sizes={sizes} whatIf={whatIf} onSize={switchSize} />
        <PlanTable report={report} decision={decision} open={open} onOpen={setOpen} />
      </div>
      <Stories report={report} />

      <footer className="sub">
        Facts from {day(report.created_at)}. Code picks the winner. Changing a need or a size uses no AI and
        costs nothing.
      </footer>
    </article>
  );
}
