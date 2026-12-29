"use client";

import { useEffect, useLayoutEffect, useRef, useState, type SyntheticEvent } from "react";
import { decide, getHints, type Decision, type DecisionInputs, type Need, type Report, type Size } from "@/api";
import { amount, changeFeedback, day, headline, LEVELS, METRICS, money, planName } from "@/facts";
import { ABOUT } from "@/categories";
import { decisionMarkdown } from "@/markdown";
import { askWhatIf, type WhatIf } from "@/what-if";
import { Answer } from "./answer";
import { Chart } from "./chart";
import { Growth } from "./growth";
import { Amounts, Needs } from "./inputs";
import { PlanTable, type OpenCell } from "./plan-table";
import { SavePanel } from "./save";
import { Stories } from "./stories";
import { Icon, ProjectLine, useHeading } from "./ui";

type Choices = { inputs: DecisionInputs; sizes: Size[] };
type Change = { label: string; before: Decision };
type Edits = {
  first: Choices;
  choices: Choices;
  confirmed: { choices: Choices; past: Choices[] };
  past: Choices[];
  decision: Decision;
  change?: Change;
};
/** What the person did with each report, for when it is shown again after a pause. It goes when the
 *  report does. */
const EDITS = new WeakMap<Report, Edits>();

export function ReportView(props: {
  report: Report;
  /** Every size with the edits made before the run. Missing after a reload. */
  sizes?: Size[];
  onBack?: (edits: { needs: Need[]; sizes: Size[]; size: Size["name"] }) => void;
  /** Which sign-in this tab's storage is for. */
  owner: string;
}) {
  const { report, onBack } = props;
  const { products, project } = report;
  const [before] = useState(() => EDITS.get(report));
  const [decision, setDecision] = useState(before?.decision ?? report.decision);
  // Each size keeps its own edits while the person switches between them.
  const [first] = useState<Choices>(() => {
    if (before) return before.first;
    const { inputs } = report.decision;
    return { inputs, sizes: (props.sizes ?? report.sizes).map((s) => (s.name === inputs.size.name ? inputs.size : s)) };
  });
  const [choices, setChoices] = useState(before?.choices ?? first);
  const [confirmed, setConfirmed] = useState(before?.confirmed ?? { choices: first, past: [] });
  const storageKey = `scenario:${props.owner}:${report.id}:${report.created_at}`;
  const [saved, setSaved] = useState<Choices | null>(() => {
    try {
      const stored = sessionStorage.getItem(storageKey);
      if (!stored) return null;
      const copy: Choices = JSON.parse(stored);
      if (copy.inputs.category !== first.inputs.category || !Array.isArray(copy.inputs.needs)) return null;
      if (!first.sizes.every((size) => copy.sizes.some((s) => s.name === size.name && s.usage))) return null;
      return copy;
    } catch {
      return null;
    }
  });
  const [storageError, setStorageError] = useState(false);
  function remember(value: Choices | null) {
    try {
      if (value) sessionStorage.setItem(storageKey, JSON.stringify(value));
      else sessionStorage.removeItem(storageKey);
      setSaved(value);
      setStorageError(false);
    } catch {
      setStorageError(true);
    }
  }
  const [past, setPast] = useState(before?.past ?? []);
  const [change, setChange] = useState(before?.change);
  // An edit that a pause cut off is not sent again by itself.
  const [state, setState] = useState<"ready" | "working" | "failed">(
    choices === confirmed.choices ? "ready" : "failed",
  );
  const [asked, setAsked] = useState<{ decision: typeof decision; found: WhatIf }>();
  const [open, setOpen] = useState<OpenCell>();
  const [saving, setSaving] = useState(false);
  const jumps = useRef(0);
  const latest = useRef<AbortController>(undefined);
  // One drag of a slider: shown at once, sent when the hand rests, undone in one go.
  const drag = useRef<{ key: string; timer: ReturnType<typeof setTimeout> }>(undefined);
  const heading = useHeading();
  const { inputs, sizes } = choices;

  // The control last used stays where it is on the screen while the answer above it changes height.
  const used = useRef<Element>(null);
  const held = useRef<{ at: Element; top: number }[]>([]);
  const use = (event: SyntheticEvent) => void (used.current = event.target as Element);
  function hold() {
    // A button can be gone after the change. Then the card that it was in stays where it was.
    held.current = [used.current, used.current?.closest(".need, .steps > li")].flatMap((at) =>
      at ? [{ at, top: at.getBoundingClientRect().top }] : [],
    );
  }
  useLayoutEffect(() => {
    const found = held.current.find(({ at }) => at.isConnected && at.getClientRects().length);
    if (found) window.scrollBy(0, found.at.getBoundingClientRect().top - found.top);
  });
  // Once the person moves on, nothing pulls the page back.
  useEffect(() => {
    const drop = () => void (held.current = []);
    const moves = ["wheel", "touchstart", "pointerdown", "keydown"];
    moves.forEach((name) => window.addEventListener(name, drop, { capture: true, passive: true }));
    return () => moves.forEach((name) => window.removeEventListener(name, drop, { capture: true }));
  }, []);

  useEffect(
    () => () => {
      clearTimeout(drag.current?.timer);
      latest.current?.abort();
    },
    [],
  );

  useEffect(() => {
    EDITS.set(report, { first, choices, confirmed, past, decision, change });
  }, [report, first, choices, confirmed, past, decision, change]);

  // The extra answers behind the sliders and questions. The page works without them.
  useEffect(() => {
    if (state !== "ready") return;
    const stop = new AbortController();
    const timer = setTimeout(async () => {
      try {
        const found = await askWhatIf(decision, report.sizes, (page) =>
          getHints(report.id, decision.inputs, sizes, page, stop.signal),
        );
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

  async function send(next: Choices, history = past) {
    setOpen(undefined);
    clearTimeout(drag.current?.timer);
    drag.current = undefined;
    latest.current?.abort();
    const stop = (latest.current = new AbortController());
    setChoices(next);
    setPast(history);
    setState("working");
    try {
      const answer = await decide(report.id, next.inputs, stop.signal);
      if (stop.signal.aborted) return;
      setDecision(answer);
      setConfirmed({ choices: next, past: history });
      setState("ready");
    } catch {
      if (!stop.signal.aborted) setState("failed");
    }
  }

  function commit(label: string, change: Partial<Choices>, dragKey?: string) {
    hold();
    const next = { ...choices, ...change };
    const history = dragKey && drag.current?.key === dragKey ? past : [...past, choices];
    setChange({ label, before: decision });
    if (!dragKey) return void send(next, history);
    setOpen(undefined);
    setPast(history);
    clearTimeout(drag.current?.timer);
    latest.current?.abort();
    setChoices(next);
    setState("working");
    drag.current = { key: dragKey, timer: setTimeout(() => send(next, history), 250) };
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
    hold();
    setChange(undefined);
    send(past[past.length - 1], past.slice(0, -1));
  }

  function startOver() {
    hold();
    setChange(undefined);
    send(first, []);
  }

  function showProof(planId: string, column: string, origin: HTMLButtonElement) {
    setOpen({ planId, column, jump: ++jumps.current, origin });
  }

  const now = headline(decision, products);
  const start = report.sizes.find((s) => s.name === inputs.size.name) ?? first.inputs.size;
  const known = { decision, products, whatIf, current: state === "ready" };
  const file = `${project.name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "project"}-${inputs.category.replace("_", "-")}-decision.md`;
  const pending = state !== "ready";
  const previous = pending && <p className="aged">Last confirmed results. Your edits are not reflected below.</p>;

  return (
    <article className="stack" onClickCapture={use} onInputCapture={use}>
      <header className="spread intro">
        <div>
          <div className="row">
            <h1 ref={heading} tabIndex={-1}>
              Which {ABOUT[inputs.category].noun} for {project.name}?
            </h1>
            {report.recorded && (
              <span className="badge amber">
                Recorded run, {day(report.created_at)}. Price ages stay fixed to that date.
              </span>
            )}
          </div>
          <ProjectLine project={project} />
        </div>
        <div className="row">
          {onBack && (
            <button type="button" onClick={() => onBack({ needs: inputs.needs, sizes, size: inputs.size.name })}>
              Change tools
            </button>
          )}
          <button
            type="button"
            className={saving ? undefined : "primary"}
            aria-expanded={saving}
            aria-controls="save"
            disabled={state !== "ready"}
            onClick={() => setSaving(!saving)}
          >
            <Icon name={saving ? "close" : "save"} />
            {saving ? "Close preview" : "Preview export"}
          </button>
        </div>
      </header>

      {saving && state === "ready" && <SavePanel key={now} name={file} text={decisionMarkdown(report, decision)} />}

      <div className="stack" aria-busy={state === "working"}>
        {previous}
        <div inert={pending}>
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
      </div>

      <div className="stack" id="recalculate" tabIndex={-1}>
        <div role="status" className={state === "working" || (state === "ready" && change) ? "said change" : "said"}>
          {state === "working" ? "Recalculating from saved facts…" : state === "ready" && change && (
            <p><strong>{change.label}.</strong> {changeFeedback(change.before, decision, products)}</p>
          )}
        </div>
        {state === "failed" && (
          <div role="alert" className="change bad">
            <p>Recalculation failed. Results still show your last confirmed choices.</p>
            <button type="button" onClick={() => send(choices)}>Try again</button>
            <button type="button" onClick={() => {
              setChoices(confirmed.choices);
              setPast(confirmed.past);
              setChange(undefined);
              setState("ready");
            }}>Revert edits</button>
          </div>
        )}
        <div className="row">
          {past.length > 0 && <button type="button" className="link" onClick={undo}>Undo</button>}
          {(past.length > 0 || choices !== first) && (
            <button type="button" className="link" onClick={startOver}>Start over</button>
          )}
          <span className="sub">Links open the original run. Edits are temporary unless you keep a copy in this tab.</span>
          <button type="button" className="link" disabled={pending || saved === choices} onClick={() => remember(choices)}>
            {saved === choices ? "Kept in this tab" : "Keep these inputs in this tab"}
          </button>
          {saved && <>
            {saved !== choices && <button type="button" className="link" onClick={() => commit("Restored inputs", saved)}>Restore kept inputs</button>}
            <button type="button" className="link" onClick={() => remember(null)}>Forget kept inputs</button>
          </>}
          {storageError && <span role="alert">Could not update this tab’s saved inputs.</span>}
        </div>
      </div>

      <Amounts
        sizes={sizes}
        size={inputs.size}
        start={start}
        memory={project.memory}
        category={inputs.category}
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

      {pending && (
        <p className="aged">
          Comparisons are paused until your edits are confirmed. <a href="#recalculate">Return to edits</a>
        </p>
      )}
      <div className="stack" aria-busy={state === "working"} inert={pending} style={pending ? { display: "none" } : undefined}>
        <Chart storageKey={`chart:${props.owner}:${report.id}`} products={products} decision={decision} onProof={showProof} />
        <Growth report={report} decision={decision} sizes={confirmed.choices.sizes} whatIf={whatIf} onSize={switchSize} />
        <PlanTable report={report} decision={decision} open={open} onOpen={setOpen} />
      </div>
      <div id="after-plans" tabIndex={-1}><Stories report={report} /></div>

      <footer className="sub">
        Facts from {day(report.created_at)}. Recalculating does not fetch new prices. Changing a need or a size uses no AI and
        costs nothing.
      </footer>
    </article>
  );
}
