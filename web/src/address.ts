import { busy, type Flow } from "./flow.ts";

/** Where the address bar says this step is. Only saved project and run IDs and the public demo go in history. */
export function route(flow: Flow) {
  const id = flow.step === "running" || flow.step === "report" ? flow.runId : undefined;
  if (flow.step === "reading" && flow.projectId) return `?setup=${flow.projectId}`;
  if (flow.step === "setup") return `?setup=${encodeURIComponent(flow.setup.project.id)}`;
  if (id) return `?run=${encodeURIComponent(id)}`;
  if (flow.step === "report" || (flow.step === "reading" && flow.what === "demo")) return "?demo=1";
  return "";
}

export function currentRoute(search: string) {
  const query = new URLSearchParams(search);
  const run = query.get("run");
  const setup = query.get("setup");
  if (!run && setup && /^[a-zA-Z0-9_-]{1,128}$/.test(setup)) return `?setup=${setup}`;
  return run ? `?run=${encodeURIComponent(run)}` : query.get("demo") === "1" ? "?demo=1" : "";
}

/** Whether the address already opens a run or the demo. */
export const opensInAddress = (search: string) => currentRoute(search) !== "";

type Control = {
  get(): Flow;
  leave(address: string): void;
  earlier(): string;
  reset(): void;
  reopen(id: string): Promise<unknown>;
  resume(runId: string): Promise<unknown>;
  openDemo(): Promise<unknown>;
};

/** What Back, Forward or an address that opens the page leads to. It only ever reads a run or the
 *  demo; it never starts research. */
export function restoreAddress(
  control: Control,
  { search, pathname, push }: { search: string; pathname: string; push: (url: string) => void },
) {
  const current = control.get();
  const target = currentRoute(search);
  if (target === route(current) && current.step !== "reading") return;
  if (current.step === "setup" && current.starting) {
    push(pathname + route(current));
    return;
  }
  if (current.step === "running" && busy(current)) control.leave(route(current));
  else if (control.earlier() === target) control.leave("");
  control.reset();
  const id = new URLSearchParams(search).get("run");
  if (id) void control.resume(id);
  else if (target.startsWith("?setup=")) void control.reopen(target.slice(7));
  else if (target === "?demo=1") void control.openDemo();
}
