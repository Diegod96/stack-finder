// Runs the API and the page reader, one container each. Both sleep when nobody uses them.
// Only requests with API_TOKEN get in, and only the API can call the reader.
import { DurableObject, WorkerEntrypoint } from "cloudflare:workers";

const RUNS_PER_DAY = 20; // each run may also spend up to its own limit on AI
const CHECK_EVERY_MS = 30_000;
const PRICES_MAY_TAKE_MS = 14 * 60_000; // Cloudflare ends a scheduled job after 15 minutes
const MOST_FAILURES = 20; // in a row. Then the next visit starts the API and its unfinished runs

// Cloudflare starts processes with more rights than compose.app.yaml does. Give them up first.
const FEWER_RIGHTS = [
  "setpriv",
  "--no-new-privs",
  "--bounding-set=-all",
  "--inh-caps=-all",
  "--ambient-caps=-all",
];

class Service extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    if (ctx.container.running) {
      ctx.blockConcurrencyWhile(() => ctx.container.setInactivityTimeout(this.idleMs));
    }
  }

  // Requests that arrive together share one start.
  ready() {
    this.starting ??= this.start().finally(() => (this.starting = undefined));
    return this.starting;
  }

  async start() {
    const { container } = this.ctx;
    if (container.running && this.healthy) return;
    if (!container.running) {
      await this.beforeStart?.();
      container.start({ enableInternet: true, ...this.options() });
      this.healthy = false;
    }
    // Not `monitor()`: waiting on it keeps this object, and so the container, awake for longer.
    await container.setInactivityTimeout(this.idleMs);
    for (let tries = 0; tries < 120; tries++) {
      try {
        const response = await this.send(this.health, { signal: AbortSignal.timeout(2000) });
        await response.body?.cancel();
        if (response.ok) {
          this.healthy = true;
          return;
        }
      } catch {
        // Not listening yet.
      }
      if (!container.running) break;
      await scheduler.wait(250);
    }
    throw new Error(`${this.constructor.name} did not start`);
  }

  send(path, init) {
    return this.ctx.container.getTcpPort(this.port).fetch(`http://${this.host}${path}`, init);
  }
}

export class Api extends Service {
  port = 8000;
  host = "api";
  health = "/api/sizes";
  idleMs = 120_000;

  settings() {
    const env = {
      DATABASE_URL: this.env.DATABASE_URL,
      FIRECRAWL_LOCAL_URL: "http://reader.internal",
      FIRECRAWL_LOCAL_TOKEN: this.env.READER_TOKEN,
    };
    if (this.env.ANTHROPIC_API_KEY) env.ANTHROPIC_API_KEY = this.env.ANTHROPIC_API_KEY;
    return env;
  }

  options() {
    const serve = "exec uvicorn stack_finder.app:app --host 0.0.0.0 --port 8000";
    return {
      image: this.ctx.container.images.api,
      instance: { vcpu: 1, memoryMib: 1024, diskMb: 4000 },
      entrypoint: [...FEWER_RIGHTS, "sh", "-c", `stack-finder migrate && ${serve}`],
      env: this.settings(),
    };
  }

  async beforeStart() {
    await this.lookLater(); // it goes on with unfinished runs when it starts
    await this.ctx.container.interceptOutboundHttp(
      "reader.internal",
      this.ctx.exports.ReaderGateway,
    );
  }

  async fetch(request) {
    const { pathname, search } = new URL(request.url);
    const starts = request.method === "POST" && pathname === "/api/runs";
    if (starts && !(await this.mayStart())) {
      return Response.json(
        { detail: `Only ${RUNS_PER_DAY} runs can be started in a day. Try again tomorrow.` },
        { status: 429 },
      );
    }
    const headers = new Headers();
    const type = request.headers.get("content-type");
    if (type) headers.set("content-type", type);
    const body = request.body ? await request.arrayBuffer() : undefined;
    await this.ready();
    // Before and after, so that no run can be started and then forgotten, whatever goes wrong.
    if (starts) await this.lookLater();
    try {
      return await this.send(pathname + search, { method: request.method, headers, body });
    } finally {
      if (starts) await this.lookLater();
    }
  }

  // The daily job. What it did is in the logs. If it is cut off, tomorrow's run catches up.
  async updatePrices() {
    const signal = AbortSignal.timeout(PRICES_MAY_TAKE_MS); // starting the container counts too
    await this.ready();
    const env = this.settings();
    const job = await this.ctx.container.exec([...FEWER_RIGHTS, "stack-finder", "prices", "run"], {
      env,
      stderr: "ignore", // a crash can print the database's address
      signal,
    });
    const { stdout, exitCode } = await job.output();
    let said = new TextDecoder().decode(stdout);
    for (const secret of [env.DATABASE_URL, env.FIRECRAWL_LOCAL_TOKEN, env.ANTHROPIC_API_KEY]) {
      if (secret) said = said.replaceAll(secret, "[hidden]");
    }
    return { exitCode, said };
  }

  async mayStart() {
    const day = new Date().toISOString().slice(0, 10);
    const today = await this.ctx.storage.get("today");
    const count = today?.day === day ? today.count : 0;
    if (count >= RUNS_PER_DAY) return false;
    await this.ctx.storage.put("today", { day, count: count + 1 });
    return true;
  }

  // The API answers before a run is over. Look in on it until none are left, so the container
  // stays awake, and comes back if it stopped. When the API starts, it goes on with unfinished
  // runs. It also ends any run that takes over an hour.
  lookLater() {
    return this.ctx.storage.setAlarm(Date.now() + CHECK_EVERY_MS);
  }

  async alarm() {
    let failures = (await this.ctx.storage.get("failures")) ?? 0;
    try {
      await this.ready();
      const signal = AbortSignal.timeout(10_000);
      const response = await this.send("/api/unfinished-runs", { signal });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const unfinished = await response.json();
      if (!Array.isArray(unfinished)) throw new Error("not a list");
      failures = 0;
      if (unfinished.length) await this.lookLater();
    } catch (error) {
      console.error(`could not check on the runs: ${error}`);
      if (++failures < MOST_FAILURES) await this.lookLater();
      else {
        failures = 0;
        await this.ctx.storage.deleteAlarm();
      }
    }
    await this.ctx.storage.put("failures", failures);
  }
}

export class Reader extends Service {
  port = 3002;
  host = "reader:3002"; // the name it was told to accept
  health = "/health";
  idleMs = 60_000;

  options() {
    // Bash stays first in line and clears up after Chrome's finished processes.
    const serve = "firecrawl-local serve --host 0.0.0.0 --allowed-host reader & wait $!";
    return {
      image: this.ctx.container.images.reader,
      instance: { vcpu: 1, memoryMib: 3072, diskMb: 8000 },
      entrypoint: [...FEWER_RIGHTS, "bash", "-c", serve],
      env: { FIRECRAWL_LOCAL_TOKEN: this.env.READER_TOKEN },
    };
  }

  send(path, init) {
    const headers = { "content-type": "application/json" };
    headers.authorization = `Bearer ${this.env.READER_TOKEN}`;
    return super.send(path, { ...init, headers });
  }

  // Without this, a page would quietly come back without its text after Chrome has crashed.
  // Pages that arrive together share one check, so none can stop a reader that was just restarted.
  checked() {
    this.checking ??= this.check().finally(() => (this.checking = undefined));
    return this.checking;
  }

  async check() {
    await this.ready();
    const { container } = this.ctx;
    try {
      const check = await container.exec(["healthcheck.sh"], {
        env: { CHECK_ONLY: "1", FIRECRAWL_LOCAL_TOKEN: this.env.READER_TOKEN },
        signal: AbortSignal.timeout(15_000),
      });
      if ((await check.output()).exitCode === 0) return;
    } catch (error) {
      console.error(`could not check the reader: ${error}`);
    }
    if (container.running) await container.destroy();
    this.healthy = false;
    await this.ready();
  }

  async fetch(request) {
    const body = await request.text();
    await this.checked();
    return this.send("/v2/scrape", { method: "POST", body });
  }
}

// What the API reaches at http://reader.internal. It can ask for a page and nothing else.
export class ReaderGateway extends WorkerEntrypoint {
  fetch(request) {
    const allowed = request.method === "POST" && new URL(request.url).pathname === "/v2/scrape";
    if (!allowed || !same(request, this.env.READER_TOKEN)) return new Response(null, { status: 403 });
    return this.env.READER.getByName("one").fetch(request);
  }
}

function same(request, token) {
  const encoder = new TextEncoder();
  const given = encoder.encode(request.headers.get("authorization") ?? "");
  const wanted = encoder.encode(`Bearer ${token}`);
  if (!token || given.byteLength !== wanted.byteLength) return false;
  return crypto.subtle.timingSafeEqual(given, wanted);
}

export default {
  async scheduled(_event, env) {
    // Said here, because the log of the object can show up many minutes later.
    const { exitCode, said } = await env.API.getByName("one").updatePrices();
    console.log(`prices, exit code ${exitCode}\n${said}`);
    if (exitCode !== 0) throw new Error(`the price job ended with exit code ${exitCode}`);
  },

  async fetch(request, env) {
    if (!same(request, env.API_TOKEN)) return new Response("Not allowed", { status: 401 });
    if (!new URL(request.url).pathname.startsWith("/api/")) return new Response(null, { status: 404 });
    try {
      return await env.API.getByName("one").fetch(request);
    } catch (error) {
      console.error(String(error));
      return Response.json({ detail: "The service could not start. Try again." }, { status: 503 });
    }
  },
};
