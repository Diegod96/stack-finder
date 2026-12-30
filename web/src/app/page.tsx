"use client";

import { useEffect, useLayoutEffect, useState, useSyncExternalStore, type ReactNode } from "react";
import * as api from "@/api";
import { ProgressView } from "@/components/progress";
import { ReportView } from "@/components/report-view";
import { SetupView } from "@/components/setup";
import { Icon, Top, useNarrow, useStarting } from "@/components/ui";
import { ABOUT } from "@/categories";
import { busy, createFlow, sizesFor, toSource, type Flow } from "@/flow";

const KINDS = { github: "GitHub link", site: "Live site", description: "Description" };
const READING = {
  github: "Reading public project files…",
  site: "Reading site metadata…",
  description: "Reading your description…",
};

function route(flow: Flow) {
  const id = flow.step === "running" || flow.step === "report" ? flow.runId : undefined;
  if (id) return `?run=${encodeURIComponent(id)}`;
  if (flow.step === "report" || (flow.step === "reading" && flow.what === "demo")) return "?demo=1";
  return "";
}

function currentRoute() {
  const query = new URLSearchParams(location.search);
  const run = query.get("run");
  return run ? `?run=${encodeURIComponent(run)}` : query.get("demo") === "1" ? "?demo=1" : "";
}

/** For the browser's tab. A project is named only for the demo and for one that is public on GitHub. */
function titleOf(open: Flow | null) {
  if (open?.step === "running" && busy(open)) return "Comparing tools, Stack Finder";
  if (open?.step !== "report") return "Stack Finder";
  const { project, decision } = open.report;
  if (open.runId && project.source.kind !== "github") return "Stack Finder";
  return `${ABOUT[decision.inputs.category].title} for ${project.name}, Stack Finder`;
}

export default function Home() {
  const [control] = useState(() => createFlow(api));
  const flow = useSyncExternalStore<Flow | null>(control.subscribe, control.get, () => null);
  const text = useSyncExternalStore(control.subscribe, control.draft, () => "");
  const previousRun = useSyncExternalStore(control.subscribe, control.earlier, () => "");
  const wait = useStarting();

  // Only saved run IDs and the public demo go into history. Back and Forward never start research.
  // Before the first paint, so that a run or the demo in the address opens without the start page.
  useLayoutEffect(() => {
    function restore() {
      const current = control.get();
      if (currentRoute() === route(current)) return;
      if (current.step === "setup" && current.starting) {
        history.pushState(null, "", location.pathname);
        return;
      }
      const target = currentRoute();
      if (current.step === "running" && busy(current)) control.leave(route(current));
      else if (control.earlier() === target) control.leave("");
      control.reset();
      const id = new URLSearchParams(location.search).get("run");
      if (id) void control.resume(id);
      else if (target === "?demo=1") void control.openDemo();
    }
    restore();
    window.addEventListener("popstate", restore);
    return () => {
      window.removeEventListener("popstate", restore);
      control.reset();
    };
  }, [control]);

  useEffect(() => {
    if (!flow || flow !== control.get() || (flow.step === "reading" && flow.what === "demo")) return;
    if (flow.step === "start" && flow.error && currentRoute() === "?demo=1") {
      history.replaceState(null, "", location.pathname);
      return;
    }
    const next = route(flow);
    if (currentRoute() !== next) history.pushState(null, "", next || location.pathname);
  }, [flow, control]);

  const starting = flow?.step === "setup" && flow.starting;
  useEffect(() => {
    if (!starting) return;
    function warn(event: BeforeUnloadEvent) {
      event.preventDefault();
      event.returnValue = true;
    }
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [starting]);

  const title = titleOf(flow);
  useEffect(() => {
    document.title = title;
  }, [title]);
  const narrow = useNarrow();
  const hint = narrow ? "Link or description" : "GitHub link, live site or a short description";

  if (!flow) {
    // The header as it is coming, with nothing in it. Nothing of anyone is in the page.
    return (
      <>
        <Top>
          <form>
            <span className="ask">
              <Icon name="link" />
              <input aria-label="GitHub link, live site or a short description" placeholder={hint} disabled />
            </span>
            <button type="button" className="read" disabled>Read project</button>
          </form>
          <button type="button" disabled>Open the demo</button>
        </Top>
        <main className="frame" role="status">
          <span className="sr">Opening Stack Finder…</span>
          <div className="placeholder" />
        </main>
      </>
    );
  }
  const reading = flow.step === "reading" ? flow.what : null;
  const locked = busy(flow);
  // In the start card on the first step, and in the header on every other one.
  const form = (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        control.readProject(text);
      }}
    >
      <label className="sr" htmlFor="project">GitHub link, live site or a short description</label>
      <span className="ask">
        <Icon name="link" />
        <input
          id="project"
          required
          disabled={locked}
          aria-invalid={flow.step === "start" && !!flow.error}
          aria-describedby={flow.step !== "start" ? undefined : flow.error ? "project-error project-use" : "project-use"}
          maxLength={20000}
          autoComplete="off"
          spellCheck={false}
          value={text}
          onChange={(e) => control.write(e.target.value)}
          placeholder={hint}
        />
        {text.trim() && <span className="badge">{KINDS[toSource(text).kind]}</span>}
      </span>
      <button
        className={flow.step === "start" ? "read primary" : "read"}
        disabled={locked}
        aria-busy={reading === "project"}
      >
        {reading === "project" ? "Reading" : "Read project"}
      </button>
    </form>
  );
  return (
    <>
      <Top>
        {flow.step !== "start" && form}
        <button
          type="button"
          className={flow.step === "start" ? "demo" : undefined}
          onClick={control.openDemo}
          disabled={locked}
          aria-busy={reading === "demo"}
        >
          {reading === "demo" ? "Opening" : "Open the demo"}
        </button>
      </Top>
      <main className="frame">
        {previousRun && !locked && route(flow) !== previousRun && (
          <p className="change warn">
            <span>
              <a href={previousRun}>Check the earlier run</a> before starting another. Research may still be in progress.
            </span>
          </p>
        )}
        {flow.step === "start" && flow.error && <p id="project-error" role="alert" className="change bad">{flow.error}</p>}
        {reading && (
          <p role="status" className="placeholder pad">
            {wait ?? (reading === "demo"
              ? "Opening the demo, a recorded run of a real project"
              : READING[toSource(text).kind])}
          </p>
        )}
        {flow.step === "start" && <Welcome form={form} />}
        {flow.step === "setup" && (
          <SetupView
            key={flow.setup.project.id}
            setup={flow.setup}
            starting={flow.starting}
            error={flow.error}
            unsure={flow.unsure}
            onEdit={control.edit}
            onCategory={control.setCategory}
            onReload={control.loadProducts}
            onStart={control.startRun}
          />
        )}
        {flow.step === "running" && (
          <ProgressView
            key={flow.runId}
            flow={flow}
            onBack={() => control.back()}
            onRetry={() => control.resume(flow.runId)}
            onReset={control.reset}
          />
        )}
        {flow.step === "report" && (
          <ReportView
            key={flow.report.id}
            report={flow.report}
            sizes={flow.setup && sizesFor(flow.setup)}
            onBack={flow.setup && control.back}
          />
        )}
      </main>
    </>
  );
}

function Welcome({ form }: { form: ReactNode }) {
  return (
    <section className="card welcome">
      <h1>Find the right tool and plan for your project</h1>
      <p>
        We compare databases, app hosting, servers, login services, payment services, email services and AI
        models, and show the proof for every price and limit.
      </p>
      {form}
      <ol>
        <li>
          <strong>Describe your project</strong>
          <span id="project-use">We read public GitHub files, site metadata or your description and save the project. We never run your code.</span>
        </li>
        <li>
          <strong>Check what it needs</strong>
          <span>Needs found in code link to their line. Change anything.</span>
        </li>
        <li>
          <strong>Get one clear pick</strong>
          <span>With its cost, the runner-up and what would change it.</span>
        </li>
      </ol>
    </section>
  );
}
