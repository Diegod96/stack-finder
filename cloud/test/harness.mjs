// Runs the real Worker code in this process, with stand-ins for what Cloudflare provides.
// No network, account or Docker. This is the only place that opens the gate, and it is not deployed.
import { createServer } from "node:http";
import { generateKeyPairSync, sign, timingSafeEqual } from "node:crypto";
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
    this.storage = {
      get: async (key) => structuredClone(place.data.get(key)),
      put: async (key, value) => void place.data.set(key, structuredClone(value)),
      delete: async (key) => place.data.delete(key),
      setAlarm: async (at) => void (place.alarmAt = at),
      deleteAlarm: async () => void (place.alarmAt = null),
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
        if (world.destroyFails) throw new Error("could not stop it");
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
    await (await this.object()).alarm();
    return true;
  }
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
      return this.reply(request);
    },
    reply: ({ url }) => Response.json({ ok: true }, { status: url.endsWith("/api/runs") ? 202 : 200 }),
    async READER(request) {
      const { pathname } = new URL(request.url);
      return Response.json(pathname === "/health" ? { status: "ok" } : { markdown: "a page" });
    },
  };
  const made = create(DurableObject, WorkerEntrypoint, { open });
  for (const [name, Class] of [["API", made.Api], ["READER", made.Reader]]) {
    const place = new Place(world, name, Class);
    world[name.toLowerCase()] = place;
    const call = (method) => async (...given) => (await place.object())[method](...given);
    world.env[name] = {
      getByName(id) {
        if (id !== "one") throw new Error(`no object is called ${id}`);
        return { fetch: call("fetch"), updatePrices: call("updatePrices"), isVerified: call("isVerified") };
      },
    };
  }
  // Starts the API and has it prove its build. A call to `fetch` never does, so do this first, and
  // again after `api.lose()` or when its container stopped.
  world.prepare = async () => (await world.api.object()).ready();
  world.fetch = (request) => made.handlers.fetch(request, world.env);
  world.scheduled = () => made.handlers.scheduled({}, world.env);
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
