import { NextResponse } from "next/server.js";
import { admit, admitCall, refusal, refusalPage } from "./gate.ts";

// Everything but the page's own scripts, styles and icon, which hold nobody's data.
export const config = { matcher: "/((?!_next/static/|favicon\\.ico$).*)" };

export function proxy(request: Request) {
  const isData = /^\/api(\/|$)/.test(new URL(request.url).pathname);
  try {
    if (isData) admitCall(request);
    else admit(request);
  } catch (error) {
    const isOpened = !isData && request.headers.get("accept")?.includes("text/html");
    return (isOpened ? refusalPage : refusal)(error);
  }
  return NextResponse.next({ headers: { "cache-control": "no-store" } });
}
