"use client";

import { useState } from "react";
import type { Product, RunEvent } from "@/api";
import { money } from "@/facts";
import { chosen, type Flow } from "@/flow";
import { firstToolCost, MAYBE_CHARGED, possibleCharge, stages, withoutResult } from "@/progress";
import { Icon, Logo, useHeading, useStarting } from "./ui";

export function ProgressView(props: {
  flow: Extract<Flow, { step: "running" }>;
  onBack: () => void;
  onRetry: () => void;
  onReset: () => void;
}) {
  const { run, setup, offline, error } = props.flow;
  const heading = useHeading();
  const wait = useStarting();

  const events = run?.events ?? [];
  // After a possible charge nothing is offered, also when a later look at the run fails.
  const charge = run && possibleCharge(run);
  const isUnsure = charge !== undefined;
  const gone = props.flow.gone;
  const back = <CopyLink runId={props.flow.runId} />;
  const check = <button type="button" onClick={props.onRetry}>Check again</button>;
  const recovery = (
    <div className="row">
      {error && !gone && check}
      {setup ? (
        <button type="button" className="primary" onClick={props.onBack}>Change needs or tools</button>
      ) : (
        <button type="button" className="primary" onClick={props.onReset}>Set up a new run</button>
      )}
    </div>
  );
  if (!run || (error && !isUnsure)) {
    return (
      <article className="stack">
        <header className="intro">
          <h1 ref={heading} tabIndex={-1}>
            {!error ? "Looking up this run" : gone ? "We can’t find this run" : "We couldn’t open this run"}
          </h1>
          {error ? (
            <p role="alert">{gone ? "Check that the link is complete." : `${error} Checking again only looks up this run.`}</p>
          ) : (
            <p role="status" className="sub">
              {wait ?? (offline ? "We lost touch with the server. We’ll keep checking." : "Checking status. No new research will start.")}
            </p>
          )}
        </header>
        {run && <p>Last reported research cost: {money(run.cost_usd)} of {money(run.limit_usd)}.</p>}
        {offline && back}
        {offline && <div className="row">{check}</div>}
        {error ? (
          recovery
        ) : (
          <div className="columns" aria-hidden="true">
            <div className="placeholder" />
            <div className="placeholder" />
          </div>
        )}
      </article>
    );
  }
  const status = run.status;
  const last = events.at(-1);
  const first = firstToolCost(events);
  // What was last said of each tool can sound as if it still goes on. After this ending it is only history.
  const tools = setup && !isUnsure ? chosen(setup) : [];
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
        {status === "running" ? (
          <>
            {wait && <p role="status" className="sub">{wait}</p>}
            {back}
          </>
        ) : (
          <p className="sub">
            {isUnsure
              ? "This run made no final report, so it recommends no tool."
              : "No tool was picked, because we never guess from half the facts."}
          </p>
        )}
      </header>

      {status === "stopped_at_limit" && (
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
          <p>{isUnsure ? MAYBE_CHARGED : run.error ?? "Something went wrong."}</p>
        </div>
      )}
      {offline && !isUnsure && !wait && (
        <div role="status" className="change warn">
          <p>We lost touch with the server. The run may still be going, so we keep checking. Checking again only looks up this run.</p>
          {check}
        </div>
      )}
      {status !== "running" && !isUnsure && recovery}

      <div className="columns">
        <section className="card pad" aria-labelledby="steps">
          <h2 id="steps">{events.length ? "Steps" : "Research"}</h2>
          {events.length > 0 && (
            <ol className="stages">
              {stages(events, status, isUnsure).map(({ step, label, state }) => (
                <li key={step} className={state} aria-current={state === "now" ? "step" : undefined}>
                  <span className="stage-dot" aria-hidden="true">
                    {state === "done" && <Icon name="check" />}
                    {state === "stopped" && <Icon name="no" />}
                  </span>
                  <span>
                    {label}
                    {state === "last" || state === "unrecorded" ? (
                      <small>{state === "last" ? "Last step on record" : "Nothing on record"}</small>
                    ) : (
                      <span className="sr">
                        {{ done: ", done", now: ", in progress", waiting: ", not started", stopped: ", stopped here" }[state]}
                      </span>
                    )}
                    {/* A charge that may have come after its last event would make this too low. */}
                    {step === "first_tool" && first !== null && state !== "last" && (
                      <small>The first tool cost {money(first)} to check</small>
                    )}
                  </span>
                </li>
              ))}
            </ol>
          )}
          <div className="foot-note">
            <div className="spread">
              <span>Research cost so far</span>
              <strong>{money(run.cost_usd)} of {money(run.limit_usd)}</strong>
            </div>
            <span className="meter" aria-hidden="true">
              <i style={{ width: `${run.limit_usd ? Math.min(100, (run.cost_usd / run.limit_usd) * 100) : 0}%` }} />
            </span>
            <p className="sub">This is what the research costs us. It is not part of any tool’s price.</p>
            {isUnsure && (
              <>
                <div className="spread">
                  <span>Possible charge, estimated</span>
                  <strong>{charge === null ? "Unknown" : money(charge)}</strong>
                </div>
                <p className="sub">
                  Estimated when the run stopped, not an invoice. The research cost may already include it.
                </p>
              </>
            )}
          </div>
        </section>

        <section className="card pad" aria-labelledby="news">
          <h2 id="news">{tools.length ? "Tools" : "What happened"}</h2>
          {/* The list shows the newest message. This one reads it out. */}
          {!(isUnsure && last) && (
            <p role="status" className={last ? "sr" : "sub"}>{last?.message ?? (status === "running" ? "Waiting for the first update." : "No steps were recorded.")}</p>
          )}
          {tools.length ? <Tools tools={tools} events={events} /> : <Log events={isUnsure ? withoutResult(events) : events} />}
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

/** The way back to this run. */
function CopyLink({ runId }: { runId: string }) {
  const [said, setSaid] = useState("");
  const [link, setLink] = useState(""); // shown when copying is refused
  const copy = async () => {
    const url = new URL(`?run=${encodeURIComponent(runId)}`, location.href).href;
    try {
      await navigator.clipboard.writeText(url);
      setSaid("Copied");
    } catch {
      setLink(url);
      setSaid("Select the link and copy it");
    }
  };
  return (
    <>
      <p className="sub">This page updates by itself. You can close it and come back with this link.</p>
      <div className="row run-copy">
        <button type="button" onClick={copy}>Copy link</button>
        <span role="status" className="sub">{said}</span>
      </div>
      {link && (
        <input className="run-link" readOnly value={link} autoFocus aria-label="Link to this run" onFocus={(e) => e.currentTarget.select()} />
      )}
    </>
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
        </li>
      ))}
    </ol>
  );
}
