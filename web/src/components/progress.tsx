"use client";

import { useEffect, useRef } from "react";
import type { Product, RunEvent } from "@/api";
import { money } from "@/facts";
import { chosen, type Flow } from "@/flow";
import { firstToolCost, stages } from "@/progress";
import { Icon, Logo } from "./ui";

export function ProgressView(props: {
  flow: Extract<Flow, { step: "running" }>;
  onBack: () => void;
  onRetry: () => void;
  onReset: () => void;
}) {
  const { run, setup, offline, error } = props.flow;
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    heading.current?.focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }, []);

  const events = run?.events ?? [];
  const status = error ? "failed" : (run?.status ?? "running");
  const last = events.at(-1);
  const first = firstToolCost(events);
  const tools = setup ? chosen(setup) : [];
  const about = setup ? ` for ${setup.project.name}` : "";
  const title = {
    running: `Comparing tools${about}`,
    done: `Comparing tools${about}`,
    stopped_at_limit: "Stopped at the spending limit",
    failed: "This run did not finish",
  }[status];

  return (
    <article className="stack">
      <header className="intro">
        <h1 ref={heading} tabIndex={-1}>{title}</h1>
        <p className="sub">
          {status === "running"
            ? "This page updates by itself. You can reload it and the run will still be here."
            : "No tool was picked, because we never guess from half the facts."}
        </p>
      </header>

      {status === "stopped_at_limit" && run && (
        <div role="alert" className="change warn">
          <p>
            <strong>
              The run stopped after {money(run.cost_usd)} of its {money(run.limit_usd)} limit.
            </strong>{" "}
            The next step could have gone over it. Comparing fewer tools costs less.
          </p>
        </div>
      )}
      {status === "failed" && (
        <div role="alert" className="change bad">
          <p>{error ?? run?.error ?? "Something went wrong."}</p>
        </div>
      )}
      {offline && (
        <div role="status" className="change warn">
          <p>We lost touch with the server. The run may still be going, so we keep checking.</p>
        </div>
      )}
      {status !== "running" && (
        <div className="row">
          {error && <button type="button" onClick={props.onRetry}>Check again</button>}
          {setup ? (
            <button type="button" className="primary" onClick={props.onBack}>Change needs or tools</button>
          ) : (
            <button type="button" className="primary" onClick={props.onReset}>Start again</button>
          )}
        </div>
      )}

      <div className="columns">
        <section className="card pad" aria-labelledby="steps">
          <h2 id="steps">Steps</h2>
          <ol className="stages">
            {stages(events, status).map(({ step, label, state }) => (
              <li key={step} className={state} aria-current={state === "now" ? "step" : undefined}>
                <span className="stage-dot" aria-hidden="true">
                  {state === "done" && <Icon name="check" />}
                  {state === "stopped" && <Icon name="no" />}
                </span>
                <span>
                  {label}
                  <span className="sr">
                    {{ done: ", done", now: ", in progress", waiting: ", not started", stopped: ", stopped here" }[state]}
                  </span>
                  {step === "first_tool" && first !== null && (
                    <small>The first tool cost {money(first)} to check</small>
                  )}
                </span>
              </li>
            ))}
          </ol>
          <div className="foot-note">
            <div className="spread">
              <span>Research cost so far</span>
              {run ? (
                <strong>
                  {money(run.cost_usd)} of {money(run.limit_usd)}
                </strong>
              ) : (
                <span>Not known yet</span>
              )}
            </div>
            {run && (
              <span className="meter" aria-hidden="true">
                <i style={{ width: `${run.limit_usd ? Math.min(100, (run.cost_usd / run.limit_usd) * 100) : 0}%` }} />
              </span>
            )}
            <p className="sub">This is what the research costs us. It is not part of any tool’s price.</p>
          </div>
        </section>

        <section className="card pad" aria-labelledby="news">
          <h2 id="news">{tools.length ? "Tools" : "What happened"}</h2>
          <p role="status" className="sub">{last?.message ?? "Waiting for the first news."}</p>
          {tools.length ? <Tools tools={tools} events={events} /> : <Log events={events} />}
          {tools.length > 0 && events.length > 0 && (
            <details>
              <summary>Everything that happened ({events.length})</summary>
              <Log events={events} />
            </details>
          )}
        </section>
      </div>
    </article>
  );
}

function Tools({ tools, events }: { tools: Product[]; events: RunEvent[] }) {
  return (
    <ul className="news">
      {tools.map((p) => {
        const said = events.findLast((e) => e.product_id === p.id)?.message;
        return (
          <li key={p.id}>
            <Logo product={p} />
            <span>
              <strong>{p.name}</strong>
              <small>{said ? said.replace(`${p.name}: `, "") : "Not checked yet"}</small>
            </span>
          </li>
        );
      })}
    </ul>
  );
}

function Log({ events }: { events: RunEvent[] }) {
  return (
    <ol className="log">
      {events.map((e) => (
        <li key={e.seq}>
          <span>{e.message}</span>
          <small>{money(e.cost_usd ?? 0)} so far</small>
        </li>
      ))}
    </ol>
  );
}
