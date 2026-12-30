import { NextResponse } from "next/server.js";
import { admit, admitCall, refusal, refusalPage } from "./gate.ts";

// Everything but the page's own scripts, styles and icon, which hold nobody's data.
export const config = { matcher: "/((?!_next/static/|favicon\\.ico$).*)" };

// On everything that goes through: not kept, not framed, not guessed at, and no address told to others.
// Not "no-referrer", which can send "Origin: null" with a write, and the gate refuses that.
const HEADERS = {
  "cache-control": "no-store",
  "content-security-policy": "frame-ancestors 'none'",
  "referrer-policy": "same-origin",
  "x-content-type-options": "nosniff",
};

export function proxy(request: Request) {
  const { pathname, search } = new URL(request.url);
  // The one page that opens without a sign-in, spelled exactly so. It holds nothing about anyone.
  if (pathname === "/sign-in" && ["GET", "HEAD"].includes(request.method))
    return NextResponse.next({ headers: HEADERS });
  const isData = /^\/api(\/|$)/.test(pathname);
  try {
    if (isData) admitCall(request);
    else admit(request);
  } catch (error) {
    const isOpened = !isData && request.headers.get("accept")?.includes("text/html");
    return isOpened ? refusalPage(error, search) : refusal(error);
  }
  return NextResponse.next({ headers: HEADERS });
}
