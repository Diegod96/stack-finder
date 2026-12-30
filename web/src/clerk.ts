// The one Clerk of this tab. It keeps the `__session` cookie, which gate.ts reads, up to date.
// Without a key nothing of it is loaded.
import type { Clerk } from "@clerk/clerk-js/no-rhc";

const LONGEST_TOKEN_MS = 3_000;

let made: Promise<Clerk | null> | undefined;
let loaded: Clerk | undefined;
const listeners = new Set<() => void>();
const tell = () => listeners.forEach((l) => l());

async function load(): Promise<Clerk | null> {
  const key = process.env.NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY;
  if (!key) return null;
  // Large, so only now. This entry loads no code from elsewhere.
  const { Clerk } = await import("@clerk/clerk-js/no-rhc");
  const clerk = new Clerk(key);
  await clerk.load({ telemetry: false });
  loaded = clerk;
  clerk.addListener(tell);
  tell();
  return clerk;
}

export function loadClerk(): Promise<Clerk | null> {
  return (made ??= load().catch((error) => {
    made = undefined;
    throw error;
  }));
}

export const hasSession = () => !!loaded?.session;

/** Also loads it. */
export function onClerk(listener: () => void) {
  listeners.add(listener);
  loadClerk().catch(() => {}); // the page works on until its token ends
  return () => void listeners.delete(listener);
}

/** A new token, right before the page's own check of it. By itself Clerk gets one only 3 to 4 seconds
 *  before the end when its window has no focus, which is later than that check. Does nothing when
 *  Clerk is not loaded, and the check decides in any case. */
export async function freshToken() {
  const session = loaded?.session;
  if (!session) return;
  let timer: ReturnType<typeof setTimeout> | undefined;
  await Promise.race([
    session.getToken({ skipCache: true }).catch(() => {}),
    new Promise((done) => (timer = setTimeout(done, LONGEST_TOKEN_MS))),
  ]);
  clearTimeout(timer);
}
