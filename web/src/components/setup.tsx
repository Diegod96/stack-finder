"use client";

import { useEffect, useRef } from "react";
import type { Category } from "@/api";
import { CATEGORIES, CATEGORY_TITLES, day } from "@/facts";
import { chosen, type Setup } from "@/flow";
import { Amounts, Needs } from "./inputs";
import { Choice, Icon, Logo, Out } from "./ui";

/** What we found in the project, and what to compare. Nothing has been spent yet. */
export function SetupView(props: {
  setup: Setup;
  starting: boolean;
  error?: string;
  unsure?: boolean;
  onEdit: (change: Partial<Setup>) => void;
  onCategory: (category: Category) => void;
  onReload: () => void;
  onStart: () => void;
}) {
  const { setup, starting, onEdit } = props;
  const { project, products, category } = setup;
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    heading.current?.focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }, []);

  const size = setup.sizes.find((s) => s.name === setup.size)!;
  const start = setup.startSizes.find((s) => s.name === setup.size)!;
  const replace = (next: typeof size) =>
    onEdit({ sizes: setup.sizes.map((s) => (s.name === next.name ? next : s)) });
  const picked = chosen(setup).length;
  const uses = new Set((project.uses ?? []).map((u) => u.product_id));

  return (
    <article>
      <fieldset className="stack plain" disabled={starting}>
        <legend className="sr">Check the project and choose tools</legend>
        <header className="intro">
          <h1 ref={heading} tabIndex={-1}>{project.name}</h1>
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
        </header>

        <section className="card pad" aria-labelledby="category">
          <h2 id="category">What are you choosing?</h2>
          <Choice
            legend="Kind of tool"
            name="category"
            value={category}
            options={(Object.keys(CATEGORY_TITLES) as Category[]).map((value) => ({
              value,
              label: CATEGORY_TITLES[value],
            }))}
            onChange={props.onCategory}
          />
        </section>

        <div className="columns">
          <Amounts
            sizes={setup.sizes}
            size={size}
            start={start}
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
        </div>

        <section className="card pad" aria-labelledby="tools" aria-busy={products.state === "loading"}>
          <h2 id="tools">Tools to compare</h2>
          <p className="sub">
            From our hand-kept list of {CATEGORIES[category]}s. Untick any you do not want to see.
          </p>
          {products.state === "loading" && <p className="empty" role="status">Loading the list</p>}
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

        {props.error && <p role="alert" className="change bad">{props.error}</p>}
        {props.unsure && (
          <p role="alert" className="change warn">
            We lost the answer when starting the run, so it may be going without this page. Starting another
            could pay for the research twice.
          </p>
        )}
        <div className="go">
          <p className="sub">
            We read the vendors’ pages for missing facts. Each run has a spending limit, and stops when it is
            reached.
          </p>
          <button type="button" className="primary" disabled={!picked || starting} onClick={props.onStart}>
            {starting ? "Starting" : props.unsure ? "Start another run" : `Compare ${picked} ${picked === 1 ? "tool" : "tools"}`}
            <Icon name="arrow" />
          </button>
        </div>
      </fieldset>
    </article>
  );
}
