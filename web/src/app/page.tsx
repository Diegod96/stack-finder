"use client";

import { useEffect, useLayoutEffect, useState, useSyncExternalStore, type ReactNode } from "react";
import { currentRoute, opensInAddress, restoreAddress, route } from "@/address";
import * as api from "@/api";
import { ProgressView } from "@/components/progress";
import { ReportView } from "@/components/report-view";
import { SetupView } from "@/components/setup";
import { Icon, Top, useNarrow, useStarting } from "@/components/ui";
import { ABOUT } from "@/categories";
import { busy, createFlow, sizesFor, toSource, type Flow } from "@/flow";
import { wakeWhenSeen } from "@/wake";

const KINDS = { github: "GitHub link", site: "Live site", description: "Description" };
const READING = {
  github: "Reading public project files…",
  site: "Reading site metadata…",
  description: "Reading your description…",
};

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

  // Only saved project and run IDs and the public demo go into history. Back and Forward never start research.
  // Before the first paint, so that a run or the demo in the address opens without the start page.
  useLayoutEffect(() => {
    function restore() {
      restoreAddress(control, {
        search: location.search,
        pathname: location.pathname,
        push: (url) => history.pushState(null, "", url),
      });
    }
    restore();
    window.addEventListener("popstate", restore);
    return () => {
      window.removeEventListener("popstate", restore);
      control.reset();
    };
  }, [control]);

  useEffect(() => {
    if (!flow || flow !== control.get() || flow.step === "reading") return;
    if (flow.step === "start" && flow.openError && opensInAddress(location.search)) {
      history.replaceState(null, "", location.pathname);
      return;
    }
    const next = route(flow);
    if (currentRoute(location.search) !== next) history.pushState(null, "", next || location.pathname);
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
    // The header as it is coming, with nothing in it. The page has not opened yet.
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
  const reading = flow.step === "reading" ? (flow.projectId ? "setup" : flow.what) : flow.replacing;
  const readError = flow.step === "start" ? flow.error : flow.readError;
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
          aria-invalid={!!readError}
          aria-describedby={readError ? "project-error" : flow.step === "start" ? "project-use" : undefined}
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
      <Top onHome={() => {
        if (flow.step !== "start") {
          control.write("");
          control.reset();
        }
        window.scrollTo(0, 0);
      }} locked={locked}>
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
        {readError && <p id="project-error" role="alert" className="change bad">{readError}</p>}
        {flow.openError && <p role="alert" className="change bad">{flow.openError}</p>}
        {reading && (
          <p role="status" className={flow.replacing ? "change replacing" : "placeholder pad"}>
            {wait ?? (reading === "demo"
              ? "Opening the demo, a recorded run of a real project"
              : reading === "setup" ? "Reopening setup…" : READING[toSource(text).kind])}
          </p>
        )}
        {flow.step === "start" && <><Welcome form={form} /><RecentReports /></>}
        <div inert={!!flow.replacing}>
          {flow.step === "setup" && (
            <SetupView
              key={flow.setup.project.id}
              setup={flow.setup}
              starting={flow.starting}
              error={flow.error}
              unsure={flow.unsure || !!previousRun}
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
              onBack={flow.runId ? control.back : undefined}
            />
          )}
        </div>
      </main>
    </>
  );
}

const reportDate = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });

function RecentReports() {
  const [reports, setReports] = useState<api.RecentReport[]>();
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const stop = new AbortController();
    // Reading the list also wakes the service, once the start page is visible.
    const wake = wakeWhenSeen(() => !document.hidden, () => {
      api.getRecent(stop.signal).then(setReports, () => {
        if (!stop.signal.aborted) setFailed(true);
      });
    });
    document.addEventListener("visibilitychange", wake);
    return () => {
      stop.abort();
      document.removeEventListener("visibilitychange", wake);
    };
  }, []);
  if (failed) return <p className="sub" role="status">Recent reports couldn’t load. Reload to try again.</p>;
  if (!reports?.length) return null;
  return (
    <section className="card pad recent" aria-labelledby="recent">
      <h2 id="recent">Recent reports</h2>
      <ul>
        {reports.map(({ id, name, category, created_at }) => (
          <li key={id} className="spread">
            <a href={`?run=${encodeURIComponent(id)}`}>{name} · {ABOUT[category].title}</a>
            <time className="sub" dateTime={created_at}>{reportDate.format(new Date(created_at))}</time>
          </li>
        ))}
      </ul>
    </section>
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
