import { admitCall, MARK, MOST_BODY, Refused, refusal } from "../../../gate.ts";

// Passes a call on to the API, with nothing in it that the browser could have made up.
async function pass(request: Request): Promise<Response> {
  try {
    const { token, settings, path, mark, startKey } = admitCall(request);
    const headers: Record<string, string> = {
      authorization: `Bearer ${settings.apiToken}`,
      "x-stack-user-token": token,
    };
    let body: BodyInit | undefined;
    if (request.method === "POST") {
      body = await readJson(request);
      headers.origin = settings.origin;
      headers["content-type"] = "application/json";
      if (startKey) headers["idempotency-key"] = startKey;
    }
    const answer = await fetch(settings.api + path, {
      method: request.method,
      headers,
      body,
      redirect: "manual",
      cache: "no-store",
    }).catch(() => null);
    const isJson = /^application\/json\b/.test(answer?.headers.get("content-type") ?? "");
    if (!answer || !isJson || (answer.status >= 300 && answer.status < 400)) {
      // Not awaited: Next keeps a second copy of each answer, and until that is read this never ends.
      void answer?.body?.cancel().catch(() => {});
      throw new Refused(502, "The service did not answer. Try again.");
    }
    const about: Record<string, string> = { "content-type": "application/json", "cache-control": "no-store", [MARK]: mark };
    const later = answer.headers.get("retry-after") ?? "";
    if (/^\d{1,6}$/.test(later)) about["retry-after"] = later;
    if (answer.headers.has("x-no-capacity")) about["x-no-capacity"] = "1";
    return new Response(answer.body, { status: answer.status, headers: about });
  } catch (error) {
    return refusal(error);
  }
}

// Counts what really arrives, because a chunked body does not say its size.
async function readJson(request: Request): Promise<BodyInit> {
  const reader = request.body?.getReader();
  const parts: Uint8Array[] = [];
  let size = 0;
  try {
    for (let next = await reader?.read(); next?.value; next = await reader?.read()) {
      size += next.value.byteLength;
      if (size > MOST_BODY) throw new Refused(413, "That is too much text");
      parts.push(next.value);
    }
    const body = Buffer.concat(parts);
    JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(body));
    return body;
  } catch (error) {
    void reader?.cancel().catch(() => {});
    throw error instanceof Refused ? error : new Refused(422, "That is not valid JSON");
  }
}

// Every method, so that Next never answers one by itself. All but GET and POST are refused.
export { pass as DELETE, pass as GET, pass as HEAD, pass as OPTIONS, pass as PATCH, pass as POST, pass as PUT };
