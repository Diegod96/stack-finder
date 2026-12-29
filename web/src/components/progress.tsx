"use client";

import type { Product, RunEvent } from "@/api";
import { money } from "@/facts";
import { chosen, type Flow } from "@/flow";
import { firstToolCost, MAYBE_CHARGED, possibleCharge, stages, withoutResult } from "@/progress";
import { Icon, Logo, useHeading } from "./ui";

export function ProgressView(props: {
  flow: Extract<Flow, { step: "running" }>;
  onBack: () => void;
  onRetry: () => void;
  onReset: () => void;
}) {
  const { run, setup, offline, error } = props.flow;
  const heading = useHeading();

  const events = run?.events ?? [];
  const resume = (
    <p>
      <a href={`?run=${encodeURIComponent(props.flow.runId)}`}>Resume this run</a>
      {" · "}Save this link to check progress without starting another run.
    </p>
  );
  const check = <button type="button" onClick={props.onRetry}>Check again</button>;
  const recovery = (
    <div className="row">
      {error && check}
      {setup ? (
        <button type="button" className="primary" onClick={props.onBack}>Change needs or tools</button>
      ) : (
        <button type="button" className="primary" onClick={props.onReset}>Start again</button>
      )}
    </div>
  );
  if (!run || error) {
    return (
      <article className="stack">
        <header className="intro">
          <h1 ref={heading} tabIndex={-1}>
            {error ? "Run unavailable" : "Looking up this run"}
          </h1>
          {error ? (
            <p role="alert">{error} Checking again only looks up this run.</p>
          ) : (
            <p role="status" className="sub">
              {offline ? "We lost touch with the server. We’ll keep checking." : "Checking status. No new research will start."}
            </p>
          )}
        </header>
        {run && <p>Last reported research cost: {money(run.cost_usd)} of {money(run.limit_usd)}.</p>}
        {offline && resume}
        {offline && <div className="row">{check}</div>}
        {error && recovery}
      </article>
    );
  }
  const status = run.status;
  const last = events.at(-1);
  const first = firstToolCost(events);
  const charge = possibleCharge(run);
  const isUnsure = charge !== undefined;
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
        <p className="sub">
          {status === "running"
            ? "This page updates by itself. You can reload it and the run will still be here."
            : isUnsure
              ? "This run made no final report, so it recommends no tool."
              : "No tool was picked, because we never guess from half the facts."}
        </p>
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
      {offline && (
        <div role="status" className="change warn">
          <p>We lost touch with the server. The run may still be going, so we keep checking. Checking again only looks up this run.</p>
          {check}
        </div>
      )}
      {status === "running" ? resume : !isUnsure && recovery}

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
          {!(isUnsure && last) && (
            <p role="status" className="sub">{last?.message ?? (status === "running" ? "Waiting for the first update." : "No steps were recorded.")}</p>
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
