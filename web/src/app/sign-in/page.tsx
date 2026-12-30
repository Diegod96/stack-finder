"use client";

// The one page that opens without a sign-in (proxy.ts), so nothing private may be on it.
import { useCallback, useEffect, useState } from "react";
import { Top, useHeading } from "@/components/ui";
import { loadClerk } from "@/clerk";
import { clearTab } from "@/session";
import { arrive, kept, signOut, type Arrived } from "@/signin";

function clear() {
  try {
    clearTab(sessionStorage);
  } catch {
    // Tab storage is disabled, so there is nothing in it.
  }
}

const ask = () => fetch("/", { method: "HEAD", cache: "no-store", headers: { accept: "application/json" } });

const SAID: Record<Exclude<Arrived, "in">, [heading: string, text: string, button: string]> = {
  out: ["Sign in to use Stack Finder", "This is a private tool.", "Sign in"],
  refused: ["This sign-in was not accepted", "Sign out to use another one.", "Sign out"],
  unreachable: ["Sign-in is not available", "Your sign-in could not be checked. Check your connection.", "Try again"],
};

export default function SignIn() {
  const [found, setFound] = useState<Arrived>();
  const look = useCallback(
    () =>
      arrive(loadClerk, ask, clear).then((next) => {
        if (next === "in") location.replace("/" + kept(location.search));
        else setFound(next);
      }),
    [],
  );
  useEffect(() => void look(), [look]);

  async function press() {
    const failed = () => setFound("unreachable");
    if (found === "unreachable") return location.reload(); // a new Clerk too
    if (found === "refused") {
      setFound(undefined);
      return signOut(clear, loadClerk, () => void look()).catch(failed);
    }
    const back = location.origin + "/sign-in" + kept(location.search);
    try {
      const clerk = await loadClerk();
      await clerk!.redirectToSignIn({ signInForceRedirectUrl: back, signUpForceRedirectUrl: back });
    } catch {
      failed();
    }
  }

  return (
    <>
      <Top />
      <main className="frame">
        {found && found !== "in" ? (
          <Said key={found} said={SAID[found]} onPress={press} />
        ) : (
          <p role="status" className="placeholder pad">Checking your sign-in…</p>
        )}
      </main>
    </>
  );
}

function Said({ said: [title, text, button], onPress }: { said: [string, string, string]; onPress: () => void }) {
  const heading = useHeading();
  return (
    <section className="card pad paused">
      <h1 ref={heading} tabIndex={-1}>{title}</h1>
      <p>{text}</p>
      <button type="button" className="primary" onClick={onPress}>{button}</button>
    </section>
  );
}
