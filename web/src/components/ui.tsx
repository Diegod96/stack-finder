"use client";

import { useState, type ReactNode } from "react";
import type { CellStatus } from "@/api";
import { webLink } from "@/facts";

/** Opens in a new tab. Anything that is not a web link stays plain text. */
export function Out({ href, children }: { href: string; children: ReactNode }) {
  const safe = webLink(href);
  if (!safe) return <span>{children}</span>;
  return (
    <a href={safe} target="_blank" rel="noopener noreferrer">
      {children}
      <span className="sr"> (opens in a new tab)</span>
    </a>
  );
}

const MARKS: Record<CellStatus, string> = {
  verified: "❝",
  unknown: "?",
  conflict: "≠",
  failed: "!",
};

export function Mark({ status }: { status: CellStatus }) {
  return (
    <span className={`mark ${status}`} aria-hidden="true">
      {MARKS[status]}
    </span>
  );
}

export function Choice<T extends string>(props: {
  legend: string;
  name: string;
  options: { value: T; label: string }[];
  value: T;
  onChange: (value: T) => void;
}) {
  return (
    <fieldset className="choice">
      <legend className="sr">{props.legend}</legend>
      {props.options.map((o) => (
        <label key={o.value}>
          <input
            type="radio"
            name={props.name}
            checked={o.value === props.value}
            onChange={() => props.onChange(o.value)}
          />
          <span>{o.label}</span>
        </label>
      ))}
    </fieldset>
  );
}

/** Sends the number when the person leaves the box or presses Enter. */
export function NumberBox(props: {
  id: string;
  value: number | null;
  max?: number;
  placeholder?: string;
  describedBy?: string;
  onCommit: (value: number) => void;
}) {
  const [draft, setDraft] = useState<string>();
  const [problem, setProblem] = useState<{ text: string; at: number | null }>();
  // The message goes away once the value changes, for example after a reset.
  const error = problem?.at === props.value ? problem.text : "";

  function commit() {
    if (draft === undefined) return;
    const value = Number(draft);
    // A refused number goes back to the one in use, so the page never shows a number it ignores.
    setDraft(undefined);
    setProblem(undefined);
    if (draft.trim() === "" && props.value === null) return;
    if (draft.trim() === "" || !Number.isFinite(value) || value < 0 || value > (props.max ?? Infinity)) {
      const allowed = props.max ? `Use a number from 0 to ${props.max}` : "Use a number, 0 or more";
      return setProblem({ text: `Not changed. ${allowed}`, at: props.value });
    }
    // Sent even when it is the same number: typing it in makes an estimate exact.
    props.onCommit(value);
  }

  return (
    <>
      <input
        id={props.id}
        className="number"
        inputMode="decimal"
        autoComplete="off"
        value={draft ?? props.value ?? ""}
        placeholder={props.placeholder}
        aria-describedby={[props.describedBy, error && `${props.id}-error`].filter(Boolean).join(" ") || undefined}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => e.key === "Enter" && commit()}
      />
      {error && (
        <span id={`${props.id}-error`} role="alert" className="error">
          {error}
        </span>
      )}
    </>
  );
}
