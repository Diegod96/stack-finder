"use client";

import { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore, type ComponentProps, type ReactNode } from "react";
import { flushSync } from "react-dom";
import * as api from "@/api";
import { ProgressView } from "@/components/progress";
import { ReportView } from "@/components/report-view";
import { SetupView } from "@/components/setup";
import { Icon, Top, useHeading, useNarrow } from "@/components/ui";
import { ABOUT } from "@/categories";
import { freshToken, hasSession, loadClerk, onClerk } from "@/clerk";
import { busy, createFlow, dots, edited, retryStart, sizesFor, toSource, type Flow } from "@/flow";
import { clearTab, createSession, isStarting, STARTING, type View, type Why } from "@/session";
import { signOut } from "@/signin";

const KINDS = { github: "GitHub link", site: "Live site", description: "Description" };
const READING = {
  github: "Reading public project files…",
  site: "Reading site metadata…",
  description: "Reading your description…",
};

/** The heading and the button, where it is more than a pause. */
const STOPPED: Partial<Record<Why, string>> = {
  "signed out": "You are signed out",
  changed: "The sign-in changed",
  "not a member": "You don’t have access",
  capacity: "Stack Finder is busy",
};

const PAUSED: Record<Why, string> = {
  hidden: "This page was in the background.",
  back: "This page was opened from your history.",
  idle: "Nothing was pressed or scrolled for five minutes.",
  unchecked: "Your access could not be checked.",
  typing: "Your access was not checked for a while, and text from this kind of keyboard cannot be hidden while you type it. Your text is kept.",
  capacity: "",
  "signed out": "Everything from that sign-in was cleared from this tab.",
  "not a member": "This sign-in has no access. Everything from it was cleared from this tab.",
  changed: "Everything from the last one was cleared from this tab.",
};

// To the other tabs of this browser. Next also loads this file on its server, where there are none.
const tabs = typeof window === "undefined" ? null : new BroadcastChannel("stack-finder");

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
function titleOf(flow: Flow | null, view: View | null) {
  const open = view?.state === "open" ? flow : null;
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
  const [session] = useState(() =>
    createSession({
      async check(mark, signal) {
        await freshToken();
        return api.checkSession(mark, signal);
      },
      owned: control.readAgain,
      shows: control.shows,
      forget(mark) {
        try {
          clearTab(sessionStorage, mark);
        } catch {
          // Tab storage is disabled, so there is nothing in it.
        }
        if (mark) return;
        history.replaceState(null, "", location.pathname);
        control.forget();
      },
      tell: (message) => tabs?.postMessage(message),
      now: Date.now,
    }),
  );
  const view = useSyncExternalStore<View | null>(session.subscribe, session.get, () => null);
  const signedIn = useSyncExternalStore(onClerk, hasSession, () => false);
  const [retry] = useState(() => retryStart(session, () => !document.hidden));
  const [leaving, setLeaving] = useState<"now" | "failed">();
  const onSignOut = signedIn
    ? () => {
        setLeaving("now");
        signOut(() => flushSync(session.leave), loadClerk, () => location.replace("/sign-in")).catch(() =>
          setLeaving("failed"),
        );
      }
    : undefined;

  // Only saved run IDs and the public demo go into history. Back and Forward never start research.
  useEffect(() => {
    api.guardWith(session.guard); // first of all, as this already asks for the run in the address
    function restore(event?: PopStateEvent) {
      const current = control.get();
      if (currentRoute() === route(current)) return;
      if (current.step === "setup" && current.starting) {
        history.pushState(null, "", location.pathname);
        return;
      }
      const target = currentRoute();
      // First of all, also from an empty page, so that nothing below is seen or asked for before Resume.
      if (event && (target || control.keeps())) flushSync(() => session.hide("back", true));
      // After a sign-out the address can still name a run of the last person. That leaves no link.
      if (current.step === "running" && busy(current) && session.mark()) control.leave(route(current));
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
  }, [control, session]);

  // After the one above, so that it is known whether the address leads to something private.
  useEffect(() => {
    // At once, before the browser keeps a picture or a copy of the page.
    const hide = () => flushSync(() => session.hide("hidden"));
    let begun = false;
    function seen() {
      if (document.hidden) return begun && hide();
      if (begun) return;
      begun = true; // not before it is looked at, also when it was opened in the background
      const [opened] = performance.getEntriesByType("navigation") as PerformanceNavigationTiming[];
      if (opened?.type === "back_forward") session.hide("back"); // a restored tab too
      if (session.get().state === "checking") void session.open();
    }
    const touched = (event: Event) => event.isTrusted && session.touch();
    const heard = (event: MessageEvent) => session.heard(event.data);
    const byHand = ["pointerdown", "keydown", "wheel", "touchstart"];
    // A computer that wakes up paints what it had. Looking at the clock before each frame is the only
    // way to be first, but frames can stop. So a timer does it too, at the moment it is due. That one
    // can stand still in a sleep, so it never waits for more than a second.
    let frame = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;
    function look() {
      session.tick();
      frame = session.isWatched() ? requestAnimationFrame(look) : 0;
    }
    function now() {
      if (frame) session.tick();
      else look();
      clearTimeout(timer);
      const due = session.due();
      if (due !== undefined) timer = setTimeout(now, Math.max(1, Math.min(due, 1000)));
    }
    // At once, so that the first words on a page that was empty for long are not painted unchecked,
    // and the clock is looked at for as long as there is something to hide.
    const changes = control.subscribe(now);
    const views = session.subscribe(now);
    document.addEventListener("visibilitychange", seen);
    window.addEventListener("pagehide", hide);
    tabs?.addEventListener("message", heard);
    byHand.forEach((name) => window.addEventListener(name, touched, { capture: true, passive: true }));

    seen();
    return () => {
      session.hide("hidden");
      changes();
      views();
      clearTimeout(timer);
      cancelAnimationFrame(frame);
      document.removeEventListener("visibilitychange", seen);
      window.removeEventListener("pagehide", hide);
      tabs?.removeEventListener("message", heard);
      byHand.forEach((name) => window.removeEventListener(name, touched, { capture: true }));
    };
  }, [control, session]);

  useEffect(() => {
    const views = session.subscribe(retry.look);
    document.addEventListener("visibilitychange", retry.look);
    retry.look();
    return () => {
      views();
      document.removeEventListener("visibilitychange", retry.look);
      retry.stop();
    };
  }, [session, retry]);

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

  const title = titleOf(flow, view);
  useEffect(() => {
    document.title = title;
  }, [title]);
  const narrow = useNarrow();
  const hint = narrow ? "Link or description" : "GitHub link, live site or a short description";

  // The first words wait for a check. Their box stays, so that whoever types can type on.
  const isHidden = view?.state === "checking" && !!view.first && flow?.step === "start" && !flow.error && !previousRun;
  if (!flow || !view || (view.state === "checking" && !isHidden)) {
    // The header as it is coming, with nothing in it. Nothing of anyone is in the page.
    return (
      <>
        <Top onSignOut={onSignOut}>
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
  if (view.state === "paused")
    return (
      <Paused view={view} trying={retry.trying()} leaving={leaving} onResume={session.open} onSignOut={onSignOut} />
    );
  const reading = flow.step === "reading" ? flow.what : null;
  const locked = busy(flow);
  // In the start card on the first step, and in the header on every other one.
  const form = (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        if (session.get().state === "open") control.readProject(text); // whatever sent it
      }}
    >
      <label className="sr" htmlFor="project">GitHub link, live site or a short description</label>
      <span className="ask">
        <Icon name="link" />
        <ProjectBox
          id="project"
          required
          autoFocus={flow.step === "start" && text !== ""} // it was hidden while someone typed
          disabled={locked}
          aria-invalid={flow.step === "start" && !!flow.error}
          aria-describedby={flow.step !== "start" ? undefined : flow.error ? "project-error project-use" : "project-use"}
          maxLength={20000}
          autoComplete="off"
          spellCheck={false}
          text={text}
          isHidden={isHidden}
          onText={(next, isComposing) => {
            control.write(next);
            // Dots in its place would break what an input method is still making.
            if (isComposing && session.get().state === "checking") session.hide("typing", true);
          }}
          placeholder={hint}
        />
        {isHidden ? (
          <span className="badge" role="status">Checking access</span>
        ) : (
          text.trim() && <span className="badge">{KINDS[toSource(text).kind]}</span>
        )}
      </span>
      <button
        className={flow.step === "start" ? "read primary" : "read"}
        disabled={locked || isHidden}
        aria-busy={reading === "project"}
      >
        {reading === "project" ? "Reading" : "Read project"}
      </button>
    </form>
  );
  return (
    <>
      <Top onSignOut={onSignOut}>
        {flow.step !== "start" && form}
        <button
          type="button"
          className={flow.step === "start" ? "demo" : undefined}
          onClick={control.openDemo}
          disabled={locked || isHidden}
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
            {reading === "demo"
              ? "Opening the demo, a recorded run of a real project"
              : READING[toSource(text).kind]}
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
            owner={session.mark() ?? ""}
            sizes={flow.setup && sizesFor(flow.setup)}
            onBack={flow.setup && control.back}
          />
        )}
      </main>
    </>
  );
}

/** Counted in letters, as a dot can be shorter than its letter. */
const selection = ({ value, selectionStart, selectionEnd }: HTMLInputElement) =>
  [selectionStart, selectionEnd].map((at) => [...value.slice(0, at ?? undefined)].length);

/** Holds only a dot for each letter while `isHidden`. It stays the same box, so typing goes on in it. */
function ProjectBox({ text, isHidden, onText, ...rest }: Omit<ComponentProps<"input">, "value" | "onChange"> & {
  text: string;
  isHidden: boolean;
  onText: (text: string, isComposing: boolean) => void;
}) {
  const box = useRef<HTMLInputElement>(null);
  const selected = useRef([0, 0]);
  const wasHidden = useRef(false);

  // React has no event of its own for this one. It comes before each edit, also one from a menu.
  useEffect(() => {
    const input = box.current;
    const before = () => input && (selected.current = selection(input));
    input?.addEventListener("beforeinput", before);
    return () => input?.removeEventListener("beforeinput", before);
  }, []);

  // The browser moves the caret to the end when dots take the place of words, or words that of dots.
  useLayoutEffect(() => {
    if ((isHidden || wasHidden.current) && document.activeElement === box.current) {
      const [start, end] = selected.current.map((at) => (isHidden ? at : [...text].slice(0, at).join("").length));
      box.current?.setSelectionRange(start, end);
    }
    wasHidden.current = isHidden;
  }, [isHidden, text]);

  return (
    <input
      {...rest}
      ref={box}
      value={isHidden ? dots(text) : text}
      onSelect={(e) => isHidden && (selected.current = selection(e.currentTarget))}
      // As in a password box: the dots are not the words, so moving them would lose those.
      onCut={(e) => isHidden && e.preventDefault()}
      onCopy={(e) => isHidden && e.preventDefault()}
      onDrop={(e) => isHidden && e.preventDefault()}
      onChange={({ currentTarget: input, nativeEvent }) => {
        const [from] = selected.current;
        selected.current = selection(input);
        const { value, selectionEnd } = input;
        const next = isHidden ? edited(text, value, selectionEnd ?? value.length, from) : value;
        onText(next, (nativeEvent as InputEvent).isComposing);
      }}
    />
  );
}

/** In place of everything, so that nothing private is left in the page. */
function Paused({ view, trying, leaving, onResume, onSignOut }: {
  view: Extract<View, { state: "paused" }>;
  /** Whether a service that is starting is still asked again by itself. */
  trying: boolean;
  leaving?: "now" | "failed";
  onResume: () => void;
  onSignOut?: () => void;
}) {
  const heading = useHeading();
  const { why, at } = view;
  const starting = isStarting(why, at);
  const stopped = starting ? STARTING : STOPPED[why];
  const button = stopped ? "Check again" : "Resume";
  const title = leaving === "now" ? "Signing out…" : leaving ? "Sign-out did not finish" : (stopped ?? "Viewing paused");
  return (
    <>
      <Top onSignOut={leaving ? undefined : onSignOut} />
      <main className="frame">
        <section className="card pad paused">
          <h1 ref={heading} tabIndex={-1} aria-describedby={leaving === "now" ? undefined : "paused"}>
            {title}
          </h1>
          {leaving === "failed" ? (
            <>
              <p id="paused">
                You may still be signed in. Check your connection, reload the page and sign out again.
              </p>
              <button type="button" className="primary" onClick={() => location.reload()}>Reload page</button>
            </>
          ) : (
            !leaving && (
              <>
                <p id="paused">
                  {PAUSED[why]}{" "}
                  {at && `${starting && trying ? "Trying again at" : "Try again after"} ${new Date(at).toLocaleTimeString([], {
                    hour: "numeric",
                    minute: "2-digit",
                    second: starting ? "2-digit" : undefined,
                  })}. `}
                  This checks your access first. It never starts research.
                </p>
                <button type="button" className="primary" onClick={onResume}>{button}</button>
                {why === "signed out" && <a href="/sign-in">Sign in</a>}
              </>
            )
          )}
        </section>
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
