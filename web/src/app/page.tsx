"use client";

import { useState, type FormEvent } from "react";
import { ApiError, createProject, getReport, type ProjectSource, type Report } from "@/api";
import { ReportView } from "@/components/report-view";

function toSource(text: string): ProjectSource {
  if (!/^https?:\/\/\S+$/i.test(text)) return { kind: "description", text };
  const github = /^https?:\/\/(www\.)?github\.com\//i.test(text);
  return { kind: github ? "github" : "site", text };
}

export default function Home() {
  const [report, setReport] = useState<Report>();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState<"project" | "sample">();
  const [message, setMessage] = useState("");

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!text.trim()) return setMessage("Paste a link or describe your project first.");
    setBusy("project");
    setMessage("");
    try {
      const project = await createProject(toSource(text.trim()));
      setMessage(`Read ${project.name}. Comparing tools for it is not ready yet.`);
    } catch (error) {
      const notBuilt = error instanceof ApiError && error.status === 501;
      setMessage(
        notBuilt
          ? "Reading your own project is not ready yet. You can open the sample to see how it works."
          : `That project could not be read. ${(error as Error).message}`,
      );
    }
    setBusy(undefined);
  }

  async function openSample() {
    setBusy("sample");
    setMessage("");
    try {
      setReport(await getReport("sample"));
    } catch (error) {
      setMessage(`The sample did not open. ${(error as Error).message}`);
    }
    setBusy(undefined);
  }

  return (
    <main>
      <header className="start">
        <p className="brand">Stack Finder</p>
        <h1>Find the right tool and plan for your project</h1>
        <form onSubmit={submit}>
          <label htmlFor="project">GitHub link, live site or a short description</label>
          <div className="start-row">
            <textarea
              id="project"
              rows={1}
              maxLength={20000}
              value={text}
              onChange={(e) => setText(e.target.value)}
              placeholder="https://github.com/you/your-project"
            />
            <button className="primary" disabled={!!busy}>
              {busy === "project" ? "Reading" : "Read project"}
            </button>
            <button type="button" onClick={openSample} disabled={!!busy || !!report}>
              {busy === "sample" ? "Opening" : report ? "Sample is open" : "Open the sample"}
            </button>
          </div>
        </form>
        <p role="status" className="message">
          {message}
        </p>
      </header>
      {report && <ReportView key={report.id} report={report} />}
    </main>
  );
}
