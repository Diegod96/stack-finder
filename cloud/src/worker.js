// Runs the API and the page reader, one container each. Both sleep when nobody uses them.
// Only calls that pass admit.js get in, and only the API can call the reader.
// No person's call starts a container: only the API can say who is a member, and it may be asleep.
// No container runs for a minute that capacity.js has not set aside first, in the API object's storage.
import { admit, answer, configured, noCapacity, Refusal, same } from "./admit.js";
import { check, forget, reserve, stopped } from "./capacity.js";

const MINUTE = 60_000; // also how long before its end a container is stopped, as in capacity.js
const CHECK_EVERY_MS = 30_000;
const PRICES_MAY_TAKE_MS = 14 * MINUTE; // Cloudflare ends a scheduled job after 15 minutes

// How long each may be awake from now, with starting, idling and stopping. The reader ends first.
const FOR_PRICES = { api: 16 * MINUTE, reader: 15 * MINUTE };
const FOR_A_RUN = { api: 63 * MINUTE, reader: 62 * MINUTE }; // the API ends any run after an hour
const FOR_A_WHILE = { api: 8 * MINUTE, reader: 7 * MINUTE }; // anything else, and again while it goes on
// When to ask for more. ALL: now, and take nothing less. NONE: never, only ask if this may still go on.
const [ALL, SOON, NONE] = [Infinity, 4 * MINUTE, 0];

// What the page is told when a start is refused by capacity.js. Any other reason is a lack of time.
const NO_START = {
  key_conflict: [409, "This start was already used for something else. Start again."],
  owner_gone: [403, "Not allowed"],
  day_limit: [429, "No more runs can be started today. Try again tomorrow."],
  member_limit: [429, "You cannot start more runs today. Try again tomorrow."],
};
const OWNER = /^[0-9a-f]{32}$/; // a member's id in the database
const DIGEST = /^[0-9a-f]{64}$/;

// What the API may ask the reader for, and what for. Only the price job is told the second address.
const PAGES = { __proto__: null, "/v2/scrape": "other", "/prices/v2/scrape": "price" };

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

// index.js passes Cloudflare's own two classes, and the tests pass stand-ins. `periods` gives the approved
// limits and the newest metering, as capacity.js wants them. Without it nothing is approved.
export function create(DurableObject, WorkerEntrypoint, { open, periods = () => [] }) {
  const isOpen = (env) => open === true && configured(env);
  const mustBeOpen = (env) => {
    if (!isOpen(env)) throw noCapacity("Stack Finder is closed");
  };

  // What a call for a page may use: the reader's time that is paid for, or the status to refuse it with.
  async function timeForPage(request, env) {
    const use = request.method === "POST" && PAGES[new URL(request.url).pathname];
    if (!isOpen(env) || !use || !same(request, env.READER_TOKEN)) return { status: 403 };
    return env.API.getByName("one").lend(use);
  }

  class Service extends DurableObject {
    // How long this container may still work. Asked right before each thing it does.
    left() {
      const left = this.stopBy() - Date.now();
      if (!(left > 0)) throw noCapacity("The service has no time left. Try again later.");
      return left;
    }

    // Stops it, whatever it does. Only true when it is certainly gone.
    async halt() {
      const { container } = this.ctx;
      this.healthy = false;
      try {
        if (container.running) await container.destroy();
      } catch {
        console.error(`${this.constructor.name} could not be stopped`);
      }
      return !container.running;
    }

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

      await this.mustBeWanted();
      await this.beforeStart?.();
      const build = this.env.STACK_FINDER_BUILD_ID;
      this.left();
      container.start({ enableInternet: true, labels: { build }, ...this.options() });
      // Not `monitor()`: waiting on it keeps this object, and so the container, awake for longer.
      await this.stay();
      const right = await this.prove();
      if (right === false) {
        await storage.put("refused", build); // starting it again would only cost more
        await container.destroy();
      }
      if (!right) throw new Error(`${this.constructor.name} did not start`);
    }

    async mustBeWanted() {
      if ((await this.ctx.storage.get("refused")) === this.env.STACK_FINDER_BUILD_ID) {
        throw new Error(`${this.constructor.name} is not the right build`);
      }
    }

    // How long it stays awake when nobody asks anything.
    stay() {
      return this.ctx.container.setInactivityTimeout(Math.min(this.idleMs, this.left()));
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
        await this.stay();
      }
      return right;
    }

    // true: it is this release. false: it is something else. undefined: it never answered.
    async identify() {
      const { container } = this.ctx;
      const { image } = this.options();
      for (let tries = 0; tries < 120 && container.running; tries++) {
        this.left();
        try {
          const info = await container.inspect();
          // The image is empty until it has started.
          if (info?.image) {
            if (info.image !== image) return false;
            if (info.labels?.build !== this.env.STACK_FINDER_BUILD_ID) return false;
            const response = await this.send(this.health, { ms: 2000 });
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

    // Everything that is sent ends when the time does, or after `ms` if that is sooner.
    send(path, { ms = Infinity, ...init }) {
      const url = `http://${this.host}${path}`;
      const signal = AbortSignal.timeout(Math.min(ms, this.left()));
      return this.ctx.container.getTcpPort(this.port).fetch(url, { ...init, signal, redirect: "manual" });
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

    // --- The time that is paid for

    // capacity.js keeps this. Read from there, so that no copy can say something else after a crash.
    lease(name) {
      return this.ctx.storage.kv.get("capacity")?.leases[name];
    }

    stopBy() {
      const { epoch } = this.lease("api") ?? {};
      return check(this.ctx.storage, { now: Date.now(), instance: "api", epoch }).stopBy;
    }

    // Come before every start, question, extension and piece of work, each time with what it is for.
    // Sets time aside for the containers in `ahead` when less than `least` is left, or throws. Time
    // that is already set aside is asked for again, which costs nothing: it can have been for the
    // other use, or be no longer allowed.
    async cover(use, ahead, least, start) {
      await this.settle();
      const { storage } = this.ctx;
      const now = Date.now();
      const names = Object.keys(ahead);
      const allOpen = () => names.every((name) => this.lease(name)?.open);
      const ask = async (least) => {
        if (least === NONE && !allOpen()) return { ok: false, reason: "no_lease" };
        const until = {};
        for (const name of names) {
          const lease = this.lease(name);
          until[name] = lease?.open && lease.until - now >= least ? lease.until : now + ahead[name];
        }
        return reserve(storage, { now, use, until, periods: periods(), start });
      };
      let given = await ask(least);
      // No more, but what was paid for may still be used up.
      if (!given.ok && least === SOON && allOpen()) given = await ask(NONE);
      if (given.ok && least !== NONE) await this.arm(); // before anything runs on it
      const checks = Object.entries(given.leases ?? {}).map(([instance, { epoch }]) =>
        check(storage, { now: Date.now(), instance, epoch }),
      );
      const refused = [given, ...checks].find(({ ok }) => !ok);
      if (!refused) return given;
      console.error(`no time for ${use} work: ${[refused.reason, refused.about].filter(Boolean).join(" ")}`);
      if (NO_START[refused.reason]) throw new Refusal(...NO_START[refused.reason]);
      throw noCapacity("The service has no time left. Try again later.");
    }

    // Stops each container whose time is over, and says so in the book once it is certainly gone.
    // With `again`, also one that may no longer go on by the newest limits and metering.
    async settle({ again = false } = {}) {
      const { container, storage } = this.ctx;
      let failed = false;
      for (const name of ["api", "reader"]) {
        const { open = false, until, use, epoch } = this.lease(name) ?? {};
        // The API went to sleep by itself, and then nobody needs the reader. Or it runs unpaid.
        const differs = container.running ? name === "api" && !open : open;
        const mustStop = differs && isOpen(this.env) && (container.running || !this.waking);
        if (!open && !mustStop) continue;
        const now = Date.now();
        const mayGoOn = async () =>
          (await reserve(storage, { now, use, until: { [name]: until }, periods: periods() })).ok;
        if (!mustStop && now < until - MINUTE && (!again || (await mayGoOn()))) continue;
        try {
          const gone = await (name === "api" ? this.halt() : this.env.READER.getByName("one").halt(epoch));
          if (!gone) failed = true;
          else if (open) stopped(storage, { now: Date.now(), instance: name, epoch });
        } catch {
          failed = true;
        }
      }
      if (failed) throw noCapacity("The service is still stopping. Try again later.");
    }

    // This object has one alarm. It is for whichever comes first: a look at the runs, or a container
    // that must stop. One that could not be stopped is tried again soon.
    async arm() {
      const { storage } = this.ctx;
      const now = Date.now();
      const times = ["api", "reader"]
        .map((name) => this.lease(name))
        .filter((lease) => lease?.open)
        .map(({ until }) => (until - MINUTE > now ? until - MINUTE : now + CHECK_EVERY_MS));
      const { at } = isOpen(this.env) ? await this.plan() : {};
      if (at !== undefined) times.push(at);
      if (!times.length) return storage.deleteAlarm();
      const next = Math.min(...times);
      if ((await storage.getAlarm()) !== next) await storage.setAlarm(next);
    }

    // Starts the API, or goes on with the one that runs. The time comes first.
    async wake(use, ahead, least) {
      mustBeOpen(this.env);
      if (!this.ctx.container.running) await this.mustBeWanted();
      this.waking = (this.waking ?? 0) + 1; // so nobody takes its time for that of one that stopped
      try {
        await this.cover(use, ahead, least);
        await this.ready();
      } finally {
        this.waking -= 1;
      }
    }

    // For the reader and its gateway: until when it may work on a page, or the status to refuse with.
    // Only our own price job can ask for prices, and only while we know that it runs.
    async lend(use) {
      if (use === "price" && !this.pricing) return { status: 403 };
      try {
        if (!(await this.isVerified(use))) return { status: 403 };
        const { reader } = FOR_A_WHILE;
        return (await this.cover(use, { reader }, use === "price" ? NONE : SOON)).leases.reader;
      } catch (error) {
        if (error instanceof Refusal) return { status: 503 };
        throw error;
      }
    }

    // A member was deleted. For the operator's own tools, which do not exist yet: no address leads
    // here. The API must refuse them too, because this forgets them after 35 days.
    async forget(owner) {
      if (!OWNER.test(owner)) throw new Error("not the id of a member");
      const { ok, reason } = await forget(this.ctx.storage, { now: Date.now(), owner });
      if (!ok) throw new Error(`the member was not forgotten: ${reason}`);
    }

    // --- Calls

    fetch(request) {
      return answer(async () => {
        mustBeOpen(this.env);
        // Checked again here: during a deploy the call can come from an older version of the Worker.
        const { path, ...init } = await admit(request, this.env, this.env.API_INTERNAL_TOKEN);
        this.mustBeWarm(); // before anything is counted, asked or planned
        await this.cover("other", { api: FOR_A_WHILE.api }, NONE); // only a member gets more, see below
        this.mustBeWarm(); // it can have stopped, or be replaced, meanwhile
        const starts = init.method === "POST" && path.split("?")[0] === "/api/runs";
        let reservation;
        if (starts) {
          reservation = await this.claim(init);
          init.headers["x-stack-reservation"] = reservation;
          this.mustBeWarm();
        }
        let status; // stays empty when no answer came
        try {
          const response = await this.send(path, init);
          ({ status } = response);
          if (response.ok) await this.goOn();
          return await onlyJson(response);
        } finally {
          // 202: a run was accepted, and that is saved. 4xx: none was. Anything else is unclear, or
          // could not go on after a restart, so look, but wake nothing.
          const refused = status >= 400 && status < 500;
          const owed = status === 202 && reservation?.startsWith("new:");
          if (starts && !refused) await this.lookLater({ owed });
        }
      });
    }

    // The API let this person in, so it may stay awake for them. If not, it still ends on time.
    async goOn() {
      try {
        if (this.lease("api").until - Date.now() < SOON) await this.cover("other", { api: FOR_A_WHILE.api }, SOON);
      } catch {
        // They still get their answer.
      }
    }

    // Asks the API whose start this is, and takes one of the day's runs with all the time it can need.
    // What this returns is how the API knows: `new` may begin a run, `prior` can only find one.
    async claim({ headers, body }) {
      const response = await onlyJson(
        await this.send("/api/run-preflight", { method: "POST", headers, body }),
      );
      const said = await response.json().catch(() => null);
      if (response.status > 299) {
        const detail = typeof said?.detail === "string" ? said.detail : "This cannot be started";
        throw new Refusal(response.status, detail);
      }
      const { owner, digest, existing } = said ?? {};
      const isRight =
        response.status === 200 &&
        Object.keys(said ?? {}).length === 3 &&
        typeof owner === "string" &&
        OWNER.test(owner) &&
        typeof digest === "string" &&
        DIGEST.test(digest) &&
        typeof existing === "boolean";
      if (!isRight) throw new Refusal(502, "The service failed. Try again.");

      const start = { owner, key: headers["idempotency-key"], digest };
      const isNew = !existing && !(await this.cover("other", FOR_A_RUN, ALL, start)).replayed;
      if (isNew) return `new:${owner}:${digest}`;
      try {
        // An old start gives no time of its own.
        await this.cover("other", { api: FOR_A_WHILE.api }, NONE);
        this.mustBeWarm();
      } catch {
        // Not a lack of capacity to the page, or it would think that nothing began.
        throw new Refusal(503, "This may have started already. Try again later.");
      }
      return `prior:${owner}:${digest}`;
    }

    mustBeWarm() {
      if (!this.isWarm()) throw noCapacity("The service is not running. Try again later.");
    }

    // The daily job. If it is cut off, tomorrow's run catches up. Two that come together are one.
    updatePrices() {
      this.pricing ??= this.runPrices().finally(() => (this.pricing = undefined));
      return this.pricing;
    }

    // Its words stay out of the log, because they can hold addresses.
    async runPrices() {
      const end = Date.now() + PRICES_MAY_TAKE_MS; // starting the container counts too
      await this.wake("price", FOR_PRICES, ALL);
      await this.cover("price", FOR_PRICES, NONE);
      const signal = AbortSignal.timeout(Math.max(0, Math.min(end - Date.now(), this.left())));
      const command = [...FEWER_RIGHTS, "stack-finder", "prices", "run"];
      const quiet = { stdout: "ignore", stderr: "ignore" };
      try {
        const env = { ...this.priceSettings(), FIRECRAWL_LOCAL_URL: "http://reader.internal/prices" };
        return await (await this.ctx.container.exec(command, { env, signal, ...quiet })).exitCode;
      } catch {
        throw new Error("the price job did not finish");
      }
    }

    // Is the API that runs one that has proved itself? Never starts anything, or keeps it for longer.
    // An API that has just started goes on with its runs at once, so this waits for its proof.
    async isVerified(use) {
      if (!isOpen(this.env) || !this.ctx.container.running) return false;
      await this.cover(use, { api: FOR_A_WHILE.api }, NONE);
      return this.isWarm() || (await this.prove()) === true;
    }

    // --- Looking in on the runs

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
      await this.arm();
    }

    // Never puts off a look that is planned. What is not `owed` leaves what was known as it is.
    async lookLater({ owed = false } = {}) {
      const plan = await this.plan();
      const now = Date.now();
      plan.at ??= now + CHECK_EVERY_MS;
      await this.setPlan({ ...plan, asked: now, ...(owed && { owed: now, failures: 0 }) });
    }

    // Stopping comes first, and never waits for the gate to be open.
    async alarm() {
      await this.settle({ again: true }).catch(() => {}); // `arm` tries it again
      if (isOpen(this.env)) await this.look();
      await this.arm();
    }

    async look() {
      const { storage, container } = this.ctx;
      const { at, owed } = await this.plan();
      const began = Date.now();
      if (!(at <= began)) return; // this alarm was for something else, or is an old one
      if (!owed && !container.running) return storage.delete("looking");

      let unfinished;
      try {
        const { api } = FOR_A_WHILE;
        // A run that goes on will read pages. While it runs, those ask for their own time.
        if (owed) await this.wake("other", container.running ? { api } : FOR_A_WHILE, SOON);
        else if (!(await this.isVerified("other"))) throw new Error("not the right build, or no answer");
        const response = await this.send("/api/unfinished-runs", { ms: 10_000 });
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
      // No list can also mean that the API has a run it cannot decide on yet. So ask again, while there
      // is time, but that alone gives no right to start it, or to keep it for longer.
      const goOn = unfinished === undefined || plan.owed || plan.asked + CHECK_EVERY_MS > now;
      if (goOn && plan.failures < MOST_FAILURES) await this.setPlan({ ...plan, at: now + CHECK_EVERY_MS });
      else await storage.delete("looking");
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

    // The API object says until when it may work, with every page. Kept here with an alarm of its own,
    // so that it also stops when that object is lost or cannot reach it.
    async setLease(lease) {
      const { storage } = this.ctx;
      if (storage.kv.get("lease")?.epoch >= lease.epoch) return;
      storage.kv.put("lease", lease);
      await storage.setAlarm(lease.stopBy);
    }

    stopBy() {
      return this.ctx.storage.kv.get("lease")?.stopBy;
    }

    // The API object calls this with the lease that is over. A newer one goes on.
    async halt(epoch = Infinity) {
      const { storage } = this.ctx;
      if (storage.kv.get("lease")?.epoch > epoch) return false;
      const gone = await super.halt();
      if (gone) {
        storage.kv.delete("lease");
        await storage.deleteAlarm();
      }
      return gone;
    }

    async alarm() {
      const stopBy = this.stopBy();
      if (stopBy === undefined) return;
      const now = Date.now();
      if (stopBy > now) await this.ctx.storage.setAlarm(stopBy);
      else if (!(await this.halt())) await this.ctx.storage.setAlarm(now + CHECK_EVERY_MS);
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
          signal: AbortSignal.timeout(Math.min(15_000, this.left())),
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
      const lease = await timeForPage(request, this.env);
      if (!lease.stopBy) return new Response(null, { status: lease.status });
      const body = await request.text();
      await this.setLease(lease);
      await this.checked();
      return this.send("/v2/scrape", { method: "POST", body });
    }
  }

  // What the API reaches at http://reader.internal.
  class ReaderGateway extends WorkerEntrypoint {
    async fetch(request) {
      // Here too, because the reader can also be the older one, which does not check.
      const { stopBy, status } = await timeForPage(request, this.env);
      if (!stopBy) return new Response(null, { status });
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
