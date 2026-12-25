"use client";

import { useEffect, useState, useSyncExternalStore } from "react";
import * as api from "@/api";
import { ProgressView } from "@/components/progress";
import { ReportView } from "@/components/report-view";
import { SetupView } from "@/components/setup";
import { Icon } from "@/components/ui";
import { createFlow, sizesFor, toSource, type Flow } from "@/flow";

const KINDS = { github: "GitHub link", site: "Live site", description: "Description" };
const START: Flow = { step: "start" };

function toggleTheme() {
  const root = document.documentElement;
  const dark = root.dataset.theme
    ? root.dataset.theme === "dark"
    : matchMedia("(prefers-color-scheme: dark)").matches;
  root.dataset.theme = dark ? "light" : "dark";
}

export default function Home() {
  const [control] = useState(() => createFlow(api));
  const flow = useSyncExternalStore(control.subscribe, control.get, () => START);
  const [text, setText] = useState("");

  // The run's id is in the address, so a reload in the middle of a run finds it again.
  useEffect(() => {
    const id = new URLSearchParams(location.search).get("run");
    if (id) control.resume(id);
    return () => control.reset();
  }, [control]);
  const runId =
    flow.step === "running" ? flow.runId : flow.step === "report" && flow.report.id !== "demo" ? flow.report.id : null;
  useEffect(() => {
    if (flow === START || (flow.step === "start" && !flow.error)) return;
    history.replaceState(null, "", runId ? `?run=${encodeURIComponent(runId)}` : location.pathname);
  }, [flow, runId]);

  function startAgain() {
    history.replaceState(null, "", location.pathname);
    control.reset();
  }

  const reading = flow.step === "reading" ? flow.what : null;
  const busy = !!reading || (flow.step === "setup" && flow.starting);
  return (
    <>
      <header className="top">
        <div className="frame">
          <p className="brand">
            <svg viewBox="0 0 32 32" aria-hidden="true">
              <path d="M16 3 30 10 16 17 2 10Z" />
              <path d="m2 16 14 7 14-7M2 22l14 7 14-7" />
            </svg>
            Stack Finder
          </p>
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
                maxLength={20000}
                autoComplete="off"
                spellCheck={false}
                value={text}
                onChange={(e) => setText(e.target.value)}
                placeholder="GitHub link, live site or a short description"
              />
              {text.trim() && <span className="badge">{KINDS[toSource(text).kind]}</span>}
            </span>
            <button className="primary" disabled={busy}>
              {reading === "project" ? "Reading" : "Read project"}
            </button>
          </form>
          <button type="button" onClick={control.openDemo} disabled={busy}>
            {reading === "demo" ? "Opening" : "Open the demo"}
          </button>
          <button type="button" className="ghost" onClick={toggleTheme} aria-label="Switch between light and dark">
            <Icon name="theme" />
          </button>
        </div>
      </header>
      <main className="frame">
        {flow.step === "start" && flow.error && <p role="alert" className="change bad">{flow.error}</p>}
        {reading && (
          <p role="status" className="card pad reading">
            {reading === "demo"
              ? "Opening the demo, a recorded run of a real project"
              : "Reading your project. We only read a few files, and never run any code."}
          </p>
        )}
        {flow.step === "start" && <Welcome />}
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
            onReset={startAgain}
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

function Welcome() {
  return (
    <section className="card welcome">
      <h1>Find the right tool and plan for your project</h1>
      <p>
        We compare databases, app hosting, servers, login services, payment services, email services and AI
        models, and show the proof for every price and limit.
      </p>
      <ol>
        <li>
          <strong>Paste your project</strong>
          <span>A public GitHub link, a live site or a few words about it.</span>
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
      <p className="sub">Just looking? Open the demo. It is a recorded run of a real project.</p>
    </section>
  );
}
