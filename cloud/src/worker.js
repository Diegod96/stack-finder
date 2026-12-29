// Runs the API and the page reader, one container each. Both sleep when nobody uses them.
// Only calls that pass admit.js get in, and only the API can call the reader.
// No person's call starts a container: only the API can say who is a member, and it may be asleep.
import { admit, answer, configured, noCapacity, Refusal, same } from "./admit.js";

const RUNS_PER_DAY = 20; // each run may also spend up to its own limit on AI
const CHECK_EVERY_MS = 30_000;
const PRICES_MAY_TAKE_MS = 14 * 60_000; // Cloudflare ends a scheduled job after 15 minutes
const MOST_FAILURES = 20; // in a row. Then the runs wait until something else starts the API
const RUN_ID = /^[0-9a-f]{12}4[0-9a-f]{3}[89ab][0-9a-f]{15}$/; // uuid4().hex, from workflow/runs.py
const OWNERSHIP = 1; // the rules about whose data is whose that the API must follow

// Cloudflare starts processes with more rights than compose.app.yaml does. Give them up first.
const FEWER_RIGHTS = [
  "setpriv",
  "--no-new-privs",
  "--bounding-set=-all",
  "--inh-caps=-all",
  "--ambient-caps=-all",
];

// index.js passes Cloudflare's own two classes, and the tests pass stand-ins.
export function create(DurableObject, WorkerEntrypoint, { open }) {
  const isOpen = (env) => open === true && configured(env);
  const mustBeOpen = (env) => {
    if (!isOpen(env)) throw noCapacity("Stack Finder is closed");
  };

  class Service extends DurableObject {
    // For our own work only, never for a person's call. Those that arrive together share one start.
    ready() {
      this.starting ??= this.start().finally(() => (this.starting = undefined));
      return this.starting;
    }

    // Starts the container if needed. Either way it must prove what it is before it gets any work.
    // One that was left from another release is replaced, once.
    async start() {
      mustBeOpen(this.env);
      const { container, storage } = this.ctx;
      if (this.isWarm()) return;
      this.healthy = false;
      if (container.running) {
        const right = await this.prove();
        if (right) return;
        if (right === undefined) throw new Error(`${this.constructor.name} does not answer`);
        await container.destroy();
      }

      const build = this.env.STACK_FINDER_BUILD_ID;
      if ((await storage.get("refused")) === build) {
        throw new Error(`${this.constructor.name} is not the right build`);
      }
      await this.beforeStart?.();
      container.start({ enableInternet: true, labels: { build }, ...this.options() });
      // Not `monitor()`: waiting on it keeps this object, and so the container, awake for longer.
      await container.setInactivityTimeout(this.idleMs);
      const right = await this.prove();
      if (right === false) {
        await storage.put("refused", build); // starting it again would only cost more
        await container.destroy();
      }
      if (!right) throw new Error(`${this.constructor.name} did not start`);
    }

    // It runs, and has proved what it is to this very object. Asks and changes nothing.
    isWarm() {
      return this.ctx.container.running && this.healthy === true;
    }

    // A new object starts without a timeout, so set it again. Only what proved itself gets the time.
    async prove() {
      const right = await this.identify();
      if (right) {
        this.healthy = true;
        await this.ctx.container.setInactivityTimeout(this.idleMs);
      }
      return right;
    }

    // true: it is this release. false: it is something else. undefined: it never answered.
    async identify() {
      const { container } = this.ctx;
      const { image } = this.options();
      for (let tries = 0; tries < 120 && container.running; tries++) {
        try {
          const info = await container.inspect();
          // The image is empty until it has started.
          if (info?.image) {
            if (info.image !== image) return false;
            if (info.labels?.build !== this.env.STACK_FINDER_BUILD_ID) return false;
            const response = await this.send(this.health, { signal: AbortSignal.timeout(2000) });
            const said = await response.text();
            if (response.ok) return this.isRight(said);
            if ([401, 403].includes(response.status)) return false; // it has another password
          }
        } catch {
          // Not listening yet.
        }
        await scheduler.wait(250);
      }
    }

    send(path, init) {
      const url = `http://${this.host}${path}`;
      return this.ctx.container.getTcpPort(this.port).fetch(url, { ...init, redirect: "manual" });
    }
  }

  class Api extends Service {
    port = 8000;
    host = "api";
    health = "/api/health";
    idleMs = 120_000;

    // The build comes from the image itself. Never pass it in `env`, or every image looks right.
    isRight(said) {
      try {
        const { build, ownership } = JSON.parse(said);
        return build === this.env.STACK_FINDER_BUILD_ID && ownership === OWNERSHIP;
      } catch {
        return false;
      }
    }

    // All that the price job needs.
    priceSettings() {
      const env = {
        DATABASE_URL: this.env.DATABASE_URL,
        FIRECRAWL_LOCAL_URL: "http://reader.internal",
        FIRECRAWL_LOCAL_TOKEN: this.env.READER_TOKEN,
      };
      if (this.env.ANTHROPIC_API_KEY) env.ANTHROPIC_API_KEY = this.env.ANTHROPIC_API_KEY;
      return env;
    }

    options() {
      const env = this.priceSettings();
      // `configured` has checked that they are all there.
      for (const name of [
        "API_INTERNAL_TOKEN",
        "APP_ORIGIN",
        "CLERK_AUDIENCE",
        "CLERK_ISSUER",
        "CLERK_JWT_KEY",
        "CLERK_SECRET_KEY",
      ]) {
        env[name] = this.env[name];
      }
      // An access log would hold the ids and questions in every address.
      const serve = "uvicorn stack_finder.app:app --host 0.0.0.0 --port 8000 --no-access-log";
      return {
        image: this.ctx.container.images.api,
        instance: { vcpu: 1, memoryMib: 1024, diskMb: 4000 },
        entrypoint: [...FEWER_RIGHTS, ...serve.split(" ")],
        env,
      };
    }

    async beforeStart() {
      await this.lookLater(); // it goes on with unfinished runs when it starts
      await this.ctx.container.interceptOutboundHttp(
        "reader.internal",
        this.ctx.exports.ReaderGateway,
      );
    }

    // The only place that sends anything to the API, so nothing reaches it without our own proof.
    send(path, { headers, ...init }) {
      const authorization = `Bearer ${this.env.API_INTERNAL_TOKEN}`;
      return super.send(path, { ...init, headers: { ...headers, authorization } });
    }

    fetch(request) {
      return answer(async () => {
        mustBeOpen(this.env);
        // Checked again here: during a deploy the call can come from an older version of the Worker.
        const { path, ...init } = await admit(request, this.env, this.env.API_INTERNAL_TOKEN);
        this.mustBeWarm(); // before anything is counted, asked or planned
        const starts = init.method === "POST" && new URL(request.url).pathname === "/api/runs";
        if (starts && !(await this.mayStart())) {
          throw new Refusal(
            429,
            `Only ${RUNS_PER_DAY} runs can be started in a day. Try again tomorrow.`,
          );
        }
        this.mustBeWarm(); // it can have stopped, or be replaced, while we counted
        let status; // stays empty when no answer came
        try {
          const response = await this.send(path, init);
          ({ status } = response);
          return await onlyJson(response);
        } finally {
          // 202: a run was accepted, and that is saved. 4xx: none was. Anything else is unclear, or
          // could not go on after a restart, so look, but wake nothing.
          const refused = status >= 400 && status < 500;
          if (starts && !refused) await this.lookLater({ owed: status === 202 });
        }
      });
    }

    mustBeWarm() {
      if (!this.isWarm()) throw noCapacity("The service is not running. Try again later.");
    }

    // The daily job. If it is cut off, tomorrow's run catches up. Its words stay out of the log,
    // because they can hold addresses.
    async updatePrices() {
      const signal = AbortSignal.timeout(PRICES_MAY_TAKE_MS); // starting the container counts too
      await this.ready();
      const command = [...FEWER_RIGHTS, "stack-finder", "prices", "run"];
      const quiet = { stdout: "ignore", stderr: "ignore" };
      try {
        const env = this.priceSettings();
        return await (await this.ctx.container.exec(command, { env, signal, ...quiet })).exitCode;
      } catch {
        throw new Error("the price job did not finish");
      }
    }

    // Is the API that runs one that has proved itself? Never starts or stops anything.
    // An API that has just started goes on with its runs at once, so this waits for its proof.
    async isVerified() {
      if (!isOpen(this.env) || !this.ctx.container.running) return false;
      return this.isWarm() || (await this.prove()) === true;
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
    //
    // The plan is stored, because an object can be lost at any time:
    //   at        when to look. An alarm that comes earlier is an old one
    //   asked     when a look was last asked for. A run that was unclear then may show up a bit later
    //   owed      when we last knew of a run that is not over. Only this lets a look start the API
    //   failures  in a row
    async plan() {
      const plan = await this.ctx.storage.get("looking");
      return plan?.build === this.env.STACK_FINDER_BUILD_ID ? plan : { failures: 0 };
    }

    async setPlan(plan) {
      await this.ctx.storage.put("looking", { ...plan, build: this.env.STACK_FINDER_BUILD_ID });
      await this.ctx.storage.setAlarm(plan.at);
    }

    // Never puts off a look that is planned. What is not `owed` leaves what was known as it is.
    async lookLater({ owed = false } = {}) {
      const plan = await this.plan();
      const now = Date.now();
      plan.at ??= now + CHECK_EVERY_MS;
      await this.setPlan({ ...plan, asked: now, ...(owed && { owed: now, failures: 0 }) });
    }

    async alarm() {
      if (!isOpen(this.env)) return;
      const { storage, container } = this.ctx;
      const { at, owed } = await this.plan();
      const began = Date.now();
      if (at === undefined) return;
      if (at > began) return storage.setAlarm(at); // in case the one that came was the only one
      if (!owed && !container.running) return storage.delete("looking");

      let unfinished;
      try {
        if (owed) await this.ready();
        else if (!(await this.isVerified())) throw new Error("not the right build, or no answer");
        const signal = AbortSignal.timeout(10_000);
        const response = await this.send("/api/unfinished-runs", { signal });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const said = await response.json();
        // This list can give the right to start the API, so one wrong entry spoils all of it.
        const isRun = (id) => typeof id === "string" && RUN_ID.test(id);
        if (!Array.isArray(said) || !said.every(isRun)) throw new Error("not a list of runs");
        unfinished = said.length;
      } catch {
        console.error("could not check on the runs");
      }

      const plan = await this.plan(); // it can have changed while we asked
      const now = Date.now();
      if (unfinished === undefined) plan.failures += 1;
      else {
        plan.failures = 0;
        if (unfinished) plan.owed = now;
        // None are left, unless one was accepted after we asked.
        else if (!(plan.owed >= began)) delete plan.owed;
      }
      const goOn = unfinished === undefined || plan.owed || plan.asked + CHECK_EVERY_MS > now;
      if (goOn && plan.failures < MOST_FAILURES) await this.setPlan({ ...plan, at: now + CHECK_EVERY_MS });
      else {
        await storage.delete("looking");
        await storage.deleteAlarm();
      }
    }
  }

  class Reader extends Service {
    port = 3002;
    host = "reader:3002"; // the name it was told to accept
    health = "/health";
    idleMs = 60_000;

    // It cannot say which build it is. Its image and label can, and it took our password.
    isRight() {
      return true;
    }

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
      } catch {
        console.error("could not check the reader");
      }
      if (container.running) await container.destroy();
      this.healthy = false;
      await this.ready();
    }

    // It can ask for a page and nothing else. Checked here, because during a deploy the call can
    // come through the gateway of an older version.
    async fetch(request) {
      const { env } = this;
      const allowed =
        request.method === "POST" &&
        new URL(request.url).pathname === "/v2/scrape" &&
        same(request, env.READER_TOKEN) &&
        (await env.API.getByName("one").isVerified());
      if (!allowed) return new Response(null, { status: 403 });
      const body = await request.text();
      await this.checked();
      return this.send("/v2/scrape", { method: "POST", body });
    }
  }

  // What the API reaches at http://reader.internal.
  class ReaderGateway extends WorkerEntrypoint {
    fetch(request) {
      // Here too, because the reader can also be the older one, which does not check.
      if (!isOpen(this.env)) return new Response(null, { status: 403 });
      return this.env.READER.getByName("one").fetch(request);
    }
  }

  const handlers = {
    async scheduled(_event, env) {
      if (!isOpen(env)) return;
      const exitCode = await env.API.getByName("one").updatePrices();
      console.log(`prices, exit code ${exitCode}`);
      if (exitCode !== 0) throw new Error(`the price job ended with exit code ${exitCode}`);
    },

    fetch(request, env) {
      return answer(async () => {
        mustBeOpen(env);
        const { path, headers, ...init } = await admit(request, env, env.API_TOKEN);
        headers.authorization = `Bearer ${env.API_INTERNAL_TOKEN}`;
        const url = new URL(path, "http://api");
        return env.API.getByName("one").fetch(new Request(url, { ...init, headers }));
      });
    },
  };

  return { Api, Reader, ReaderGateway, handlers };
}

// The API only ever answers with JSON. Its redirects, crashes and other headers stay inside.
// Its 503 goes on, because it says what to do, such as when Clerk cannot be asked.
async function onlyJson(response) {
  const { status, headers, body } = response;
  const isJson = /^application\/json\b/.test(headers.get("content-type") ?? "");
  if (!isJson || status < 200 || (status > 299 && status < 400) || (status > 499 && status !== 503)) {
    await body?.cancel();
    throw new Refusal(502, "The service failed. Try again.");
  }
  return new Response(body, {
    status,
    headers: { "content-type": "application/json", "cache-control": "no-store" },
  });
}
