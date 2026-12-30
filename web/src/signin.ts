// What signing in and out does, without React or a browser. gate.ts uses it on the server too.
import type { Clerk } from "@clerk/clerk-js/no-rhc";

/** The only part of an address that goes to the sign-in page and back: which run, or the demo. */
export function kept(search: string): string {
  const query = new URLSearchParams(search);
  const run = query.get("run");
  if (run && /^[A-Za-z0-9_-]{1,128}$/.test(run)) return `?run=${run}`;
  return query.get("demo") === "1" ? "?demo=1" : "";
}

export type Arrived =
  | "in" // our server accepts this sign-in, so the page can be opened
  | "out"
  | "refused" // signed in with Clerk, but not accepted here
  | "unreachable"; // nobody could say, also when this site has no key

/** What the sign-in page finds. It goes back to the page only for "in", so the two cannot send a
 *  person to and fro. */
export async function arrive(
  load: () => Promise<Clerk | null>,
  ask: () => Promise<Response>,
  clear: () => void,
): Promise<Arrived> {
  try {
    const clerk = await load();
    if (!clerk) return "unreachable";
    if (!clerk.session) {
      clear();
      return clerk.status === "degraded" ? "unreachable" : "out";
    }
    // The one it has may have been made for Clerk's own page, which our server refuses.
    if (!(await clerk.session.getToken({ skipCache: true }))) return "unreachable";
    const { status } = await ask();
    return status === 200 ? "in" : status === 401 ? "refused" : "unreachable";
  } catch {
    return "unreachable";
  }
}

/** `forget` comes first, so that nothing of theirs is left on screen while Clerk is asked. Fails, and
 *  does not call `done`, when Clerk did not end the sign-in. */
export async function signOut(forget: () => void, load: () => Promise<Clerk | null>, done: () => void) {
  forget();
  const clerk = await load();
  if (!clerk) throw new Error("no sign-in service");
  // With this, Clerk does not go to an address of its own. It also calls it when it could not be reached.
  await clerk.signOut(() => {
    if (clerk.client?.signedInSessions.length) throw new Error("still signed in");
    done();
  });
}
