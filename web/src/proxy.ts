import { NextResponse, type NextRequest } from "next/server";

export const config = { matcher: "/api/:path*" };

// The hosted API only answers requests with API_TOKEN. The browser never sees it.
export function proxy(request: NextRequest) {
  const headers = new Headers(request.headers);
  headers.delete("cookie"); // Vercel's sign-in, which is not the API's business
  headers.delete("authorization");
  if (process.env.API_TOKEN) headers.set("authorization", `Bearer ${process.env.API_TOKEN}`);
  return NextResponse.next({ request: { headers } });
}
