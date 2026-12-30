// Runs the API and the page reader, one container each. Both sleep when nobody uses them.
// Only calls that pass admit.js get in, and only the API can call the reader.
// Only the API can say who is a member, and it may be asleep. So of all people's calls only those of
// the one in PILOT_SUBJECT start it, after admit.js has let them in. No setting, nobody's does.
// No container runs for a minute that capacity.js has not set aside first, in the API object's storage.
import { admit, answer, configured, noCapacity, Refusal, same } from "./admit.js";
import { check, forget, reserve, stopped } from "./capacity.js";
import { close, closedAlarm, isClosing, operate } from "./closed.js";

const MINUTE = 60_000; // also how long before its end a container is stopped, as in capacity.js
const CHECK_EVERY_MS = 30_000;
const PRICES_MAY_TAKE_MS = 14 * MINUTE; // Cloudflare ends a scheduled job after 15 minutes
// How long we wait for Cloudflare to do one thing. Stopping both is over before the next try is due.
const CALL_MAY_TAKE_MS = 10_000;

// How long each may be awake from now, with starting, idling and stopping. The reader ends first.
const FOR_PRICES = { api: 16 * MINUTE, reader: 15 * MINUTE };
// A start of a run, and anything else, and again while it goes on. The API ends any run after an hour.
const FOR_A_WHILE = { api: 8 * MINUTE, reader: 7 * MINUTE };
const KEEP = 0; // in place of a time: no more than it has, only ask if it may still go on
const ONLY_NEW = 0; // in place of how little must be left: take time only when none is set aside
const RETRY_AFTER_S = 5; // when to ask again while it starts. A start takes a few seconds
// How little must be left before more is asked for. ALL: always, and take nothing less.
const [ALL, SOON] = [Infinity, 4 * MINUTE];

// What the page is told when a start is refused by capacity.js. Any other reason is a lack of time.
const NO_START = {
  key_conflict: [409, "This start was already used for something else. Start again."],
  owner_gone: [403, "Not allowed"],
  day_limit: [429, "No more runs can be started today. Try again tomorrow."],
  member_limit: [429, "You cannot start more runs today. Try again tomorrow."],
};
const OWNER = /^[0-9a-f]{32}$/; // a member's id in the database
const DIGEST = /^[0-9a-f]{64}$/;

// What the API may ask the reader for. Each price job is told an address of its own, with a random id.
const PAGE = /^(?:\/prices\/([0-9a-f-]{36}))?\/v2\/scrape$/;

const MOST_FAILURES = 20; // in a row. Then the runs wait until another one is accepted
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

// The ledger of deletions (suppression.py) is kept as a secret, because a container's disk does not
// last. Each new API container writes it to a file that only it can read, in a folder of its own for
// the lock files beside it, and only then becomes the program it was told to run. The text is never
// an argument, and that program no longer has it. If anything fails here, nothing runs.
const LEDGER = "/tmp/stack-finder-ledger/ledger.json";
const WRITE_LEDGER = [
  "set -e",
  "umask 077",
  'mkdir -p "${DELETION_LEDGER%/*}"',
  'rm -f "$DELETION_LEDGER"', // so that it is new, and has no rights that it had before
  'printf %s "$DELETION_LEDGER_JSON" > "$DELETION_LEDGER"', // printf is the shell's own
  "unset DELETION_LEDGER_JSON",
  'exec "$@"',
].join("\n");

// Waits for something, but no longer than the signal says. It can still happen after that, so then
// nobody knows, and nobody here is told any more.
const before = (signal, promise) =>
  Promise.race([
    promise,
    new Promise((_, fail) => signal.addEventListener("abort", () => fail(signal.reason), { once: true })),
  ]);
const soon = (promise) => before(AbortSignal.timeout(CALL_MAY_TAKE_MS), promise);

// index.js passes Cloudflare's own two classes, and the tests pass stand-ins. `periods` gives the approved
// limits and the newest metering, as capacity.js wants them. Without it nothing is approved. `operator`
// says who may use closed.js. Without it nobody may.
export function create(DurableObject, WorkerEntrypoint, { open, periods = () => [], operator }) {
  const isOpen = (env) => open === true && configured(env);
  const mustBeOpen = (env) => {
    if (!isOpen(env)) throw noCapacity("Stack Finder is closed");
  };

  // What a call for a page may use: the reader's time that is paid for, or the status to refuse it with.
  // `again` asks only whether that may still go on.
  async function timeForPage(request, env, again) {
    const page = request.method === "POST" && PAGE.exec(new URL(request.url).pathname);
    if (!isOpen(env) || !page || !same(request, env.READER_TOKEN)) return { status: 403 };
    const [, job] = page;
    return env.API.getByName("one").lend(job ? "price" : "other", again, job);
  }

  class Service extends DurableObject {
    stops = 0; // how often it was stopped. What was allowed before that is not allowed any more
    // What can still be at work in this container: calls that were not answered, and `runs` when there
    // may be any. A new object does not know, so it says yes. This gives no right to anything.
    others = new Set(["what came before"]);
    runs = undefined;

    // See closed.js. No address leads here.
    operate(command, proof) {
      return operate(this, { open, operator, soon }, command, proof);
    }

    // Only with a gate that is shut, so an open one does not even read it.
    isClosing() {
      return open !== true && isClosing(this.ctx.storage);
    }

    // How long this container may still work.
    left(stopBy = this.stopBy()) {
      const left = stopBy - Date.now();
      if (!(left > 0)) throw noCapacity("The service has no time left. Try again later.");
      return left;
    }

    // Before its time is over, because it is not fit for work. Gives the same as `end`.
    remove() {
      return this.end();
    }

    // Only true when it is certainly gone. If not, `stuck` keeps everything closed and tries again.
    // Those that come together share one try, so none can end late and speak about a newer container.
    end() {
      return (this.removing ??= this.tryToEnd().finally(() => (this.removing = undefined)));
    }

    async tryToEnd() {
      const { container } = this.ctx;
      this.healthy = false;
      let isKnown = true;
      try {
        if (container.running) await soon(container.destroy());
      } catch (error) {
        isKnown = error?.name !== "TimeoutError"; // the next try finds out
        console.error(`${this.constructor.name} could not be stopped`);
      }
      const isGone = isKnown && !container.running;
      if (!isGone) await this.stuck();
      return isGone;
    }

    // Stops it, whatever it does, and whatever was about to use it.
    async halt() {
      this.stops += 1;
      const gone = await this.end();
      this.stops += 1; // also for what came while it was stopping
      return gone;
    }

    // Those that come together share one. When the one that began it may not go on, the others try
    // for themselves, because their own reason can still be good.
    async together(name, work) {
      for (;;) {
        const mine = !this[name];
        this[name] ??= work().finally(() => (this[name] = undefined));
        try {
          return await this[name];
        } catch (error) {
          if (mine || !(error instanceof Refusal)) throw error;
        }
      }
    }

    // For our own work and the pilot member's start only, never to hold a person's call. `may` throws
    // once the work that this is for may not go on, or has no time left. Each step can take a while,
    // so it is asked again before the next.
    ready(may) {
      return this.together("starting", () => this.start(may));
    }

    // Starts the container if needed. Either way it must prove what it is before it gets any work.
    // One that was left from another release is replaced, once.
    async start(may) {
      mustBeOpen(this.env);
      const { container, storage } = this.ctx;
      if (this.isWarm()) return;
      this.healthy = false;
      if (container.running) {
        const right = await this.prove(may);
        if (right) return;
        if (right === undefined) throw new Error(`${this.constructor.name} does not answer`);
        if (!(await this.remove())) throw new Error(`${this.constructor.name} is still there`);
      }

      await this.mustBeWanted();
      await this.beforeStart?.();
      const build = this.env.STACK_FINDER_BUILD_ID;
      await may();
      [this.others, this.runs] = [new Set(), undefined];
      container.start({ enableInternet: true, labels: { build }, ...this.options() });
      // Not `monitor()`: waiting on it keeps this object, and so the container, awake for longer.
      await this.stay();
      const right = await this.prove(may);
      if (right === false) {
        await storage.put("refused", build); // starting it again would only cost more
        await this.remove();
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
      return soon(this.ctx.container.setInactivityTimeout(Math.min(this.idleMs, this.left())));
    }

    // It runs, and has proved what it is to this very object. Asks and changes nothing.
    isWarm() {
      return this.ctx.container.running && this.healthy === true;
    }

    // A new object starts without a timeout, so set it again. Only what proved itself gets the time.
    async prove(may) {
      const right = await this.identify(may);
      if (right) {
        await may();
        this.healthy = true;
        await this.stay();
      }
      return right;
    }

    // true: it is this release. false: it is something else. undefined: it never answered.
    async identify(may) {
      const { container } = this.ctx;
      const { image } = this.options();
      for (let tries = 0; tries < 120 && container.running; tries++) {
        const info = await soon(container.inspect()).catch(() => undefined);
        const stopBy = await may();
        // The image is empty until it has started.
        if (info?.image) {
          if (info.image !== image) return false;
          if (info.labels?.build !== this.env.STACK_FINDER_BUILD_ID) return false;
          try {
            const response = await this.send(this.health, { ms: 2000, stopBy });
            const said = await response.text();
            if (response.ok) return this.isRight(said);
            if ([401, 403].includes(response.status)) return false; // it has another password
          } catch {
            // Not listening yet.
          }
        }
        await scheduler.wait(250);
      }
    }

    // Everything that is sent ends when the time does, or after `ms` if that is sooner.
    send(path, { ms = Infinity, stopBy, ...init }) {
      const url = `http://${this.host}${path}`;
      const signal = AbortSignal.timeout(Math.min(ms, this.left(stopBy)));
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

    // All that the price job needs. The API itself gets the same, with the reader's usual address.
    priceSettings(path = "") {
      const env = {
        DATABASE_URL: this.env.DATABASE_URL,
        DELETION_LEDGER: LEDGER,
        FIRECRAWL_LOCAL_URL: `http://reader.internal${path}`,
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
        "DELETION_LEDGER_JSON",
      ]) {
        env[name] = this.env[name];
      }
      // An access log would hold the ids and questions in every address.
      const serve = "uvicorn stack_finder.app:app --host 0.0.0.0 --port 8000 --no-access-log";
      return {
        image: this.ctx.container.images.api,
        instance: { vcpu: 1, memoryMib: 1024, diskMb: 4000 },
        entrypoint: [...FEWER_RIGHTS, "sh", "-c", WRITE_LEDGER, "sh", ...serve.split(" ")],
        env,
      };
    }

    async beforeStart() {
      const { container, exports } = this.ctx;
      await soon(container.interceptOutboundHttp("reader.internal", exports.ReaderGateway));
    }

    // The only place that sends anything to the API, so nothing reaches it without our own proof.
    send(path, { headers, ...init }) {
      const authorization = `Bearer ${this.env.API_INTERNAL_TOKEN}`;
      return super.send(path, { ...init, headers: { ...headers, authorization } });
    }

    // --- The time that is paid for

    // capacity.js keeps this. Read from there, so that no copy can say something else after a crash.
    // Good until the next wait for anything outside this object.
    leases() {
      return this.ctx.storage.kv.get("capacity")?.leases ?? {};
    }

    stopBy() {
      const { epoch } = this.leases().api ?? {};
      return check(this.ctx.storage, { now: Date.now(), instance: "api", epoch }).stopBy;
    }

    // Come before every start, question, extension and piece of work, each time with what it is for.
    // Sets time aside for the containers in `ahead` when less than `least` is left, or throws. Time
    // that is already set aside is asked for again, which costs nothing: it can have been for the
    // other use, or be no longer allowed.
    async cover(use, ahead, least = SOON, start) {
      const { storage } = this.ctx;
      const names = Object.keys(ahead);
      let leases = await this.settle();
      let wantsMore = false;
      const ask = async (ahead, start) => {
        const now = Date.now();
        const until = {};
        for (const [name, more] of Object.entries(ahead)) {
          const lease = leases[name];
          if (!more && !lease?.open) return { ok: false, reason: "no_lease", about: name };
          const enough = lease?.open && (!more || lease.until - now >= least);
          if (!enough) wantsMore = true;
          until[name] = enough ? lease.until : now + more;
        }
        return reserve(storage, { now, use, until, periods: periods(), start });
      };
      const kept = Object.fromEntries(names.map((name) => [name, KEEP]));

      let given = await ask(ahead, start);
      if (given.replayed) return given; // it gives no time, and no right to any
      // No more, but what was paid for may still be used up.
      const hasTime = names.every((name) => leases[name]?.open);
      if (!given.ok && wantsMore && least === SOON && hasTime) given = await ask(kept);
      const isNew = given.ok && names.some((name) => given.leases[name].epoch !== leases[name]?.epoch);
      if (isNew || (given.ok && !this.armed)) {
        await this.arm(); // before anything runs on it
        leases = this.leases();
        given = await ask(kept);
      }
      // No `check` here: the last answer was given in this very moment, by the same rules, for the
      // leases as they are now. Whoever waits for anything after this must ask again.
      if (given.ok && !this.unstopped()) return given;
      const { reason, about } = given.ok ? { reason: "still stopping" } : given;
      console.error(`no time for ${use} work: ${[reason, about].filter(Boolean).join(" ")}`);
      if (NO_START[reason]) throw new Refusal(...NO_START[reason]);
      throw noCapacity("The service has no time left. Try again later.");
    }

    // For work that takes a while: throws once the API was stopped, or this use may not go on.
    goingOn(use) {
      const { stops } = this;
      return async () => {
        await this.cover(use, { api: KEEP });
        if (this.stops !== stops) throw noCapacity("The service was stopped. Try again later.");
      };
    }

    // The containers that had to stop and are not certainly gone, and when to try again. Stored, and
    // while there are any nothing else is allowed. Only this object writes it, so it reads it once.
    unstopped() {
      return (this.stopping ??= this.ctx.storage.kv.get("stopping") ?? false);
    }

    async setUnstopped(names, at, by) {
      if (this.isClosing()) throw noCapacity("Stack Finder is closed"); // the records stay as they are
      const { kv } = this.ctx.storage;
      if (names.length) {
        this.stopping = { names, at, ...(by && { by }) };
        kv.put("stopping", this.stopping);
        await this.arm();
      } else {
        kv.delete("stopping");
        this.stopping = this.armed = false; // the alarm is still the one for trying again
      }
    }

    // Also for the reader's own object: before it stops its container early, with an id for that try,
    // and when it could not stop it. Never puts off a try, and asks nothing of the reader.
    stuck(name = "api", by) {
      const { names = [], at = Infinity } = this.unstopped();
      return this.setUnstopped([...new Set([...names, name])], Math.min(at, Date.now() + CHECK_EVERY_MS), by);
    }

    // That try worked. One that comes late, when something else was written down since, changes nothing.
    async unstuck(name, id) {
      const { names, at, by } = this.unstopped();
      if (by && by === id) await this.setUnstopped(names.filter((one) => one !== name), at);
    }

    // Which containers may no longer go on, by the newest limits and metering. That is asked for all
    // that can still be at work in the API, and not only for whoever set its time aside last.
    async denied() {
      const { storage } = this.ctx;
      const names = [];
      for (const [name, { open, use, until }] of Object.entries(this.leases())) {
        if (!open) continue;
        const uses = new Set([use]);
        if (name === "api" && this.job) uses.add("price");
        if (name === "api" && (this.others.size || this.runs)) uses.add("other");
        for (const one of uses) {
          if (this.isClosing()) return names; // this would write in the book
          const all = { now: Date.now(), use: one, until: { [name]: until }, periods: periods() };
          if (!(await reserve(storage, all)).ok) names.push(name);
        }
      }
      return names;
    }

    // Stops each container whose time is over, or throws. Gives the leases as they are then.
    // The alarm asks with `again`. That tries once more what could not be stopped, and also stops what
    // may no longer go on by the newest limits and metering.
    async settle({ again = false } = {}) {
      const { container, storage } = this.ctx;
      this.job ??= storage.kv.get("pricing") ?? false;
      this.lent ??= storage.kv.get("lent") ?? false;
      const denied = again ? await this.denied() : [];
      while (this.halting) await this.halting;
      if (this.isClosing()) throw noCapacity("Stack Finder is closed");
      // Nothing is waited for from here until it is decided.
      const leases = this.leases();
      const unstopped = this.unstopped();
      if (unstopped && !again) {
        if (!this.armed) await this.arm(); // or nobody would try again
        throw noCapacity("The service is still stopping. Try again later.");
      }
      // A price job that is over its time, or that nobody waits for any more, can still be running.
      const isLost = this.job && !this.isPricing();
      const due = [];
      for (const name of ["api", "reader"]) {
        const lease = leases[name];
        // The API went to sleep by itself, or it runs unpaid.
        const differs = name === "api" && container.running !== Boolean(lease?.open);
        const isOff = differs && isOpen(this.env) && (container.running || !this.waking);
        const isOver =
          lease?.open &&
          (due.includes("api") || // nobody else needs the reader
            Date.now() >= lease.until - MINUTE ||
            // It knows of no later time, so it stops by itself. Whether that worked it may be unable to say.
            (name === "reader" && Date.now() >= this.lent?.stopBy) ||
            denied.includes(name));
        const isKnown = unstopped?.names?.includes(name) || (name === "api" && isLost);
        if (isOff || isOver || isKnown) due.push(name);
      }
      if (!due.length) return leases;
      this.halting = this.stopAll(due)
        .catch(() => false)
        .finally(() => (this.halting = undefined));
      if (!(await this.halting)) throw noCapacity("The service is still stopping. Try again later.");
      return this.leases();
    }

    // The time that the reader itself was last told, which can be less than what is set aside for it.
    setLent(lease) {
      if (this.lent?.epoch === lease.epoch) return;
      this.lent = lease;
      if (lease) this.ctx.storage.kv.put("lent", lease);
      else this.ctx.storage.kv.delete("lent");
    }

    // Says in the book that a container stopped once it is certainly gone, and not before.
    async stopAll(names) {
      const { container, storage } = this.ctx;
      const at = Date.now() + CHECK_EVERY_MS; // for the next try, however long this one takes
      if (names.includes("api")) this.job?.off?.abort();
      // Written down first, or a crash in between would lose it.
      if (container.running || names.includes("reader")) await this.setUnstopped(names, at).catch(() => {});
      const failed = [];
      for (const name of names) {
        let gone = false;
        try {
          const { epoch } = this.leases()[name] ?? {};
          gone = await (name === "api" ? this.halt() : soon(this.env.READER.getByName("one").halt(epoch)));
        } catch {
          console.error("could not reach the reader to stop it");
        }
        if (this.isClosing()) return false;
        const { open, epoch } = this.leases()[name] ?? {};
        if (gone && open) gone = stopped(storage, { now: Date.now(), instance: name, epoch }).ok;
        if (!gone) failed.push(name);
        else if (name === "api") this.endJob();
        else this.setLent(false);
      }
      const { names: known = [] } = this.unstopped();
      failed.push(...known.filter((name) => !names.includes(name))); // the reader said so meanwhile
      if (failed.length || known.length) await this.setUnstopped(failed, at);
      return !failed.length;
    }

    // This object has one alarm. It is for whichever comes first: a look at the runs, a container that
    // must stop, or whether a price job may go on. While one could not be stopped there are no looks,
    // only another try.
    async arm() {
      if (this.isClosing()) return;
      const { storage } = this.ctx;
      this.armed = false;
      const { at = Infinity } = this.unstopped() || (isOpen(this.env) ? await this.plan() : {});
      const stops = Object.values(this.leases())
        .filter((lease) => lease.open)
        .map(({ until }) => until - MINUTE)
        .filter((stop) => stop > Date.now() || !this.unstopped());
      if (this.isPricing() && !this.unstopped()) stops.push(Math.min(this.job.at, this.job.end));
      const next = Math.min(at, ...stops);
      if (next === Infinity) await storage.deleteAlarm();
      else if ((await storage.getAlarm()) !== next && !this.isClosing()) await storage.setAlarm(next);
      this.armed = true;
    }

    // Starts the API, or goes on with the one that runs. The time comes first.
    async wake(use, ahead, least, paid) {
      mustBeOpen(this.env);
      if (!this.ctx.container.running) await this.mustBeWanted();
      this.waking = (this.waking ?? 0) + 1; // so nobody takes its time for that of one that stopped
      try {
        await this.cover(use, ahead, least);
        paid?.();
        // Ask it for its unfinished runs, which is what makes it go on with them. Never for prices.
        if (use === "other" && !this.ctx.container.running) await this.lookLater();
        const may = this.goingOn(use);
        await this.ready(may);
        await may(); // it can have been started for something else
      } finally {
        this.waking -= 1;
      }
    }

    // For the reader and its gateway: until when it may work on a page, or the status to refuse with.
    // Only our own price job can ask for prices, with its own id, and only while we know that it runs.
    // `end` is for this page, and `stopBy` for the reader.
    async lend(use, again, job) {
      const isOurs = () => use !== "price" || (this.isPricing() && this.job.id === job);
      try {
        if (!isOurs() || !(await this.isVerified(use))) return { status: 403 };
        let more = again ? KEEP : FOR_A_WHILE.reader;
        if (use === "price") more = this.ownReader(this.job.readerUntil);
        const { leases } = await this.cover(use, { api: KEEP, reader: more });
        if (!isOurs()) return { status: 403 };
        const { stopBy } = leases.reader;
        if (again !== undefined) this.setLent(leases.reader); // it is the reader that asks
        return { ...leases.reader, end: use === "price" ? Math.min(stopBy, this.job.end) : stopBy };
      } catch (error) {
        if (error instanceof Refusal) return { status: 503 };
        throw error;
      }
    }

    // What the price job asks for its reader. The reader can have been stopped at an earlier time that it
    // was told of, before the job's first page. The job may open it again for what is left of its own
    // time, which is paid for.
    ownReader(until) {
      return this.leases().reader?.open ? KEEP : until - Date.now();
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
        const { path, subject, ...init } = await admit(request, this.env, this.env.API_INTERNAL_TOKEN);
        // While there is a pilot, nobody else reaches the API: each call would cost it a question to Clerk
        // and a turn at the database. They get what the API says to a person who is not a member.
        const { PILOT_SUBJECT } = this.env;
        if (PILOT_SUBJECT && subject !== PILOT_SUBJECT) throw new Refusal(403, "You are not a member");
        // A setting that is missing or is no id is equal to no verified subject.
        if (!this.isWarm() && subject === PILOT_SUBJECT) await this.startSoon();
        this.mustBeWarm(); // before anything is counted, asked or planned
        const { api } = (await this.cover("other", { api: KEEP })).leases; // more only for a member, see below
        this.mustBeWarm(); // it can have stopped, or be replaced, meanwhile
        const { others } = this;
        const one = {}; // and nothing of what is in it
        others.add(one);
        if (init.method === "POST" && path.split("?")[0] === "/api/runs") {
          return this.startRun(path, init).finally(() => others.delete(one));
        }
        const response = await this.send(path, { ...init, stopBy: api.stopBy });
        others.delete(one); // not when the answer was lost, because the work may go on
        // The API let this person in, so it may stay awake for them. If not, it still ends on time.
        if (response.ok && api.until - Date.now() < SOON) {
          await this.cover("other", { api: FOR_A_WHILE.api }).catch(() => {}); // they still get their answer
        }
        return onlyJson(response);
      });
    }

    // Begins a start, or goes on with the one that is under way, without holding the call for it, as
    // Clerk's tokens last a minute. Throws the answer that says when to ask again. Returns when there
    // is no time for a start, or the build was refused, so they get the usual answer.
    async startSoon() {
      const isPaid = await new Promise((done) => {
        const failed = () => {
          console.error("could not start the API");
          done(false); // too late to matter once the time was paid for
        };
        this.wake("other", { api: FOR_A_WHILE.api }, ONLY_NEW, () => done(true)).catch(failed);
      });
      if (!isPaid) return;
      throw noCapacity("The service is starting. Try again shortly.", { "retry-after": String(RETRY_AFTER_S) });
    }

    // Its first minutes were set aside with its slot, and more are asked for as it goes on. A start that
    // was made before gets none.
    async startRun(path, init) {
      const reservation = await this.claim(init);
      this.mustBeWarm();
      const headers = { ...init.headers, "x-stack-reservation": reservation };
      let status; // stays empty when no answer came
      let owed = false;
      try {
        const response = await this.send(path, { ...init, headers });
        ({ status } = response);
        const answer = await onlyJson(response);
        if (!response.ok) return answer;
        const said = await answer.text();
        // An old start is found or it is not. It cannot be accepted again.
        const isAccepted = status === 202 && reservation.startsWith("new:");
        if (!(status === 200 || isAccepted) || !namesRun(said)) {
          throw new Refusal(502, "The service failed. Try again.");
        }
        owed = isAccepted;
        return new Response(said, { status, headers: answer.headers });
      } finally {
        // 202 with a run: it was accepted, and that is saved. 4xx: none was. Anything else is unclear,
        // or could not go on after a restart, so look, but wake nothing.
        const refused = status >= 400 && status < 500;
        if (!refused) this.runs = {};
        if (!refused) await this.lookLater({ owed });
      }
    }

    // Asks the API whose start this is, and takes one of the day's runs with the time to begin it.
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
      const isNew = !existing && !(await this.cover("other", FOR_A_WHILE, ALL, start)).replayed;
      if (isNew) return `new:${owner}:${digest}`;
      try {
        // An old start gives no time of its own.
        await this.cover("other", { api: KEEP });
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
    // `scheduled` is the time that Cloudflare gives with its trigger, which can come more than once.
    updatePrices(scheduled) {
      this.pricing ??= this.runPrices(scheduled).finally(() => (this.pricing = undefined));
      return this.pricing;
    }

    // `pricing` is stored while the command can be running, and only this object, which waits for it,
    // knows the rest. So a new object finds a job that it knows nothing about, and stops it.
    isPricing() {
      return Boolean(this.job?.off) && Date.now() < this.job.end;
    }

    // Only when its command certainly does not run.
    endJob() {
      if (!this.job) return;
      this.ctx.storage.kv.delete("pricing");
      this.job = false;
    }

    // Its words stay out of the log, because they can hold addresses.
    async runPrices(scheduled = Date.now()) {
      const { container, storage } = this.ctx;
      // Stored is the latest day whose job got its time, when that was, and whether it ran to its end.
      // A day runs to its end at most once. One that did not may go on, but only in the time it had.
      const day = new Date(scheduled).toISOString().slice(0, 10);
      const last = storage.kv.get("priced");
      if (last?.day > day || (last?.day === day && last.done)) return 0;
      const at = last?.day === day ? last.at : Date.now();
      const ahead = {};
      for (const [name, time] of Object.entries(FOR_PRICES)) ahead[name] = at + time - Date.now();
      if (!(ahead.reader > MINUTE)) throw noCapacity("The time for this day's prices is over");
      const end = at + PRICES_MAY_TAKE_MS; // starting the container counts too
      let readerUntil;
      await this.wake("price", ahead, ALL, () => {
        readerUntil = this.leases().reader.until;
        storage.kv.put("priced", { day, at });
      });
      const off = new AbortController();
      const job = { id: crypto.randomUUID(), end, off, at: Date.now() + CHECK_EVERY_MS, readerUntil };
      storage.kv.put("pricing", true);
      this.job = job;
      let left;
      try {
        await this.arm();
        await this.cover("price", { api: KEEP, reader: this.ownReader(readerUntil) });
        left = Math.min(end - Date.now(), this.left());
        // A signal that ends at once would come too late: the command would begin before it.
        if (this.job !== job || off.signal.aborted || !(left > 0)) throw noCapacity("There is no time left");
      } catch (error) {
        if (this.job === job) this.endJob(); // it had not begun
        throw error;
      }
      // It reads the file that the API's start wrote, and needs no copy of its text.
      const command = [...FEWER_RIGHTS, "env", "-u", "DELETION_LEDGER_JSON", "stack-finder", "prices", "run"];
      const quiet = { stdout: "ignore", stderr: "ignore" };
      try {
        const signal = AbortSignal.any([off.signal, AbortSignal.timeout(left)]);
        const env = this.priceSettings(`/prices/${job.id}`);
        const run = async () => (await container.exec(command, { env, signal, ...quiet })).exitCode;
        const exitCode = await before(signal, run());
        if (this.job !== job) throw new Error("it was stopped");
        this.endJob();
        storage.kv.put("priced", { day, at, done: true });
        await this.arm().catch(() => {}); // only so that the alarm does not come for nothing
        return exitCode;
      } catch {
        // Nobody knows whether it still runs, so what it runs in must stop. If not now, by the alarm.
        if (this.job === job) this.job = true;
        await this.settle().catch(() => {});
        throw new Error("the price job did not finish");
      }
    }

    // Is the API that runs one that has proved itself? Never starts anything, or keeps it for longer.
    // An API that has just started goes on with its runs at once, so this waits for its proof.
    async isVerified(use) {
      if (!isOpen(this.env) || !this.ctx.container.running) return false;
      if (this.isWarm()) return true;
      const may = this.goingOn(use);
      await may();
      return (await this.prove(may)) === true;
    }

    // --- Looking in on the runs

    // The API answers before a run is over. Look in on it until none are left, so the container
    // stays awake, and comes back if it stopped. Only this question makes the API go on with
    // unfinished runs, and it is only asked when other work than prices is allowed. The API also ends
    // any run that takes over an hour.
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
      if (this.isClosing()) return closedAlarm(this, soon);
      this.armed = false;
      if (this.isPricing()) this.job.at = Date.now() + CHECK_EVERY_MS;
      const isDone = await this.settle({ again: true }).then(Boolean, () => false);
      if (isDone && isOpen(this.env)) await this.look();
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
        if (owed) await this.wake("other", container.running ? { api } : FOR_A_WHILE);
        else if (!(await this.isVerified("other"))) throw new Error("not the right build, or no answer");
        else await this.cover("other", { api: KEEP });
        // It goes on with runs before it answers, so until it says that there are none there may be some.
        const asked = (this.runs = {});
        const response = await onlyJson(await this.send("/api/unfinished-runs", { ms: 10_000 }));
        if (response.status !== 200) throw new Error(`HTTP ${response.status}`);
        const said = await response.json();
        // This list can give the right to start the API, so one wrong entry spoils all of it.
        if (!Array.isArray(said) || !said.every(isRun)) throw new Error("not a list of runs");
        unfinished = said.length;
        if (!unfinished && this.runs === asked) this.runs = undefined; // and no start came in between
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

    // What the API object said about the time, kept with an alarm of its own, so that it also stops when
    // that object is lost or cannot reach it. `over`: it had to stop, and is not certainly gone.
    lease() {
      return this.ctx.storage.kv.get("lease");
    }

    stopBy() {
      const { stopBy, over } = this.lease() ?? {};
      return over ? undefined : stopBy;
    }

    // Asks the API object about one page, each time anew, and gives when that page must end. Throws when
    // it may not go on. That is also when the reader was stopped after the page came, even if it has new
    // time since, and when the answer took so long that the time is over.
    goingOn(request) {
      const { stops } = this;
      const { storage } = this.ctx;
      const mustNotHaveStopped = () => {
        if (this.stops !== stops) throw new Refusal(503, "The reader was stopped");
      };
      const newest = () => {
        mustNotHaveStopped();
        const { epoch = 0, over } = this.lease() ?? {};
        if (over) throw new Refusal(503, "The reader is still stopping");
        return epoch;
      };
      return async ({ again = true } = {}) => {
        for (let tries = 0; tries < 2; tries++) {
          mustNotHaveStopped();
          const { status, end, ...lease } = await timeForPage(request, this.env, again);
          if (!lease.stopBy) throw new Refusal(status, "Not allowed");
          const isNew = newest() < lease.epoch;
          // The alarm comes first. If it cannot be set, the next page must try that again.
          if (isNew || (await storage.getAlarm()) === null) await storage.setAlarm(lease.stopBy);
          if (newest() > lease.epoch) continue; // another page got newer time, so ask for that
          if (isNew) storage.kv.put("lease", lease);
          this.left(end);
          return end;
        }
        throw new Refusal(503, "Its time changed too often");
      };
    }

    // The API object calls this with the lease that is over. A newer one goes on.
    async halt(epoch = Infinity) {
      if (this.isClosing()) return close(this, soon);
      const { storage } = this.ctx;
      if (this.lease()?.epoch > epoch) return false;
      const gone = await super.halt();
      if (gone && !this.isClosing()) {
        storage.kv.delete("lease");
        await storage.deleteAlarm();
      }
      return gone;
    }

    // Before its time is over, nothing else may go on until it is gone, so the API's object must know
    // first. If that cannot be told nothing is stopped: it does no work, and its time is paid for.
    async remove() {
      const api = this.env.API.getByName("one");
      const id = crypto.randomUUID();
      await soon(api.stuck("reader", id));
      const isGone = await this.end();
      // If this is lost, the API's object finds out by itself.
      if (isGone) await soon(api.unstuck("reader", id)).catch(() => {});
      return isGone;
    }

    // The API's object is told even if the alarm cannot be set, and the other way round. It tries too.
    // Without either it knows when the reader's time was over, and asks before anything else goes on.
    async stuck() {
      if (this.isClosing()) return;
      const { storage } = this.ctx;
      storage.kv.put("lease", { ...this.lease(), over: true });
      const told = soon(this.env.API.getByName("one").stuck("reader")).catch(() => {
        console.error("could not tell the API's object that the reader is stuck");
      });
      await storage.setAlarm(Date.now() + CHECK_EVERY_MS).finally(() => told);
    }

    async alarm() {
      if (this.isClosing()) return closedAlarm(this, soon);
      const { stopBy, over } = this.lease() ?? { stopBy: Infinity };
      if (over || stopBy <= Date.now()) await this.halt();
      else if (stopBy < Infinity) await this.ctx.storage.setAlarm(stopBy);
    }

    send(path, init) {
      const headers = { "content-type": "application/json" };
      headers.authorization = `Bearer ${this.env.READER_TOKEN}`;
      return super.send(path, { ...init, headers });
    }

    // Without this, a page would quietly come back without its text after Chrome has crashed.
    // Pages that arrive together share one check, so none can stop a reader that was just restarted.
    checked(may) {
      return this.together("checking", () => this.check(may));
    }

    async check(may) {
      await this.ready(may);
      const left = this.left(await may());
      const { container } = this.ctx;
      const signal = AbortSignal.timeout(Math.min(15_000, left));
      try {
        const env = { CHECK_ONLY: "1", FIRECRAWL_LOCAL_TOKEN: this.env.READER_TOKEN };
        const run = async () => (await container.exec(["healthcheck.sh"], { env, signal })).output();
        if ((await before(signal, run())).exitCode === 0) return;
      } catch {
        // Only the time of this page was over. That says nothing about the reader, which others may use.
        if (signal.aborted && left < 15_000) throw new Refusal(503, "The page has no time left");
        console.error("could not check the reader");
      }
      if (!(await this.remove())) throw new Error("the reader is still there");
      await this.ready(may);
    }

    // It can ask for a page and nothing else. Checked here, because during a deploy the call can
    // come through the gateway of an older version.
    async fetch(request) {
      const may = this.goingOn(request);
      try {
        await may({ again: false });
        const body = await request.text(); // this can take any time
        await this.checked(may);
        const stopBy = await may();
        return await this.send("/v2/scrape", { method: "POST", body, stopBy });
      } catch (error) {
        if (error instanceof Refusal) return new Response(null, { status: error.status });
        throw error;
      }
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
    async scheduled(event, env) {
      if (!isOpen(env)) return;
      const exitCode = await env.API.getByName("one").updatePrices(event.scheduledTime);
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

const isRun = (id) => typeof id === "string" && RUN_ID.test(id);

function namesRun(text) {
  try {
    return isRun(JSON.parse(text)?.id);
  } catch {
    return false;
  }
}

// The API only ever answers with JSON. Its redirects, crashes and other headers stay inside.
// Its 503 goes on, because it says what to do, such as when Clerk cannot be asked.
async function onlyJson(response) {
  const { status, headers, body } = response;
  const isJson = headers.get("content-type")?.split(";")[0].trim().toLowerCase() === "application/json";
  if (!isJson || status < 200 || (status > 299 && status < 400) || (status > 499 && status !== 503)) {
    await body?.cancel();
    throw new Refusal(502, "The service failed. Try again.");
  }
  return new Response(body, {
    status,
    headers: { "content-type": "application/json", "cache-control": "no-store" },
  });
}
