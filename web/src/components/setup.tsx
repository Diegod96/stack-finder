"use client";

import { useEffect, useRef } from "react";
import type { Category } from "@/api";
import { ABOUT } from "@/categories";
import { chosen, startToRepeat, type Setup, type Start } from "@/flow";
import { Amounts, Needs } from "./inputs";
import { Choice, Logo, ProjectLine, useHeading, useStarting } from "./ui";

/** What we found in the project, and what to compare. A previous start may still be unconfirmed. */
export function SetupView(props: {
  setup: Setup;
  starting: boolean;
  error?: string;
  unsure?: boolean;
  onEdit: (change: Partial<Setup>) => void;
  onCategory: (category: Category) => void;
  onReload: () => void;
  onStart: (shown: Start | null) => void;
}) {
  const { setup, starting, onEdit } = props;
  const { project, products, category } = setup;
  const heading = useHeading();
  const wait = useStarting();

  const tools = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (setup.fromRun) {
      tools.current?.focus({ preventScroll: true });
      tools.current?.scrollIntoView({ block: "start" });
    }
  }, [setup.fromRun]);

  const warning = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    if (props.unsure && !starting) warning.current?.focus({ preventScroll: true });
  }, [props.unsure, starting]);

  const size = setup.sizes.find((s) => s.name === setup.size)!;
  const start = setup.startSizes.find((s) => s.name === setup.size)!;
  const replace = (next: typeof size) =>
    onEdit({ sizes: setup.sizes.map((s) => (s.name === next.name ? next : s)) });
  const picked = chosen(setup).length;
  const loading = products.state === "loading";
  const repeats = startToRepeat(setup) ?? null;
  const uses = new Set((project.uses ?? []).map((u) => u.product_id));

  return (
    <article>
      <fieldset className="stack plain" disabled={starting}>
        <legend className="sr">Check the project and choose tools</legend>
        <header className="intro">
          <h1 ref={heading} tabIndex={-1}>{project.name}</h1>
          <ProjectLine project={project} />
        </header>

        <section className="card pad" aria-labelledby="category">
          <h2 id="category">What are you choosing?</h2>
          <Choice
            legend="Kind of tool"
            name="category"
            value={category}
            options={setup.categories.map((value) => ({
              value,
              label: ABOUT[value].title,
            }))}
            onChange={props.onCategory}
          />
        </section>

        <Amounts
          sizes={setup.sizes}
          size={size}
          start={start}
          memory={project.memory}
          category={category}
          onSize={(name) => onEdit({ size: name })}
          onChange={(metric, value) =>
            replace({ ...size, usage: { ...size.usage, [metric]: { value, low: value, high: value } } })
          }
          onReset={() => replace(start)}
        />
        <Needs
          needs={setup.needs}
          original={project.needs}
          category={category}
          unknowns={project.unknowns ?? []}
          onChange={(need) => onEdit({ needs: setup.needs.map((n) => (n.id === need.id ? need : n)) })}
        />

        <section className="card pad" aria-labelledby="tools" aria-busy={products.state === "loading"}>
          <div className="spread">
            <h2 ref={tools} id="tools" tabIndex={-1}>Tools to compare</h2>
            {setup.fromRun && !starting && <a href={`?run=${encodeURIComponent(setup.fromRun)}`}>Back to report</a>}
          </div>
          <p className="sub">
            From our hand-kept list of {ABOUT[category].noun}s. Untick any you do not want to see.
          </p>
          {products.state === "loading" && <p className="tools-loading sub" role="status">{wait ?? "Loading the list"}</p>}
          {products.state === "failed" && (
            <div className="change bad" role="alert">
              <p>The list did not load. {products.why}</p>
              <button type="button" onClick={props.onReload}>Try again</button>
            </div>
          )}
          {products.state === "ready" && !products.list.length && (
            <p className="empty">There are no tools of this kind on our list yet.</p>
          )}
          {products.state === "ready" && (
            <ul className="tools">
              {products.list.map((p) => (
                <li key={p.id}>
                  <label>
                    <input
                      type="checkbox"
                      checked={!setup.skipped.includes(p.id)}
                      onChange={(e) =>
                        onEdit({
                          skipped: e.target.checked
                            ? setup.skipped.filter((id) => id !== p.id)
                            : [...setup.skipped, p.id],
                        })
                      }
                    />
                    <Logo product={p} />
                    <span>
                      <strong>{p.name}</strong>
                      <small>
                        {p.plans.length} {p.plans.length === 1 ? "plan" : "plans"}
                        {uses.has(p.id) && ", already in your project"}
                      </small>
                    </span>
                  </label>
                </li>
              ))}
            </ul>
          )}
        </section>

        <div className="go">
          <div className="run-notice" id="run-notice">
            {props.error && <p role="alert" className="refusal">{props.error}</p>}
            {props.unsure ? (
              <p ref={warning} tabIndex={-1} className="risk">
                {repeats
                  ? "This start got no clear answer before, so its run may be going. Trying it again asks for that same run and never starts a second one."
                  : "The earlier run may still be going. Starting another could make us pay twice for research."}
              </p>
            ) : !props.error && !(starting && wait) && (
              <p className="sub">We pay for research up to a limit per run. Your monthly tool budget is separate.</p>
            )}
            {starting && wait && <p role="status" className="sub">{wait}</p>}
          </div>
          <button
            // Another button for each start to repeat, and for a new one. A press that also leaves a box can
            // change which it is, and then does not count: what it would do was never on the button.
            key={repeats ? setup.unanswered!.indexOf(repeats) : "new"}
            type="button"
            className="primary"
            // With no tool ticked it stays clickable, and the press says what is missing.
            disabled={products.state !== "ready" || !products.list.length || starting}
            aria-describedby="run-notice"
            aria-busy={starting}
            // Nor does the second half of a double click, as the first can have changed it.
            onClick={(e) => {
              if (e.detail > 1) return;
              props.onStart(repeats);
              if (!picked) document.getElementById("tools")?.focus();
            }}
          >
            {starting ? "Starting" : loading ? "Loading tools…" : repeats ? "Try that start again" : props.unsure ? "Start another run" : picked ? `Compare ${picked} ${picked === 1 ? "tool" : "tools"}` : "Compare tools"}
          </button>
        </div>
      </fieldset>
    </article>
  );
}
