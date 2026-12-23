"use client";

import { useEffect, useRef, useState } from "react";
import {
  decide,
  type DecisionInputs,
  type Metric,
  type Need,
  type Report,
  type Size,
} from "@/api";
import { CATEGORIES, costCell, day, findPlan, money, planName, result } from "@/facts";
import { decisionMarkdown } from "@/markdown";
import { Answer } from "./answer";
import { Chart } from "./chart";
import { Growth } from "./growth";
import { Amounts, Needs } from "./inputs";
import { PlanTable } from "./plan-table";
import { Choice } from "./ui";

export function ReportView({ report }: { report: Report }) {
  const { products, project } = report;
  const [decision, setDecision] = useState(report.decision);
  const [inputs, setInputs] = useState<DecisionInputs>(report.decision.inputs);
  // Each size keeps its own edits while the person switches between them.
  const [sizes, setSizes] = useState<Size[]>(() =>
    report.sizes.map((s) => (s.name === inputs.size.name ? inputs.size : s)),
  );
  const [state, setState] = useState<"ready" | "working" | "failed">("ready");
  const latest = useRef(0);
  const heading = useRef<HTMLHeadingElement>(null);

  useEffect(() => heading.current?.focus(), []);

  async function update(next: DecisionInputs) {
    const turn = ++latest.current;
    setInputs(next);
    setState("working");
    try {
      const answer = await decide(report.id, next);
      if (turn !== latest.current) return;
      setDecision(answer);
      setState("ready");
    } catch {
      if (turn === latest.current) setState("failed");
    }
  }

  function setSize(size: Size) {
    setSizes(sizes.map((s) => (s.name === size.name ? size : s)));
    update({ ...inputs, size });
  }

  function setAmount(metric: Metric, value: number) {
    const usage = { ...inputs.size.usage, [metric]: { value, low: value, high: value } };
    setSize({ ...inputs.size, usage });
  }

  function setNeed(need: Need) {
    update({ ...inputs, needs: inputs.needs.map((n) => (n.id === need.id ? need : n)) });
  }

  function save() {
    const file = new Blob([decisionMarkdown(report, decision)], { type: "text/markdown" });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(file);
    const name = project.name.toLowerCase().replace(/[^a-z0-9]+/g, "-");
    link.download = `${name}-${report.decision.inputs.category}-decision.md`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  }

  const short = decision.pick
    ? `${planName(products, decision.pick)}, ${costCell(result(decision, decision.pick), findPlan(products, decision.pick).plan).text} a month`
    : decision.outcome === "tie"
      ? "A tie. Your choice"
      : "No verified fit";
  const original = 
    report.sizes.find((s) => s.name === inputs.size.name) ?? report.decision.inputs.size;

  return (
    <article className="report">
      {report.id === "sample" ? (
        <p className="notice">
          <strong>Made-up sample.</strong> The project, vendors, prices and quotes are invented.
        </p>
      ) : (
        report.recorded && (
          <p className="notice">
            <strong>Recorded run</strong> from {day(report.created_at)}.
          </p>
        )
      )}
      <header>
        <h2 ref={heading} tabIndex={-1}>
          Which {CATEGORIES[inputs.category]} for {project.name}?
        </h2>
        <p className="muted">{project.summary}</p>
      </header>

      <div className="bar">
        <Choice
          legend="Project size"
          name="size"
          value={inputs.size.name}
          options={sizes.map((s) => ({ value: s.name, label: s.label }))}
          onChange={(name) => setSize(sizes.find((s) => s.name === name)!)}
        />
        <p role="status" className="bar-pick">
          {state === "working" ? "Working it out" : state === "failed" ? "Not up to date" : short}
        </p>
        <button className="primary" onClick={save} disabled={state !== "ready"}>
          Save decision
        </button>
      </div>
      {state === "failed" && (
        <div role="alert" className="notice bad">
          <span>Your last change did not go through. The answer below is for your earlier choices.</span>
          <button onClick={() => update(inputs)}>Try again</button>
        </div>
      )}

      <div className={state === "ready" ? undefined : "stale"} aria-busy={state === "working"}>
        <Answer
          report={report}
          decision={decision}
          onPrefer={(id) => update({ ...inputs, preferred_plan_id: id })}
        />
      </div>

      <div className="columns">
        <Needs
          needs={inputs.needs}
          original={project.needs}
          category={inputs.category}
          unknowns={project.unknowns}
          onChange={setNeed}
        />
        <Amounts
          size={inputs.size}
          original={original}
          onChange={setAmount}
          onReset={() => setSize(original)}
        />
      </div>

      <div className={state === "ready" ? undefined : "stale"} aria-busy={state === "working"}>
        <Chart products={products} decision={decision} />
        <PlanTable report={report} decision={decision} />
        <Growth products={products} decision={decision} />
      </div>

      <footer className="muted">
        Looking all this up cost {money(report.research_cost_usd)}. That is our research cost, not part
        of any price above. Changing a need or a size is free.
      </footer>
    </article>
  );
}
