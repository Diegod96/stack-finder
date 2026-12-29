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

/** Whether this answer is from before the one that is shown. A run that ended never goes on. */
export function isOlder(answer: Run, shown: Run): boolean {
  if (answer.status === "running" && shown.status !== "running") return true;
  const [now, before] = [revisionOf(answer), revisionOf(shown)];
  return now !== undefined && before !== undefined && now < before;
}

/** It may say more, such as the step or the status. Nothing here looks at that. */
export type Notice = { run: string; revision: number };
/** Ends when the connection is over for good. In between it can be down and up again. It must go through
 *  the same guard as each other call, so that a pause ends it. */
export type Watch = (runId: string, tell: (said: "up" | "down" | Notice) => void, signal: AbortSignal) => Promise<void>;

/** Listens until `signal` ends, `stop` is called, or it was not connected for too long. */
export function listen(watch: Watch | undefined, runId: string, signal: AbortSignal, now: () => number) {
  const end = new AbortController();
  const over = AbortSignal.any([signal, end.signal]);
  let isUp = false;
  let downFrom = now();
  let ahead = -1; // the newest revision that is known of
  let missed = false; // whether anything can have changed since the last read began
  let wake = new AbortController();

  function tell(said: "up" | "down" | Notice) {
    if (over.aborted) return;
    if (typeof said === "string") {
      if (isUp && said === "down") downFrom = now();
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
  void (async () => watch?.(runId, tell, over))().then(ended, ended);

  return {
    /** Before each read. */
    reading() {
      missed = false;
      if (!isUp && now() - downFrom >= CONNECT_MS) end.abort();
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
