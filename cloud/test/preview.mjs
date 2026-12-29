// make preview: the built page, the Worker and the API with made-up people, to look at by hand.
// All on this machine, with new keys and a database of its own that is dropped at the end.
//
// The browser gets no sign-in. The front below stands where a real site's address would be, and adds
// the current person's to each call itself, so it is in no address, cookie or script. It also keeps
// the page here: links to other sites lead back to it. Type a line to change what is so: `help`.
import { spawn } from "node:child_process";
import { randomBytes, randomUUID } from "node:crypto";
import { once } from "node:events";
import { createServer } from "node:http";
import { createInterface } from "node:readline";
import { setTimeout as wait } from "node:timers/promises";
import { fileURLToPath } from "node:url";
import { listen, offline } from "./harness.mjs";

const HELP = `
  a, b            sign in as A or B, in every tab, as when it happens in another one
  a again         A signs out and in again: the same person, another sign-in
  out             nobody is signed in
  expire          this sign-in's token is not renewed any more, and ends within a minute
  revoke, allow   Clerk says this sign-in is over, or good again. It can take 60 s to show
  remove, member  A is no longer a member, or is again
  delete a        deletes A and all that is A's for good, with the operator's real command.
                  B is not touched. With "slow" research of A's it gives up after 200 s, and
                  can be repeated once the API was stopped
  down, up        the API's container is not running, or is. Nothing may start it by itself
  slow, fast      new research never ends, or does
  lose            the next research that begins is saved, but its answer never reaches the page. Once
  wait 5          the answer to each check of the sign-in comes 5 s late. 0 to 60, and 0 ends it
  calls           what the page asked for since the last time, and so far: how many starts got how
                  far, the runs of the day that are used, and all outside work and rows. Only counts.
                  A and B can each start two, and the first two reports are not among them
  quit            stop, and drop the database
`;
const MARKER = { a: "MARKER-OF-A", b: "MARKER-OF-B" }; // in their projects and in nothing else
const RENEWED_MS = 45_000; // a token lasts a minute, and Clerk's script gets the next one in time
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

let who, tokens, front, next;
let frozen = false;
let pressed = 0; // starts that came from a browser
const calls = {};
const count = (what) => (calls[what] = (calls[what] ?? 0) + 1);
async function token() {
  if (!who) return undefined;
  if (tokens && (frozen || Date.now() - tokens.at < RENEWED_MS)) return tokens.text;
  tokens = { at: Date.now(), text: await tell(`token ${who}`) };
  return tokens.text;
}
const server = createServer(async (incoming, outgoing) => {
  try {
    // Only by its own name, so no other site can reach it through an address of its own.
    if (`http://${incoming.headers.host}` !== front) return outgoing.writeHead(421).end();
    const { cookie, host, connection, "accept-encoding": _, ...headers } = incoming.headers;
    const signedIn = await token();
    if (signedIn) headers.cookie = `__session=${signedIn}`;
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
let late = 0;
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
    if (late && new URL(request.url).pathname === "/api/session") await wait(late * 1000);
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
  ...Object.fromEntries(["API_TOKEN", "APP_ORIGIN", "CLERK_ISSUER", "CLERK_AUDIENCE", "CLERK_JWT_KEY"].map((name) => [name, env[name]])),
});
for await (const text of page.stdout) if (/Ready in/.test(text)) break;

function become(name) {
  [who, tokens, frozen] = [name, undefined, false];
}
/** As the page does it, through all layers. */
async function ask(path, body) {
  const headers = body && { origin: front, "content-type": "application/json" };
  if (path === "/api/runs") headers["idempotency-key"] = randomUUID();
  const answer = await fetch(front + path, { method: body ? "POST" : "GET", headers, body: body && JSON.stringify(body) });
  if (!answer.ok) throw new Error(`${path.split("?")[0]} answered ${answer.status}`);
  return answer.json();
}
/** One finished report, whose project says whose it is. */
async function makeReport(name) {
  become(name);
  const project = await ask("/api/projects", { kind: "description", text: `${MARKER[name]}: an app that needs a Postgres database` });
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
  a: () => become("a"),
  b: () => become("b"),
  "a again": () => become("a2"),
  out: () => become(undefined),
  expire: async () => (await token(), (frozen = true)),
  revoke: () => tell(`session ${who} revoked`),
  allow: () => tell(`session ${who} active`),
  remove: () => tell("member a no"),
  async member() {
    if ((await tell("member a yes")) !== "ok") console.log("Refused: A was deleted.");
  },
  "delete a": async () => console.log(await tell("delete a")),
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
        "by each member": Object.values(data.get("capacity").members).join(" and ") || "none",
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

let links;
try {
  links = { b: await makeReport("b"), a: await makeReport("a") };
  await fresh(); // so that both can still start as many as on any day
  pressed = passedOn = 0;
} catch (error) {
  await quit(`It could not make the first reports: ${error.message}`);
}
for (const name in calls) delete calls[name];
console.log(`\nTest only, with made-up people and vendors. You are A.
  A's report  ${links.a}    look for ${MARKER.a}
  B's report  ${links.b}    look for ${MARKER.b}
${HELP}`);
for await (const line of createInterface({ input: process.stdin })) {
  const what = line.trim();
  if (!what) continue;
  const seconds = Number(/^wait (\d{1,2})$/.exec(what)?.[1] ?? NaN);
  if (seconds <= 60) {
    late = seconds;
    console.log(`ok: ${what}`);
  } else if (!DO[what]) console.log(`There is no "${what}". Try help.`);
  else if (!who && ["expire", "revoke", "allow"].includes(what)) console.log("Nobody is signed in.");
  else {
    await DO[what]();
    if (!["calls", "help"].includes(what)) console.log(`ok: ${what}. Signed in: ${who?.replace("a2", "a, again") ?? "nobody"}`);
  }
}
await quit();
