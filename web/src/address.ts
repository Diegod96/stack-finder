import { busy, type Flow } from "./flow.ts";

/** Where the address bar says this step is. Only saved run IDs and the public demo go in history. */
export function route(flow: Flow) {
  const id = flow.step === "running" || flow.step === "report" ? flow.runId : undefined;
  if (id) return `?run=${encodeURIComponent(id)}`;
  if (flow.step === "report" || (flow.step === "reading" && flow.what === "demo")) return "?demo=1";
  return "";
}

export function currentRoute(search: string) {
  const query = new URLSearchParams(search);
  const run = query.get("run");
  return run ? `?run=${encodeURIComponent(run)}` : query.get("demo") === "1" ? "?demo=1" : "";
}

/** Whether the address already opens a run or the demo. */
export const opensInAddress = (search: string) => currentRoute(search) !== "";

type Control = {
  get(): Flow;
  leave(address: string): void;
  earlier(): string;
  reset(): void;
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
  if (target === route(current)) return;
  if (current.step === "setup" && current.starting) {
    push(pathname);
    return;
  }
  if (current.step === "running" && busy(current)) control.leave(route(current));
  else if (control.earlier() === target) control.leave("");
  control.reset();
  const id = new URLSearchParams(search).get("run");
  if (id) void control.resume(id);
  else if (target === "?demo=1") void control.openDemo();
}
