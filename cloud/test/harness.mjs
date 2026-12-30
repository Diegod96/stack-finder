// Runs the real Worker code in this process, with stand-ins for what Cloudflare provides.
// No network, account or Docker. This is the only place that opens the gate, and it is not deployed.
import { createServer } from "node:http";
import { createHash, generateKeyPairSync, randomUUID, sign, timingSafeEqual } from "node:crypto";
import { scheduler as nodeScheduler } from "node:timers/promises";
import { create } from "../src/worker.js";

// Two things that Cloudflare has and Node does not.
crypto.subtle.timingSafeEqual ??= timingSafeEqual;
globalThis.scheduler ??= nodeScheduler;

export class DurableObject {
  constructor(ctx, env) {
    Object.assign(this, { ctx, env });
  }
}
export class WorkerEntrypoint extends DurableObject {}

const keys = generateKeyPairSync("rsa", { modulusLength: 2048 }); // made anew each time
const encode = (value) => Buffer.from(JSON.stringify(value)).toString("base64url");

export const settings = {
  API_TOKEN: "from-next",
  API_INTERNAL_TOKEN: "from-worker",
  READER_TOKEN: "for-reader",
  DATABASE_URL: "postgresql://test.invalid/none",
  ANTHROPIC_API_KEY: "model-key",
  CLERK_SECRET_KEY: "clerk-key",
  CLERK_JWT_KEY: keys.publicKey.export({ type: "spki", format: "pem" }),
  CLERK_ISSUER: "https://clerk.test.invalid",
  CLERK_AUDIENCE: "stack-finder",
  APP_ORIGIN: "http://localhost:44433",
  STACK_FINDER_BUILD_ID: "build-1",
  DELETION_LEDGER_JSON: '{"databases":[],"deletions":[],"charges":[]}',
};

// A session token as in the contract. Pass other claims, header fields or a key to spoil it.
export function token(claims = {}, header = {}, key = keys.privateKey) {
  const now = Math.floor(Date.now() / 1000);
  const all = {
    v: 2,
    iss: settings.CLERK_ISSUER,
    aud: settings.CLERK_AUDIENCE,
    azp: settings.APP_ORIGIN,
    sub: "user_a",
    sid: "sess_a",
    iat: now,
    nbf: now,
    exp: now + 60,
    ...claims,
  };
  const head = { alg: "RS256", typ: "JWT", cat: "cl_B7d4PD111AAA", kid: "test", ...header };
  const signed = `${encode(head)}.${encode(all)}`;
  return `${signed}.${sign("sha256", Buffer.from(signed), key).toString("base64url")}`;
}

// One named object: its storage and container outlive the object itself, as on Cloudflare.
class Place {
  data = new Map();
  alarmAt = null;
  events = []; // everything that costs money or time, in order
  sent = []; // requests that reached the process inside
  starts = [];
  execs = [];
  inspections = 0;

  constructor(world, name, Class) {
    Object.assign(this, { world, name, Class });
    const place = this;
    // On Cloudflare both ways of asking see the same things too.
    const kv = {
      get: (key) => structuredClone(place.data.get(key)),
      put: (key, value) => void place.data.set(key, structuredClone(value)),
      delete: (key) => place.data.delete(key),
      list: ({ prefix = "" } = {}) =>
        [...place.data].filter(([key]) => key.startsWith(prefix)).sort(([a], [b]) => (a < b ? -1 : 1)),
    };
    this.storage = {
      kv,
      // All of it or nothing, and nobody else in between.
      transactionSync(work) {
        const before = new Map(place.data);
        try {
          return work();
        } catch (error) {
          place.data.clear();
          for (const [key, value] of before) place.data.set(key, value);
          throw error;
        }
      },
      get: async (key) => kv.get(key),
      put: async (key, value) => kv.put(key, value),
      delete: async (key) => kv.delete(key),
      getAlarm: async () => place.alarmAt,
      setAlarm: async (at) => void (place.alarmAt = at),
      deleteAlarm: async () => void (place.alarmAt = null),
      sync: async () => {},
    };
    this.container = {
      running: false,
      images: world.images,
      start(options) {
        if (this.running) throw new Error("already running");
        place.events.push("start");
        place.starts.push(options);
        place.info = { image: options.image, labels: options.labels ?? {} };
        this.running = true;
      },
      async inspect() {
        place.inspections += 1;
        return this.running ? place.info : null;
      },
      async destroy() {
        place.events.push("destroy");
        if ([true, name].includes(world.destroyFails)) throw new Error("could not stop it");
        this.running = false;
      },
      async setInactivityTimeout(ms) {
        place.events.push(`stay ${ms}`);
      },
      async interceptOutboundHttp(host, to) {
        place.outbound = { host, to };
      },
      async exec(command, options) {
        if (!this.running) throw new Error("not running");
        place.events.push("exec");
        place.execs.push({ command, options });
        const exitCode = world.exitCode;
        return { exitCode: Promise.resolve(exitCode), output: async () => ({ exitCode }) };
      },
      getTcpPort: () => ({
        fetch: async (url, init) => {
          const request = new Request(url, init);
          place.sent.push(request.clone());
          return world[name](request, place);
        },
      }),
    };
  }

  // The object, made again if it was lost.
  async object() {
    if (!this.live) {
      const ctx = {
        storage: this.storage,
        container: this.container,
        exports: { ReaderGateway: "ReaderGateway" },
      };
      this.live = new this.Class(ctx, this.world.env);
    }
    return this.live;
  }

  lose() {
    this.live = undefined;
  }

  // Delivers the alarm if it is due. `late` delivers one that was queued or is being repeated.
  async ring({ late = false } = {}) {
    if (!late) {
      if (this.alarmAt === null || this.alarmAt > Date.now()) return false;
      this.alarmAt = null;
    }
    const seen = this.data.get("capacity")?.seen;
    await (await this.object()).alarm();
    // The cross-layer tests move the clock for this one call and then put it back. A clock that does
    // that is refused, rightly, so there the time of this call is forgotten.
    const book = this.data.get("capacity");
    if (this.world.clockGoesBack && book && seen) this.data.set("capacity", { ...book, seen });
    return true;
  }
}

const MINUTE = 60_000;
const DAY = 24 * 60 * MINUTE;
// Made-up approvals, for this month and the next, with room for a month of prices. Not real ones: there
// are none, and index.js passes none.
export function approvals(change = {}) {
  const now = new Date();
  const start = (months) => Date.UTC(now.getUTCFullYear(), now.getUTCMonth() + months);
  return [0, 1].map((month) => ({
    from: start(month),
    to: start(month + 1),
    revision: 1,
    limits: { gib: 3600, vcpu: 1800, gb: 12_000, cost: 30_000_000 },
    price: { api: 31 * 16, reader: 31 * 15 },
    rates: { gib: 1500, vcpu: 12_000, gb: 42 },
    meteredAt: Math.floor(Date.now() / DAY) * DAY,
    used: { gib: 0, vcpu: 0, gb: 0, cost: 0 },
    others: { gib: 0, vcpu: 0, gb: 0, cost: 0 },
    ...change,
  }));
}

// `API` and `READER` answer for the two processes. Give `apiUrl` to use a real local API instead.
export function offline({ env = {}, open = true, apiUrl } = {}) {
  const world = {
    env: { ...settings, ...env },
    images: { api: "api@sha256:1", reader: "reader@sha256:1" },
    build: "build-1", // what the API image says it is
    ownership: 1,
    unfinished: [],
    exitCode: 0,
    clockGoesBack: Boolean(apiUrl),
    periods: () => approvals(),
    owner: "a".repeat(32),
    started: new Map(), // the runs the API has saved, by their key
    async API(request) {
      const { pathname, search } = new URL(request.url);
      if (apiUrl) {
        const { method, headers } = request;
        const body = method === "GET" ? undefined : await request.arrayBuffer();
        return fetch(apiUrl + pathname + search, { method, headers, body, redirect: "manual" });
      }
      if (request.headers.get("authorization") !== `Bearer ${this.env.API_INTERNAL_TOKEN}`) {
        return Response.json({ detail: "Not allowed" }, { status: 401 });
      }
      if (pathname === "/api/health") {
        return Response.json({ build: this.build, ownership: this.ownership });
      }
      if (pathname === "/api/unfinished-runs") return Response.json(this.unfinished);
      if (pathname === "/api/run-preflight") return this.preflight(request);
      return this.reply(request);
    },
    async preflight(request) {
      const digest = createHash("sha256").update(Buffer.from(await request.arrayBuffer())).digest("hex");
      const existing = this.started.has(request.headers.get("idempotency-key"));
      return Response.json({ owner: this.owner, digest, existing });
    },
    // A run's id as the API makes it.
    reply: ({ url }) =>
      url.endsWith("/api/runs")
        ? Response.json({ id: randomUUID().replaceAll("-", "") }, { status: 202 })
        : Response.json({ ok: true }),
    async READER(request) {
      const { pathname } = new URL(request.url);
      return Response.json(pathname === "/health" ? { status: "ok" } : { markdown: "a page" });
    },
  };
  const made = create(DurableObject, WorkerEntrypoint, { open, periods: () => world.periods() });
  for (const [name, Class] of [["API", made.Api], ["READER", made.Reader]]) {
    const place = new Place(world, name, Class);
    world[name.toLowerCase()] = place;
    const call = (method) => async (...given) => (await place.object())[method](...given);
    world.env[name] = {
      getByName(id) {
        if (id !== "one") throw new Error(`no object is called ${id}`);
        const names = ["fetch", "updatePrices", "lend", "halt", "stuck", "unstuck"];
        return Object.fromEntries(names.map((name) => [name, call(name)]));
      },
    };
  }
  // Starts the API and has it prove its build. A call to `fetch` never does, so do this first, and
  // again after `api.lose()` or when its container stopped.
  world.prepare = async () => (await world.api.object()).wake("other", { api: 8 * MINUTE }, 4 * MINUTE);
  world.fetch = (request) => made.handlers.fetch(request, world.env);
  // `scheduledTime` is what Cloudflare gives with its trigger.
  world.scheduled = (scheduledTime = Date.now()) => made.handlers.scheduled({ scheduledTime }, world.env);
  world.gateway = (request) => new made.ReaderGateway({}, world.env).fetch(request);
  return world;
}

// The same Worker on a local port, for the page's own proxy to call. Port 0 picks a free one.
export async function listen(world, port = 0) {
  const server = createServer(async (incoming, outgoing) => {
    const { method, headers } = incoming;
    // A refused body must not close the connection before the answer is out.
    const pieces = incoming.iterator({ destroyOnReturn: false });
    const body = ["GET", "HEAD"].includes(method) ? undefined : ReadableStream.from(pieces);
    const url = new URL(incoming.url, "http://worker");
    const response = await world.fetch(new Request(url, { method, headers, body, duplex: "half" }));
    outgoing.writeHead(response.status, Object.fromEntries(response.headers));
    outgoing.end(Buffer.from(await response.arrayBuffer()));
    incoming.resume();
  });
  await new Promise((done) => server.listen(port, "127.0.0.1", done));
  return { url: `http://127.0.0.1:${server.address().port}`, close: () => server.close() };
}
