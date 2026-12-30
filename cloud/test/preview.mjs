// make preview: the built page, the Worker and the API with a made-up report, to look at by hand.
// All on this machine, with new secrets and a database of its own that is dropped at the end.
//
// The front below stands where a real site's address would be. It keeps the page here: links to other
// sites lead back to it. Type a line to change what is so: `help`.
import { spawn } from "node:child_process";
import { randomBytes, randomUUID } from "node:crypto";
import { once } from "node:events";
import { createServer } from "node:http";
import { createInterface } from "node:readline";
import { setTimeout as wait } from "node:timers/promises";
import { fileURLToPath } from "node:url";
import { listen, offline } from "./harness.mjs";

const HELP = `
  down, up        the API's container stops, or starts. After "down" the next call starts it too
  slow, fast      new research never ends, or does
  lose            the next research that begins is saved, but its answer never reaches the page. Once
  calls           what the page asked for since the last time, and so far: how many starts got how
                  far, the runs of the day that are used, and all outside work and rows. Only counts.
                  Two can be started in a day, and the first report is not among them
  quit            stop, and drop the database
`;
// No other site, window or frame. Next's own scripts are inside the page.
const POLICY =
  "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; " +
  "object-src 'none'; base-uri 'none'; form-action 'self'; " +
  "sandbox allow-same-origin allow-scripts allow-forms allow-modals allow-downloads";

const folder = (path) => fileURLToPath(new URL(`../../${path}`, import.meta.url));
const { PATH, HOME, TMPDIR, DATABASE_URL } = process.env;
if (new URL(DATABASE_URL ?? "none:").hostname !== "127.0.0.1") throw new Error("Run this with: make preview");

const started = [];
function run(command, args, cwd, env) {
  const child = spawn(command, args, { cwd, env: { PATH, HOME, TMPDIR, ...env }, stdio: ["pipe", "pipe", "ignore"] });
  child.stdin.on("error", () => {});
  child.on("exit", () => quit("A part of it stopped."));
  started.push(child);
  return child;
}
let quitting;
/** Both processes stop when their input ends, also when this one is killed. */
function quit(why = "Stopped. Its database is gone.") {
  quitting ??= (async () => {
    const all = started.filter(({ exitCode, signalCode }) => exitCode === null && signalCode === null);
    all.forEach((child) => child.stdin.end());
    const late = wait(15_000, "late", { ref: false });
    if ((await Promise.race([Promise.all(all.map((child) => once(child, "exit"))), late])) === "late") {
      all.forEach((child) => child.kill("SIGINT"));
      why = "It did not stop in time and was cut off. Its database may still be there.";
    }
    console.log(why);
    process.exit(started.some(({ exitCode }) => exitCode) || why.startsWith("It did") ? 1 : 0);
  })();
  return quitting;
}
for (const signal of ["SIGINT", "SIGTERM", "SIGHUP"]) process.on(signal, () => quit());

// --- The front: the only address that a browser is given

let front, next;
let pressed = 0; // starts that came from a browser
const calls = {};
const count = (what) => (calls[what] = (calls[what] ?? 0) + 1);
const server = createServer(async (incoming, outgoing) => {
  try {
    // Only by its own name, so no other site can reach it through an address of its own.
    if (`http://${incoming.headers.host}` !== front) return outgoing.writeHead(421).end();
    const { cookie, host, connection, "accept-encoding": _, ...headers } = incoming.headers;
    const body = [];
    for await (const piece of incoming) body.push(piece);
    const { method, url } = incoming;
    const sent = await fetch(next + url, { method, headers, body: method === "GET" ? undefined : Buffer.concat(body), redirect: "manual" });
    const [path] = url.split("?");
    pressed += method === "POST" && path === "/api/runs";
    if (path.startsWith("/api/")) count(`${method} ${path.replace(/(runs|reports)\/.+/, "$1/…")} ${sent.status}`);
    let answer = Buffer.from(await sent.arrayBuffer());
    if (/json/.test(sent.headers.get("content-type"))) answer = String(answer).replace(/"https?:\/\/(?=[^"\s]+")/g, `"${front}/elsewhere/`);
    const kept = [...sent.headers].filter(([name]) => !["content-encoding", "content-length", "transfer-encoding", "connection"].includes(name));
    outgoing.writeHead(sent.status, { ...Object.fromEntries(kept), "content-security-policy": POLICY }).end(answer);
  } catch {
    outgoing.headersSent ? outgoing.destroy() : outgoing.writeHead(502).end();
  }
});
server.listen(0, "127.0.0.1"); // a new port each time, so nothing kept for another site is touched
await once(server, "listening");
front = `http://127.0.0.1:${server.address().port}`;

// --- The three layers behind it, as in layers.test.mjs

const python = run(folder("api/.venv/bin/python"), ["-m", "tests.serve", front], folder("api"), { DATABASE_URL });
const lines = createInterface({ input: python.stdout })[Symbol.asyncIterator]();
const said = async () => JSON.parse((await lines.next()).value);
let turn = Promise.resolve();
/** One question at a time, because the answers carry no name. */
const tell = (line) => (turn = turn.then(() => (python.stdin.write(`${line}\n`), said())));
const { url: apiUrl, settings } = await said();
const secret = () => randomBytes(24).toString("hex");
const env = { ...settings, API_TOKEN: secret(), READER_TOKEN: secret() };
let world;
/** A Worker with counters of its own, which nothing here ever sets back. */
async function fresh() {
  world = offline({ env, apiUrl });
  await world.prepare();
}
await fresh();
let losing = false;
let passedOn = 0; // starts that the page's server sent on
const isStart = ({ method, url }) => method === "POST" && new URL(url).pathname === "/api/runs";
const worker = await listen({
  async fetch(request) {
    passedOn += isStart(request);
    const answer = await world.fetch(request);
    if (losing && isStart(request) && answer.status === 202) {
      losing = false; // it is saved and accepted, and only we know
      console.log("The answer to a start was lost.");
      return Response.json({ detail: "The service failed. Try again." }, { status: 503, headers: { "cache-control": "no-store" } });
    }
    return answer;
  },
});
const spare = createServer().listen(0, "127.0.0.1");
await once(spare, "listening");
const { port } = spare.address();
await new Promise((done) => spare.close(done));
next = `http://127.0.0.1:${port}`;
const STOPS = 'data:text/javascript,process.stdin.resume().on("end", () => process.exit())';
const page = run(process.execPath, ["--import", STOPS, "node_modules/next/dist/bin/next", "start", "-H", "127.0.0.1", "-p", String(port)], folder("web"), {
  NEXT_TELEMETRY_DISABLED: "1",
  API_URL: worker.url,
  ...Object.fromEntries(["API_TOKEN", "APP_ORIGIN"].map((name) => [name, env[name]])),
});
for await (const text of page.stdout) if (/Ready in/.test(text)) break;

/** As the page does it, through all layers. */
async function ask(path, body) {
  const headers = body && { origin: front, "content-type": "application/json" };
  if (path === "/api/runs") headers["idempotency-key"] = randomUUID();
  const answer = await fetch(front + path, { method: body ? "POST" : "GET", headers, body: body && JSON.stringify(body) });
  if (!answer.ok) throw new Error(`${path.split("?")[0]} answered ${answer.status}`);
  return answer.json();
}
/** One finished report. */
async function makeReport() {
  const project = await ask("/api/projects", { kind: "description", text: "An app that needs a Postgres database" });
  const [size] = await ask(`/api/sizes?project_id=${project.id}&category=database`);
  const { id } = await ask("/api/runs", { project_id: project.id, category: "database", size, needs: [], product_ids: null });
  for (let tries = 0; tries < 60; tries++) {
    const { status } = await ask(`/api/runs/${id}`);
    if (status === "done") return `${front}/?run=${id}`;
    if (status !== "running") break;
    await wait(500);
  }
  throw new Error("the first report did not get done");
}

const DO = {
  down() {
    world.api.container.running = false;
    world.api.lose();
  },
  up: () => world.prepare(),
  lose: () => void (losing = true),
  slow: () => tell("hang beta"),
  fast: () => tell("hang nothing"),
  async calls() {
    const { data, sent, starts } = world.api;
    console.log({
      ...calls,
      starts: {
        "sent by the page": pressed,
        "sent on to the Worker": passedOn,
        "sent on to the API": sent.filter(isStart).length,
        "runs of the day used": data.get("today")?.count ?? 0,
      },
      "times the container started": starts.length,
      outside: await tell("calls"),
      saved: await tell("rows"),
    });
    for (const name in calls) delete calls[name];
  },
  help: () => console.log(HELP),
  quit: () => quit(),
};

let link;
try {
  link = await makeReport();
  await fresh(); // so that as many can still be started as on any day
  pressed = passedOn = 0;
} catch (error) {
  await quit(`It could not make the first report: ${error.message}`);
}
for (const name in calls) delete calls[name];
console.log(`\nTest only, with made-up vendors.
  a report  ${link}
${HELP}`);
for await (const line of createInterface({ input: process.stdin })) {
  const what = line.trim();
  if (!what) continue;
  if (!DO[what]) console.log(`There is no "${what}". Try help.`);
  else {
    await DO[what]();
    if (!["calls", "help"].includes(what)) console.log(`ok: ${what}`);
  }
}
await quit();
