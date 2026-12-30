"use client";

import { useEffect, useLayoutEffect, useRef, useState, type SyntheticEvent } from "react";
import { decide, getHints, type Decision, type Need, type Report, type Size } from "@/api";
import { amount, changeFeedback, day, headline, LEVELS, METRICS, money, planName } from "@/facts";
import { ABOUT } from "@/categories";
import { decisionMarkdown } from "@/markdown";
import { keep, keptKey, readKept, type Choices } from "@/kept";
import { askWhatIf, type WhatIf } from "@/what-if";
import { Answer } from "./answer";
import { Chart } from "./chart";
import { Growth } from "./growth";
import { Amounts, Needs } from "./inputs";
import { PlanTable, type OpenCell } from "./plan-table";
import { SavePanel } from "./save";
import { Stories } from "./stories";
import { Icon, ProjectLine, useHeading, useStarting } from "./ui";

type Change = { label: string; before: Decision };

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
  const [confirmed, setConfirmed] = useState<{ choices: Choices; past: Choices[] }>({ choices: first, past: [] });
  const storageKey = keptKey(report);
  const [storageError, setStorageError] = useState(false);
  function remember(value: Choices) {
    try {
      keep(() => sessionStorage, storageKey, value, first);
      setStorageError(false);
    } catch {
      setStorageError(true);
    }
  }
  const [past, setPast] = useState<Choices[]>([]);
  const [change, setChange] = useState<Change>();
  const [state, setState] = useState<"ready" | "working" | "failed">("ready");
  const [asked, setAsked] = useState<{ decision: typeof decision; found: WhatIf }>();
  const [open, setOpen] = useState<OpenCell>();
  const [saving, setSaving] = useState(false);
  const [reset, setReset] = useState(0);
  const [above, setAbove] = useState(false);
  useEffect(() => {
    // Watch the pick itself. The rest of the answer can fill another screen on a phone.
    const heading = document.getElementById("answer");
    if (!heading) return;
    const observer = new IntersectionObserver((entries) => setAbove(entries.at(-1)!.boundingClientRect.bottom <= 0));
    observer.observe(heading);
    return () => observer.disconnect();
  }, [decision]);
  const jumps = useRef(0);
  const latest = useRef<AbortController>(undefined);
  // One drag of a slider: shown at once, sent when the hand rests, undone in one go.
  const drag = useRef<{ key: string; timer: ReturnType<typeof setTimeout> }>(undefined);
  const heading = useHeading();
  const wait = useStarting();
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
      remember(next);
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
    setChange({ label: "Last change undone", before: decision });
    send(past[past.length - 1], past.slice(0, -1));
  }

  function startOver() {
    latest.current?.abort();
    clearTimeout(drag.current?.timer);
    drag.current = undefined;
    held.current = [];
    setChange(undefined);
    setOpen(undefined);
    setSaving(false);
    setPast([]);
    setChoices(first);
    setConfirmed({ choices: first, past: [] });
    setDecision(report.decision);
    setState("ready");
    remember(first);
    try {
      sessionStorage.removeItem(`chart:${report.id}`);
    } catch {
      setStorageError(true);
    }
    setReset((n) => n + 1);
    heading.current?.focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }

  // After a reload the kept changes are applied like any other change, so they can be undone.
  useEffect(() => {
    const timer = setTimeout(() => {
      const kept = readKept(() => sessionStorage, storageKey, first);
      if (kept) commit("Your changes are back", kept);
    });
    return () => clearTimeout(timer);
    // Once, when the report is first shown.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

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
            <button type="button" disabled={pending} onClick={() => onBack({ needs: inputs.needs, sizes, size: inputs.size.name })}>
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
        <div inert={pending} id="recommendation" tabIndex={-1}>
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

      {above && change && state === "ready" && (
        <div className="change current-pick">
          <strong>{decision.pick ? now : now.charAt(0).toUpperCase() + now.slice(1)}</strong>
          <a href="#recommendation">View answer ↑</a>
        </div>
      )}
      <div className="stack" id="recalculate" tabIndex={-1}>
        <div role="status" className={state === "working" || (state === "ready" && change) ? "said change" : "said"}>
          {state === "working" ? wait ?? "Recalculating from saved facts…" : state === "ready" && change && (
            <p><strong>{change.label}.</strong> {changeFeedback(change.before, decision, products)}</p>
          )}
        </div>
        {state === "failed" && (
          <div role="alert" className="change bad">
            <p>The answer was not updated. It still shows your last choices.</p>
            <div className="row actions">
              <button type="button" onClick={() => send(choices)}>Try again</button>
              <button type="button" onClick={() => {
                setChoices(confirmed.choices);
                setPast(confirmed.past);
                setChange(undefined);
                setState("ready");
                remember(confirmed.choices);
              }}>Undo my change</button>
            </div>
          </div>
        )}
        {(past.length > 0 || choices !== first || storageError) && <div className="row">
          {past.length > 0 && <button type="button" className="link" onClick={undo}>Undo</button>}
          {(past.length > 0 || choices !== first) && (
            <>
              <button type="button" className="link" onClick={startOver}>Start over</button>
              <span className="sub">Links open the original run.</span>
            </>
          )}
          {storageError && <span role="alert">Could not update this tab’s saved inputs.</span>}
        </div>}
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
      <div key={reset} className="stack" aria-busy={state === "working"} inert={pending} style={pending ? { display: "none" } : undefined}>
        <Chart storageKey={`chart:${report.id}`} products={products} decision={decision} onProof={showProof} />
        <Growth report={report} decision={decision} sizes={confirmed.choices.sizes} whatIf={whatIf} onSize={switchSize} />
        <PlanTable report={report} decision={decision} open={open} onOpen={setOpen} />
      </div>
      <div id="after-plans" tabIndex={-1}><Stories report={report} /></div>

      <footer className="sub">
        Facts from {day(report.created_at)}. {decision.pick && decision.decided_by !== "person" && "Picked by fixed rules, not by AI. "}
        Recalculating does not fetch new prices. Changing a need or a size uses no AI and costs nothing. Looking all this up
        cost {money(report.research_cost_usd)}, which is not part of any tool’s price.
      </footer>
    </article>
  );
}
