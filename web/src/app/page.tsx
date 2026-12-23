"use client";

import { useEffect, useState } from "react";
import { getReport, type Report } from "@/api";

// Placeholder. Worker E builds the real page.
export default function Home() {
  const [report, setReport] = useState<Report>();
  const [error, setError] = useState<string>();
  useEffect(() => {
    getReport("sample").then(setReport, (e: Error) => setError(e.message));
  }, []);
  return (
    <main>
      <h1>Stack Finder</h1>
      <p>{error ?? report?.decision.summary ?? "Loading"}</p>
    </main>
  );
}
