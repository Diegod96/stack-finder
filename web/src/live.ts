// When to read a run again. What the page shows of it always comes from the protected GET. A source of
// news can only say that there is something to read. The page connects none: only tests pass one.
import type { Run } from "./api";

export const LONGEST_RUN_MS = 60 * 60_000; // as LONGEST_RUN in the API
const CONNECT_MS = 10_000;

/** The API will add these two to a run. Until then, or when one makes no sense, it counts as not said. */
type Status = Run & { revision?: unknown; remaining_ms?: unknown };

/** Goes up with each change of the run, also with its end. */
export function revisionOf(run: Run): number | undefined {
  const { revision } = run as Status;
  return isCount(revision) ? revision : undefined;
}

/** How long the run could still go on at most, when it was read. */
export function remainingOf(run: Run): number | undefined {
  const { remaining_ms: ms } = run as Status;
  return typeof ms === "number" && ms >= 0 && ms <= LONGEST_RUN_MS ? ms : undefined;
}

const isCount = (value: unknown): value is number => Number.isSafeInteger(value) && (value as number) >= 0;

/** What is kept of the run that was followed last, so that no answer, press or Resume forgets it. */
export type Known = {
  runId: string;
  /** When it must have ended. Only ever gets earlier. */
  due: number;
  /** The highest one that was read, or -1. Only ever goes up. */
  revision: number;
};

/** Whether this answer can be from before what was read already. One without a revision can be, once
 *  there was one with it. A run that ended never goes on, so its end is news to all that is before it. */
export function isOlder(answer: Run, hasEnded: boolean, known: Known): boolean {
  const revision = revisionOf(answer);
  if (answer.status === "running") return hasEnded || (revision ?? -1) < known.revision;
  return hasEnded && revision !== undefined && revision < known.revision;
}

/** It may say more, such as the step or the status. Nothing here looks at that. */
export type Notice = { run: string; revision: number };
/** Ends when the connection is over for good. In between it can be down and up again. It must go through
 *  the same guard as each other call, so that a pause ends it. */
export type Watch = (runId: string, tell: (said: "up" | "down" | Notice) => void, signal: AbortSignal) => Promise<void>;

/** Listens until `signal` ends, `stop` is called, or it was not connected for too long. */
export function listen(
  watch: Watch | undefined,
  { runId, revision }: Known,
  signal: AbortSignal,
  sleep: (ms: number, signal: AbortSignal) => Promise<void>,
) {
  const end = new AbortController();
  const over = AbortSignal.any([signal, end.signal]);
  let isUp = false;
  let connected = new AbortController();
  let ahead = revision; // the newest that is known of
  let missed = false; // whether anything can have changed since the last read began
  let wake = new AbortController();

  function tell(said: "up" | "down" | Notice) {
    if (over.aborted) return;
    if (typeof said === "string") {
      if (said === "up") connected.abort();
      else if (isUp) connect();
      isUp = said === "up";
      missed = true;
    } else {
      if (said.run !== runId || !isCount(said.revision) || said.revision <= ahead) return;
      ahead = said.revision;
    }
    wake.abort();
  }
  function ended() {
    tell("down");
    end.abort();
  }
  /** Its own limit, as a read can be without an answer for longer. */
  function connect() {
    connected = new AbortController();
    const { signal: isDone } = connected;
    void sleep(CONNECT_MS, AbortSignal.any([over, isDone])).then(() => isDone.aborted || over.aborted || ended());
  }
  if (watch) {
    connect();
    void (async () => watch(runId, tell, over))().then(ended, ended);
  }

  return {
    /** Before each read. */
    reading() {
      missed = false;
    },
    /** Whether the source would tell of anything newer than this. If not, only asking tells. */
    covers(run: Run): boolean {
      const revision = revisionOf(run);
      if (revision === undefined) return false;
      const isNewest = revision >= ahead;
      ahead = Math.max(ahead, revision);
      return isUp && !missed && isNewest;
    },
    /** Ends at the next news. */
    news(): AbortSignal {
      wake = new AbortController();
      return AbortSignal.any([signal, wake.signal]);
    },
    stop: () => end.abort(),
  };
}
