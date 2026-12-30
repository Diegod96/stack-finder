"use client";

import Image from "next/image";
import { useEffect, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import { isStarting, onStarting, STARTING, type CellStatus, type Product, type Project } from "@/api";
import { day, parseNumber, STATUSES, webLink } from "@/facts";

const PATHS = {
  check: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18ZM8.5 12.2l2.4 2.4 4.8-5",
  no: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18ZM9 9l6 6M15 9l-6 6",
  help: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18ZM9.6 9.4a2.5 2.5 0 1 1 3.4 2.5c-.7.3-1 .8-1 1.6M12 16.6v.1",
  split: "M12 4 3 20h18ZM12 10v4M12 17v.1",
  broken: "M14 3H6v9l3 2 3-2 3 2 3-2V7ZM6 17v4h12v-4",
  clock: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18ZM12 7v5l3.5 2",
  code: "M8.5 7l-5 5 5 5M15.5 7l5 5-5 5",
  guess: "M4 13.5c2-4 4.5-4 8-1.5s6 2.5 8-1.5",
  pen: "M4 20l1-4.5L16 4.5 19.5 8l-11 11Z",
  site: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18ZM3 12h18M12 3c5 5 5 13 0 18M12 3c-5 5-5 13 0 18",
  bulb: "M9 18h6M10 21h4M9 15c0-2-4-3-4-7a7 7 0 0 1 14 0c0 4-4 5-4 7Z",
  bars: "M4 20h16M6 20v-7h4v7M14 20V6h4v14",
  swap: "M7 4 3.5 7.5 7 11M4 7.5h11a5 5 0 0 1 0 10H9",
  coin: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18ZM14.5 9.2C14 8.5 13 8 12 8c-1.5 0-2.5.8-2.5 2s1 1.7 2.5 2 2.5.8 2.5 2-1 2-2.5 2c-1 0-2-.5-2.5-1.2M12 6.5v11",
  save: "M12 4v11M7.5 11l4.5 4.5 4.5-4.5M5 20h14",
  close: "M6 6l12 12M18 6 6 18",
  arrow: "M5 12h14M13 6l6 6-6 6",
  down: "M6 9l6 6 6-6",
  next: "M9 6l6 6-6 6",
  link: "M10 13a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-1.5 1.5M14 11a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l1.5-1.5",
  theme: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18ZM12 3v18M12 8l6.5-.5M12 12h9M12 16l6.5.5",
};
export type IconName = keyof typeof PATHS;

export function Icon({ name }: { name: IconName }) {
  return (
    <svg className="icon" viewBox="0 0 24 24" aria-hidden="true">
      <path d={PATHS[name]} />
    </svg>
  );
}

/** Opens in a new tab. Anything that is not a web link stays plain text. */
export function Out(props: { href: string; className?: string; children: ReactNode }) {
  const safe = webLink(props.href);
  if (!safe) return <span className={props.className}>{props.children}</span>;
  return (
    <a href={safe} className={props.className} target="_blank" rel="noopener noreferrer">
      {props.children}
      <span className="sr"> (opens in a new tab)</span>
    </a>
  );
}

const FACT_ICONS: Record<CellStatus, IconName> = {
  verified: "check",
  unknown: "help",
  conflict: "split",
  failed: "broken",
};

/** Always an icon and a word, never color alone. */
export function Status({ status, children }: { status: CellStatus; children?: ReactNode }) {
  return (
    <span className={`status ${status}`}>
      <Icon name={FACT_ICONS[status]} />
      {STATUSES[status]}
      {children}
    </span>
  );
}

/** The official logo on a light tile, so dark marks stay readable in dark mode. With no logo, or
 *  one that does not load, a letter takes its place. The tool's name is always written next to it. */
export function Logo({ product, large }: { product: Product; large?: boolean }) {
  const [broken, setBroken] = useState<string>();
  const src = product.logo_url;
  const size = large ? " large" : "";
  const key = `${product.id} ${src}`;
  if (src && key !== broken) {
    return (
      <span className={`logo${size}`} aria-hidden="true">
        <Image src={src} alt="" width={36} height={36} unoptimized onError={() => setBroken(key)} />
      </span>
    );
  }
  const tone = [...product.id].reduce((sum, c) => sum + c.charCodeAt(0), 0) % 5;
  return (
    <span className={`logo letter tone-${tone}${size}`} aria-hidden="true">
      {product.name[0].toUpperCase()}
    </span>
  );
}

export function Choice<T extends string>(props: {
  legend: string;
  name: string;
  options: { value: T; label: string }[];
  /** Null when none of the options is set. */
  value: T | null;
  small?: boolean;
  onChange: (value: T) => void;
}) {
  return (
    <fieldset className={props.small ? "choice small" : "choice"}>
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
  before?: string;
  after?: string;
  label?: string;
  max?: number;
  placeholder?: string;
  describedBy?: string;
  onCommit: (value: number) => void;
  /** Given by a box that says what is wrong in its own line, so that nothing moves. */
  onProblem?: (text: string) => void;
}) {
  const [draft, setDraft] = useState<string>();
  const [problem, setProblem] = useState<{ text: string; at: number | null }>();
  // The message goes away once the value changes, for example after a reset.
  const error = problem?.at === props.value ? problem.text : "";
  const { onProblem } = props;
  useEffect(() => onProblem?.(error), [error, onProblem]);

  function commit() {
    if (draft === undefined) return;
    const value = parseNumber(draft);
    // A refused number goes back to the one in use, so the page never shows a number it ignores.
    setDraft(undefined);
    setProblem(undefined);
    if (draft.trim() === "" && props.value === null) return;
    if (value === null || value > (props.max ?? Infinity)) {
      const allowed = props.max ? `Use a number from 0 to ${props.max}` : "Use a number, 0 or more";
      return setProblem({ text: `Not changed. ${allowed}`, at: props.value });
    }
    // Sent even when it is the same number: typing it in makes an estimate exact.
    props.onCommit(value);
  }

  return (
    <span className="number">
      <span className="field">
        {props.before && <span aria-hidden="true">{props.before}</span>}
        <input
          id={props.id}
          aria-label={props.label}
          inputMode="decimal"
          autoComplete="off"
          value={draft ?? props.value ?? ""}
          placeholder={props.placeholder}
          aria-invalid={!!error}
          aria-describedby={[props.describedBy, error && !onProblem && `${props.id}-error`].filter(Boolean).join(" ") || undefined}
          onChange={(e) => setDraft(e.target.value)}
          onBlur={commit}
          onKeyDown={(e) => e.key === "Enter" && commit()}
        />
        {props.after && <span>{props.after}</span>}
      </span>
      {error && !onProblem && (
        <span id={`${props.id}-error`} role="alert" className="error">
          {error}
        </span>
      )}
    </span>
  );
}

export function ProjectLine({ project }: { project: Project }) {
  return (
    <p className="sub">
      {project.summary}
      {/[.!?…]\s*$/.test(project.summary) ? " " : ". "}
      Read {day(project.read_at)}
      {project.commit && ` at commit ${project.commit.slice(0, 7)}`}.
      {project.source.kind !== "description" && (
        <>
          {" "}
          <Out href={project.source.text}>Open the project</Out>
        </>
      )}
    </p>
  );
}

const NARROW = "(max-width: 680px)";
function watchNarrow(changed: () => void) {
  const query = matchMedia(NARROW);
  query.addEventListener("change", changed);
  return () => query.removeEventListener("change", changed);
}
/** A phone's width, as in globals.css. */
export function useNarrow(): boolean {
  return useSyncExternalStore(watchNarrow, () => matchMedia(NARROW).matches, () => false);
}

/** For the heading of a view, so that a new view starts at the top and is read out. */
export function useHeading() {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    heading.current?.focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }, []);
  return heading;
}

function toggleTheme() {
  const root = document.documentElement;
  const dark = root.dataset.theme
    ? root.dataset.theme === "dark"
    : matchMedia("(prefers-color-scheme: dark)").matches;
  root.dataset.theme = dark ? "light" : "dark";
  try {
    localStorage.setItem("theme", root.dataset.theme);
  } catch {
    // Storage is disabled, so it lasts until the page is loaded again.
  }
}

/** What to say in place of what is waited for, while the service is starting. */
export const useStarting = () => useSyncExternalStore(onStarting, isStarting, () => false) ? STARTING : undefined;

export function Top({ children, onHome, locked }: { children?: ReactNode; onHome?: () => void; locked?: boolean }) {
  return (
    <header className="top">
      <div className="frame">
        <button type="button" className="brand" onClick={onHome} disabled={locked} aria-label="Stack Finder home">
          <svg viewBox="0 0 32 32" aria-hidden="true">
            <path d="M16 3 30 10 16 17 2 10Z" />
            <path d="m2 16 14 7 14-7M2 22l14 7 14-7" />
          </svg>
          Stack Finder
        </button>
        {children}
        <button type="button" className="ghost theme" onClick={toggleTheme} aria-label="Switch between light and dark">
          <Icon name="theme" />
        </button>
      </div>
    </header>
  );
}
