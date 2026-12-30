// Whether what is on the page may still be seen. No React and no browser here, so tests can move the
// clock. The page's own server says which sign-in it is about (`mark`, in gate.ts), and the API
// whether that sign-in is still good. Everything private waits for both, and is dropped with them.

const RENEW_MS = 30_000;
const LASTS_MS = 45_000; // from when a check began, however long its answer took
const IDLE_MS = 5 * 60_000;
const SPARE_MS = 5_000; // before a token ends, when the browser should have the next one

/** What GET /api/session said. `lasts` is how long the token had left, by the server's own clock. */
export type Checked = { mark: string | null; lasts: number };

export type Why =
  | "hidden" // or closed, or another page is shown in its place
  | "back" // Back, Forward or a restored tab leads to something private
  | "idle"
  | "unchecked"
  | "typing" // with an input method, before the check said yes
  | "capacity"
  | "signed out"
  | "not a member"
  | "changed";

export type View =
  /** `first`: only of the first words on a page that was empty. Their box can stay, without the words. */
  | { state: "checking"; first?: true }
  | { state: "open" }
  /** `at` is when to try again, if known. */
  | { state: "paused"; why: Why; at?: number };

export type Env = {
  check(mark: string | undefined, signal: AbortSignal): Promise<Checked>;
  /** Reads what is on the page again, so that it is shown only to its owner. */
  owned(signal: AbortSignal): Promise<unknown>;
  /** What is on the page now. A draft is theirs too. */
  shows(): "nothing" | "draft" | "results";
  /** Drops all that was kept for a sign-in, also in storage, except for `mark`. */
  forget(mark?: string): void;
  tell(message: Message): void;
  now(): number;
};

/** Between the tabs of one browser. A made-up one can only make a tab forget. */
export type Message = { mark: string } | { over: string };

/** Runs one call to the API. When the page is paused before its answer is there, that answer is never
 *  kept: `again` sends it once more after Resume, for what changes nothing, and `stop` fails. Only
 *  `finish` waits for it and hands it over after Resume, so it must hold no more than an id. Neither
 *  of the last two is sent at all when the page was paused before that. */
export type Guard = <T>(
  work: (mark: string | undefined, signal: AbortSignal) => Promise<T>,
  about: { signal?: AbortSignal; onPause: "again" | "stop" | "finish" },
) => Promise<T>;

/** What this tab kept for any other sign-in, and from before it was said for which one. */
export function clearTab(storage: Storage, mark?: string) {
  for (const key of Object.keys(storage)) {
    const [kind, owner] = key.split(":");
    if (["scenario", "chart"].includes(kind) && (!mark || owner !== mark)) storage.removeItem(key);
  }
}

/** The only refusal that says both that nothing can answer and when to ask again is that of a service
 *  which is being started. */
export const STARTING = "Stack Finder is starting";
export const isStarting = (why: Why, at?: number) => why === "capacity" && at !== undefined;

type Lease = { began: number; ends: number };

const CUT_OFF = "Viewing was paused before that was done.";
const LOST: Record<number, Why> = { 401: "signed out", 403: "not a member", 412: "changed" };

export function createSession(env: Env) {
  let view: View = { state: "checking" };
  let mark: string | undefined;
  let lease: Lease | undefined;
  let mayAsk = false; // open, or checked and only waiting for `owned`
  let generation = 0; // one for each sign-in that this page was about
  let touched = env.now();
  let renewing: Promise<void> | undefined;
  let opening = false;
  let waitsFrom: number | undefined; // since when it is `checking`
  let wasEmpty = false; // at the last look, so nobody checked it
  let cut = new AbortController(); // what a pause ends
  let end = new AbortController(); // what only a loss ends
  const listeners = new Set<() => void>();

  function set(next: View) {
    view = next;
    listeners.forEach((l) => l());
  }

  // A clock that was set back would make it last for longer.
  const isLate = (from: number) => env.now() < from || env.now() - from >= LASTS_MS;
  const isOver = () => !lease || isLate(lease.began) || env.now() >= lease.ends;
  const renewsAt = ({ began, ends }: Lease) => Math.min(began + RENEW_MS, Math.max(began + SPARE_MS, ends - SPARE_MS));
  const isFresh = () => !isOver() && env.now() < renewsAt(lease!);

  function pause(why: Why, at?: number) {
    if (view.state === "paused") return; // the first reason stays
    mayAsk = false;
    lease = undefined;
    cut.abort();
    cut = new AbortController();
    set({ state: "paused", why, at });
  }

  /** Another person, another sign-in, or none. Nothing of the last one may stay. */
  function lose(why: Why, told = false) {
    const last = mark;
    generation += 1;
    mark = undefined;
    end.abort();
    end = new AbortController();
    env.forget();
    if (last && !told) env.tell({ over: last });
    view = { state: "checking" }; // so that this reason is the one that is shown
    pause(why);
  }

  /** A token that only ran out is no sign-out: the browser may get the next one. It hides, and keeps. */
  function lost(error: unknown): Why | undefined {
    const { status = 0, over } = error as { status?: number; over?: string };
    return over && (!mark || over === mark) ? undefined : LOST[status];
  }

  function failed(error: unknown) {
    const { capacity, at } = error as { capacity?: boolean; at?: number };
    const why = lost(error);
    if (why) lose(why);
    else pause(capacity ? "capacity" : "unchecked", at);
  }

  async function check(signal: AbortSignal) {
    const mine = generation;
    const began = env.now();
    const said = await env.check(mark, signal);
    tick(); // the last one can have ended while this waited, and a new one does not make up for that
    if (signal.aborted || mine !== generation) throw new Error("no longer asked");
    if (!said.mark || !(said.lasts > 0)) throw new Error("it did not say which sign-in, or that is over");
    if (mark && said.mark !== mark) throw Object.assign(new Error(), { status: 412 });
    if (!mark) {
      mark = said.mark;
      env.forget(mark);
      env.tell({ mark });
    }
    lease = { began, ends: began + said.lasts };
    if (isOver()) throw new Error("the answer took too long");
  }

  /** One at a time. A failure hides everything at once, and nothing is tried again by itself. */
  function renew(): Promise<void> {
    const { signal } = cut;
    renewing ??= check(signal)
      .catch((error) => {
        if (!signal.aborted) failed(error);
      })
      .finally(() => (renewing = undefined));
    return renewing;
  }

  async function open() {
    if (opening || view.state === "open") return;
    opening = true;
    touched = waitsFrom = env.now();
    set({ state: "checking" });
    const { signal } = cut;
    signal.addEventListener("abort", () => (opening = false), { once: true });
    try {
      await check(signal);
      mayAsk = true;
      await env.owned(signal);
      if (signal.aborted) return;
      opening = false;
      set({ state: "open" });
      tick();
    } catch (error) {
      if (!signal.aborted) failed(error);
    }
  }

  /** Nobody checked the page while it was empty. So its first words are hidden until a check says yes. */
  async function uncover() {
    const { signal } = cut;
    waitsFrom = env.now();
    set({ state: "checking", first: true });
    await renew();
    if (signal.aborted) return;
    if (isOver()) pause("unchecked");
    else set({ state: "open" });
  }

  /** All that a look at the clock can end or begin. After a sleep anything can be the first to run, so
   *  each call and each answer comes here too, before it goes on. */
  function tick() {
    // No answer came for as long as a good one would have lasted. Resume can ask again.
    if (view.state === "checking" && waitsFrom !== undefined && isLate(waitsFrom)) pause("unchecked");
    if (view.state !== "open") return;
    const shown = env.shows();
    const isFirst = wasEmpty && shown === "draft";
    wasEmpty = shown === "nothing";
    if (wasEmpty) return;
    if (env.now() - touched >= IDLE_MS || env.now() < touched) return pause("idle");
    if (isFirst && isOver()) void uncover();
    else if (isOver()) pause("unchecked");
    else if (!isFresh()) void renew();
  }

  /** Until this sign-in may ask again, or be shown an answer. Never for one that is over. */
  async function allowed(mine: number, signal?: AbortSignal) {
    do await soon(mine, signal);
    while (!mayAsk); // it can be hidden in the moment between the two
  }

  function stillWanted(mine: number, signal?: AbortSignal) {
    if (signal?.aborted || mine !== generation) throw new DOMException("No longer wanted", "AbortError");
  }

  async function soon(mine: number, signal?: AbortSignal) {
    for (;;) {
      stillWanted(mine, signal);
      tick();
      if (mayAsk && isFresh()) return;
      if (mayAsk) await renew();
      else
        await new Promise<void>((done) => {
          const go = () => (listeners.delete(go), signal?.removeEventListener("abort", go), done());
          listeners.add(go);
          signal?.addEventListener("abort", go, { once: true });
        });
    }
  }

  const guard: Guard = async (work, { signal, onPause }) => {
    const mine = generation;
    for (;;) {
      const before = mayAsk ? cut.signal : AbortSignal.abort();
      await allowed(mine, signal);
      if (onPause !== "again" && before.aborted) throw Object.assign(new Error(CUT_OFF), { unsent: true });
      const over = cut.signal;
      /** An answer and a failure alike can be the first to run after a sleep. */
      const settled = async () => {
        tick();
        if (onPause === "finish") await allowed(mine, signal);
        else if (!over.aborted && !isFresh()) await renew();
        stillWanted(mine, signal);
      };
      const ends = [end.signal, ...(signal ? [signal] : []), ...(onPause === "finish" ? [] : [over])];
      try {
        const found = await work(mark, AbortSignal.any(ends));
        await settled();
        if (onPause === "finish" || !over.aborted) return found;
      } catch (error) {
        stillWanted(mine, signal);
        // A refusal of any call tells as much as one of a check.
        const { status = 0, capacity } = error as { status?: number; capacity?: boolean };
        if (LOST[status] || capacity) failed(error);
        await settled();
        if (onPause === "finish" || !over.aborted) throw error;
      }
      if (onPause === "stop") throw new Error(CUT_OFF);
    }
  };

  return {
    get: () => view,
    /** Which sign-in to keep things for in this tab. */
    mark: () => mark,
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => void listeners.delete(listener);
    },
    guard,
    /** When the page is opened, when the person presses Resume, and while the service starts (retryStart). */
    open,
    /** Before a sign-out that the person asked for: hides and forgets all, also in their other tabs. */
    leave: () => lose("signed out"),
    /** Hides what is theirs, if there is any, or is about to be. */
    hide(why: Why, isTheirs = env.shows() !== "nothing") {
      if (isTheirs) pause(why);
    },
    /** Before each frame, when `due` says so and when anything on the page changes. */
    tick,
    /** In how many ms `tick` has something to do. Never on a page that is paused or empty. */
    due(): number | undefined {
      if (view.state === "checking" && waitsFrom !== undefined) return waitsFrom + LASTS_MS - env.now();
      if (view.state !== "open" || !lease || env.shows() === "nothing") return undefined;
      const next = renewing ? Infinity : renewsAt(lease);
      return Math.min(touched + IDLE_MS, lease.began + LASTS_MS, lease.ends, next) - env.now();
    },
    isWatched: () => view.state === "open" && env.shows() !== "nothing",
    /** A press, a key or a scroll by hand. Not a timer, an answer or a script. */
    touch() {
      tick(); // or the first key after a night would come before the look at the clock
      touched = env.now();
    },
    heard(message: Message) {
      if (!mark) return;
      if ("over" in message ? message.over === mark : message.mark !== mark) lose("changed", true);
    },
  };
}
