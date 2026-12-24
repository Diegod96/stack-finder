// Runs the API and the page reader, one container each. Both sleep when nobody uses them.
// Only requests with API_TOKEN get in, and only the API can call the reader.
import { DurableObject, WorkerEntrypoint } from "cloudflare:workers";

const RUNS_PER_DAY = 20; // each run may also spend up to its own limit on AI
const CHECK_EVERY_MS = 30_000;
const GIVE_UP_AFTER_MS = 60 * 60_000; // so a stuck run cannot keep a container awake for ever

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

  options() {
    const env = {
      DATABASE_URL: this.env.DATABASE_URL,
      FIRECRAWL_LOCAL_URL: "http://reader.internal",
      FIRECRAWL_LOCAL_TOKEN: this.env.READER_TOKEN,
    };
    if (this.env.ANTHROPIC_API_KEY) env.ANTHROPIC_API_KEY = this.env.ANTHROPIC_API_KEY;
    const serve = "exec uvicorn stack_finder.app:app --host 0.0.0.0 --port 8000";
    return {
      image: this.ctx.container.images.api,
      instance: { vcpu: 1, memoryMib: 1024, diskMb: 4000 },
      entrypoint: [...FEWER_RIGHTS, "sh", "-c", `stack-finder migrate && ${serve}`],
      env,
    };
  }

  beforeStart() {
    return this.ctx.container.interceptOutboundHttp(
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
    await this.ready();
    const headers = new Headers();
    const type = request.headers.get("content-type");
    if (type) headers.set("content-type", type);
    const body = request.body ? await request.arrayBuffer() : undefined;
    const response = await this.send(pathname + search, { method: request.method, headers, body });
    if (starts && response.status === 202) await this.follow(await response.clone().json());
    return response;
  }

  async mayStart() {
    const day = new Date().toISOString().slice(0, 10);
    const today = await this.ctx.storage.get("today");
    const count = today?.day === day ? today.count : 0;
    if (count >= RUNS_PER_DAY) return false;
    await this.ctx.storage.put("today", { day, count: count + 1 });
    return true;
  }

  // The API answers before a run is over. Look in on it until it is, so the container stays
  // awake, and comes back if it stopped. The API goes on with unfinished runs when it starts.
  async follow(run) {
    await this.ctx.storage.put(`run:${run.id}`, Date.now());
    await this.ctx.storage.setAlarm(Date.now() + CHECK_EVERY_MS);
  }

  async alarm() {
    const runs = await this.ctx.storage.list({ prefix: "run:" });
    let open = 0;
    for (const [key, since] of runs) {
      let over = Date.now() - since > GIVE_UP_AFTER_MS;
      if (over) console.error(`${key} took too long`);
      try {
        if (!over) {
          await this.ready();
          const response = await this.send(`/api/runs/${key.slice(4)}`);
          const run = await response.json();
          over = response.status === 404 || (response.ok && run.status !== "running");
        }
      } catch (error) {
        console.error(`could not check ${key}: ${error}`);
      }
      if (over) await this.ctx.storage.delete(key);
      else open++;
    }
    if (open) await this.ctx.storage.setAlarm(Date.now() + CHECK_EVERY_MS);
  }
}

export class Reader extends Service {
  port = 3002;
  host = "reader:3002"; // the name it was told to accept
  health = "/health";
  idleMs = 60_000;

  options() {
    // Bash stays first in line, so the container ends when healthcheck.sh stops the reader.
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

  async scrape(body) {
    await this.ready();
    // Without this, a page would quietly come back without its text after Chrome has crashed.
    const check = await this.ctx.container.exec(["healthcheck.sh"], {
      env: { FIRECRAWL_LOCAL_TOKEN: this.env.READER_TOKEN },
    });
    if ((await check.output()).exitCode !== 0 || !this.ctx.container.running) {
      this.healthy = false;
      await this.ctx.container.destroy();
      await this.ready();
    }
    return this.send("/v2/scrape", { method: "POST", body });
  }

  async fetch(request) {
    return this.scrape(await request.text());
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
