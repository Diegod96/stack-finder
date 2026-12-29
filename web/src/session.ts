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
  | "capacity"
  | "signed out"
  | "not a member"
  | "changed";

export type View =
  | { state: "checking" }
  | { state: "open" }
  /** `at` is when to try again, if known. */
  | { state: "paused"; why: Why; at?: number };

export type Env = {
  check(mark: string | undefined, signal: AbortSignal): Promise<Checked>;
  /** Reads what is on the page again, so that it is shown only to its owner. */
  owned(signal: AbortSignal): Promise<unknown>;
  /** What is on the page now. A draft is theirs too, but it needs no check to be typed. */
  shows(): "nothing" | "draft" | "results";
  /** Drops all that was kept for a sign-in, also in storage, except for `mark`. */
  forget(mark?: string): void;
  tell(message: Message): void;
  now(): number;
};

/** Between the tabs of one browser. A made-up one can only make a tab forget. */
export type Message = { mark: string } | { over: string };

/** Runs one call to the API. `again`: it changes nothing, so it can be cut off and sent again. */
export type Guard = <T>(
  work: (mark: string | undefined, signal: AbortSignal) => Promise<T>,
  about: { signal?: AbortSignal; again: boolean },
) => Promise<T>;

/** What this tab kept for any other sign-in, and from before it was said for which one. */
export function clearTab(storage: Storage, mark?: string) {
  for (const key of Object.keys(storage)) {
    const [kind, owner] = key.split(":");
    if (["scenario", "chart"].includes(kind) && (!mark || owner !== mark)) storage.removeItem(key);
  }
}

const LOST: Record<number, Why> = { 401: "signed out", 403: "not a member", 412: "changed" };

export function createSession(env: Env) {
  let view: View = { state: "checking" };
  let mark: string | undefined;
  let lease: { began: number; ends: number } | undefined;
  let mayAsk = false; // open, or checked and only waiting for `owned`
  let generation = 0; // one for each sign-in that this page was about
  let touched = env.now();
  let renewing: Promise<void> | undefined;
  let opening = false;
  let cut = new AbortController(); // what a pause ends
  let end = new AbortController(); // what only a loss ends
  const listeners = new Set<() => void>();

  function set(next: View) {
    view = next;
    listeners.forEach((l) => l());
  }

  const age = () => (lease ? env.now() - lease.began : Infinity);
  // A clock that was set back would make it last for longer.
  const isOver = () => !lease || age() < 0 || age() >= LASTS_MS || env.now() >= lease.ends;
  const isEnding = () => age() >= SPARE_MS && env.now() >= lease!.ends - SPARE_MS;
  const isFresh = () => !isOver() && age() < RENEW_MS && !isEnding();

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

  function failed(error: unknown) {
    const { status = 0, at } = error as { status?: number; at?: number };
    if (LOST[status]) lose(LOST[status]);
    else pause(status === 503 ? "capacity" : "unchecked", at);
  }

  async function check(signal: AbortSignal) {
    const mine = generation;
    const began = env.now();
    const said = await env.check(mark, signal);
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
    set({ state: "checking" });
    touched = env.now();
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

  function tick() {
    if (view.state !== "open" || env.shows() === "nothing") return;
    if (env.now() - touched >= IDLE_MS || env.now() < touched) pause("idle");
    else if (env.shows() === "draft") return;
    else if (isOver()) pause("unchecked");
    else if (!isFresh()) void renew();
  }

  /** Until this sign-in may ask again, or be shown an answer. Never for one that is over. */
  async function allowed(mine: number, signal?: AbortSignal) {
    do await soon(mine, signal);
    while (!mayAsk); // it can be hidden in the moment between the two
  }

  async function soon(mine: number, signal?: AbortSignal) {
    for (;;) {
      if (signal?.aborted || mine !== generation) throw new DOMException("No longer wanted", "AbortError");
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

  const guard: Guard = async (work, { signal, again }) => {
    const mine = generation;
    for (;;) {
      await allowed(mine, signal);
      const ends = [end.signal, ...(signal ? [signal] : []), ...(again ? [cut.signal] : [])];
      const over = again ? cut.signal : undefined;
      try {
        const found = await work(mark, AbortSignal.any(ends));
        if (over?.aborted) continue; // it came too late
        // One that was sent once stays unseen until it may be shown. It can hold the only run id.
        await allowed(mine, signal);
        if (over?.aborted) continue;
        return found;
      } catch (error) {
        const { status = 0 } = error as { status?: number };
        if (mine === generation && !signal?.aborted && LOST[status]) lose(LOST[status]);
        if (over?.aborted && mine === generation && !signal?.aborted) continue;
        if (!over?.aborted) await allowed(mine, signal); // a refusal can tell something too
        throw error;
      }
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
    /** When the page is opened, and when the person presses Resume. Nothing else does this. */
    open,
    /** Hides what is theirs, if there is any. */
    hide(why: Why) {
      if (env.shows() !== "nothing") pause(why);
    },
    /** Before each frame, and each second. */
    tick,
    isWatched: () => view.state === "open" && env.shows() === "results",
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
