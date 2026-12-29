// What an operator may ask of one object while the gate is shut: `status`, `stop` and `export`.
//
// Nothing here can start, wake, pay for or open anything. No address leads here: it is a method of the
// two objects, and create() must be given `operator`, which says whether a call is allowed. index.js
// gives none, so there every call is refused. Each call is written down before anything is done.
//
// `stop` begins the closed procedure, which stays in force for this object, also when it is made
// again: alarms that were set are saved and cancelled, and one that still comes does no work. The only
// alarm left is for trying again to stop a container that is not certainly gone. The records that a
// restore needs, such as the times, epochs and runs, stay exactly as they were.
//
// An answer is no backup. A restore needs all that the object has stored, from a protected copy. Answers
// leave out what says who started what (`members` in `capacity`, capacity:start:*, capacity:gone:*), the
// build ids in `looking` and `refused`, and the rows about each call.

export const REVISION = 1; // of this gate. Raise it when what is below changes
const TRY_AGAIN_MS = 30_000;
const MOST_SAVED = 100; // alarms. More than one or two would mean that something else sets them
const MOST_CALLS = 10_000; // that are written down one by one
const FOR_STOPS = 1000; // of those, so that asking for the status can never use up the last one

const COMMANDS = ["status", "stop", "export"];
const OUTCOMES = ["answered", "not_confirmed", "failed"];
const CLOSED = "closed";
const AUDIT = "operator"; // how many calls were allowed, and what was refused how often
const rowKey = (number) => `${AUDIT}:${String(number).padStart(6, "0")}`;

const isCount = (value) => Number.isSafeInteger(value) && value >= 0;
const isFlag = (value) => typeof value === "boolean";
const isTime = (value) => value === null || isCount(value);
const isObject = (value) => typeof value === "object" && value !== null && !Array.isArray(value);

/** Answers one call to one object. `gate` is { open, operator, soon } from create(). */
export async function operate(object, gate, asked, proof) {
  const command = COMMANDS.includes(asked) ? asked : "unknown";
  const name = object.host.split(":")[0];

  const why = await refusal(gate, { object: name, command }, proof);
  if (why) {
    // Whoever is refused is not told why. If this cannot be written it is refused all the same.
    attempt(() => tally(object.ctx.storage, `${command} ${why}`));
    return { ok: false, reason: "denied" };
  }
  const isStop = command === "stop";
  const failed = (reason) => ({ ok: false, reason, ...(isStop && { operatorMustRetry: true }) });
  const row = attempt(() => begin(object.ctx.storage, command));
  if (row === true) attempt(() => tally(object.ctx.storage, `${command} full`));
  if (!row?.key) return failed("audit");

  let answer;
  let outcome = "failed";
  try {
    // Both must say so: this very stop, and what is seen after it.
    const isGone = isStop ? await close(object, gate.soon).catch(() => undefined) : true;
    answer = await look(object, name, command, isGone);
    outcome = isStop && answer.shutdown !== "drained" ? "not_confirmed" : "answered";
  } catch {
    // Its words can hold anything, so they go nowhere. What was begun stays written down.
  }
  if (!attempt(() => finish(object.ctx.storage, row, outcome))) return failed("audit");
  if (!answer) return failed("failed");
  return { ok: outcome === "answered", ...answer };
}

// --- Who may ask, and what is written down about it

async function refusal({ open, operator, soon }, call, proof) {
  if (open === true) return "gate_open";
  if (call.command === "unknown") return "no_command";
  if (typeof operator !== "function" || proof === undefined || proof === null) return "no_authority";
  try {
    return (await soon(operator(call, proof))) === true ? undefined : "not_allowed";
  } catch {
    return "authority_failed";
  }
}

function attempt(work) {
  try {
    return work() ?? true;
  } catch {
    console.error("a call by an operator could not be written down");
    return undefined;
  }
}

function writeRow(kv, key, value) {
  kv.put(key, value);
  if (JSON.stringify(kv.get(key)) !== JSON.stringify(value)) throw new Error("it was not kept");
}

function readAudit(kv) {
  const audit = kv.get(AUDIT) ?? { calls: 0, refused: {} };
  const isRight = isCount(audit.calls) && isObject(audit.refused);
  if (!isRight || !Object.values(audit.refused).every((one) => isCount(one?.times))) {
    throw new Error("not what was written");
  }
  return audit;
}

// There are only so many kinds, so refused calls can never fill this up or push anything out.
function tally(storage, kind) {
  storage.transactionSync(() => {
    const audit = readAudit(storage.kv);
    const now = Date.now();
    const { times = 0, first = now } = audit.refused[kind] ?? {};
    audit.refused[kind] = { times: times + 1, first, last: now };
    writeRow(storage.kv, AUDIT, audit);
  });
}

const isRow = (row) =>
  isObject(row) &&
  COMMANDS.includes(row.command) &&
  isCount(row.at) &&
  (row.outcome === "begun" ? row.ended === undefined : OUTCOMES.includes(row.outcome) && isCount(row.ended));

// One row for each call that was allowed. One that says "begun" was cut off, or its end was not written.
// Gives nothing when there is no more room.
function begin(storage, command) {
  return storage.transactionSync(() => {
    const { kv } = storage;
    const audit = readAudit(kv);
    const number = audit.calls + 1;
    const isGap = audit.calls && !isRow(kv.get(rowKey(audit.calls)));
    if (isGap || kv.get(rowKey(number)) !== undefined) throw new Error("rows are missing or too many");
    if (number > MOST_CALLS - (command === "stop" ? 0 : FOR_STOPS)) return undefined;
    const row = { key: rowKey(number), value: { command, at: Date.now(), outcome: "begun" } };
    writeRow(kv, row.key, row.value);
    writeRow(kv, AUDIT, { ...audit, calls: number });
    return row;
  });
}

// Only over what `begin` wrote. If that fails it still says "begun".
function finish(storage, { key, value }, outcome) {
  storage.transactionSync(() => {
    const { kv } = storage;
    if (JSON.stringify(kv.get(key)) !== JSON.stringify(value)) throw new Error("not what was begun");
    writeRow(kv, key, { ...value, ended: Date.now(), outcome });
  });
}

// --- Stopping

const isSound = (closed) =>
  isObject(closed) &&
  [closed.revision, closed.since, closed.tries].every(isCount) &&
  [closed.confirmed, closed.retry].every(isTime) &&
  Array.isArray(closed.saved) &&
  closed.saved.every(isCount);

const isDone = ({ confirmed, revision }) => confirmed !== null && revision === REVISION;

/** Has the closed procedure begun for the object with this storage? */
export const isClosing = ({ kv }) => kv.get(CLOSED) !== undefined;

const isPending = (retry) => retry > Date.now() && retry <= Date.now() + TRY_AGAIN_MS;
const nextTry = (retry) => (isPending(retry) ? retry : Date.now() + TRY_AGAIN_MS); // never put off

// Reads and changes the record in one go. Throws, and changes nothing, when it is not what was written
// or is not kept.
function note(storage, change) {
  return storage.transactionSync(() => {
    const { kv } = storage;
    const known = kv.get(CLOSED);
    if (known !== undefined && !isSound(known)) throw new Error("not what was written");
    const none = { revision: REVISION, since: Date.now(), tries: 0, saved: [], retry: null, confirmed: null };
    const closed = { ...none, ...known };
    const next = { ...closed, revision: REVISION, ...change(closed) };
    writeRow(kv, CLOSED, next);
    return next;
  });
}

/** An alarm of an object for which it has begun. One that comes before the next try is due does nothing. */
export async function closedAlarm(object, soon) {
  const { storage } = object.ctx;
  const closed = storage.kv.get(CLOSED);
  const alarm = await storage.getAlarm().catch(() => null); // then it is better to try
  if (isSound(closed) && alarm === closed.retry && isPending(alarm)) return;
  await close(object, soon);
}

/**
 * Tries once to stop the container. Those that come together share one try. true: certainly gone, and
 * that is written down. false: not yet, and an alarm tries again. undefined, or an error: nothing is
 * certain to try again, so whoever asked must.
 */
export function close(object, soon) {
  return (object.closing ??= tryToClose(object, soon).finally(() => (object.closing = undefined)));
}

async function tryToClose(object, soon) {
  const { container, storage } = object.ctx;
  const { kv } = storage;
  const isCold = () => container.running === false;
  const known = kv.get(CLOSED);
  if (isSound(known) && isDone(known) && isCold()) {
    const alarm = await storage.getAlarm().catch(() => "unavailable");
    if (alarm === null && isCold()) return true;
  }

  const keep = (saved, alarm, retry) => {
    if (alarm === null || alarm === retry || saved.includes(alarm)) return saved;
    if (saved.length >= MOST_SAVED) throw new Error("too many alarms to save");
    return [...saved, alarm];
  };
  let isNoted = false;
  try {
    // That it must stop comes first, before any wait. What was confirmed before is no longer true if it
    // runs. From then on no other work sets an alarm, and each alarm that comes tries this again.
    const wasCold = isCold();
    note(storage, ({ tries, confirmed }) => ({ tries: tries + 1, confirmed: wasCold ? confirmed : null }));
    const alarm = await storage.getAlarm();
    const { retry } = note(storage, ({ saved, retry }) => ({
      saved: keep(saved, alarm, retry),
      retry: wasCold ? retry : nextTry(retry),
    }));
    if (!wasCold && alarm !== retry) await storage.setAlarm(retry); // in place of the old one
    await storage.sync(); // now it is on the disk
    isNoted = true;
  } catch {
    // What was set is not cancelled then, and nothing is confirmed. The container must stop anyway.
    console.error("the closed procedure could not be written down");
  }

  const isGone = await destroy(object, soon);
  if (!isGone && isClosing(storage) && (await storage.getAlarm()) === null) {
    await storage.setAlarm(nextTry(kv.get(CLOSED)?.retry));
  }
  if (!isNoted) return undefined;
  if (!isGone) return false;
  const last = await storage.getAlarm(); // work from before can have set one more
  if (!isCold()) return undefined;
  note(storage, ({ saved, retry, confirmed }) => ({
    saved: keep(saved, last, retry),
    confirmed: confirmed ?? Date.now(),
  }));
  await storage.deleteAlarm();
  return true;
}

// Only an answer in time, and a container that says it does not run, count. An answer that comes late
// is heard by nobody: the next try finds out.
async function destroy(object, soon) {
  const { container } = object.ctx;
  object.stops += 1; // what was allowed before is not allowed any more
  object.healthy = false;
  try {
    if (container.running !== false) await soon(container.destroy());
    return container.running === false;
  } catch {
    console.error("a container could not be stopped by the closed procedure");
    return false;
  }
}

// --- Looking. Reads what is stored, and asks nothing of the container but whether it runs

// Only what is named in `shape` gets out, and only when it is what it should be. null: there is none.
function pick(value, shape) {
  if (value === undefined || value === null) return null;
  if (typeof shape === "function") return shape(value) ? value : "unavailable";
  if (Array.isArray(shape) !== Array.isArray(value) || typeof value !== "object") return "unavailable";
  if (Array.isArray(shape)) return value.map((one) => pick(one, shape[0]));
  return Object.fromEntries(Object.entries(shape).map(([key, one]) => [key, pick(value[key], one)]));
}

const EACH = { api: isCount, reader: isCount };
const ALL = { gib: isCount, vcpu: isCount, gb: isCount, cost: isCount };
const LEASE = {
  epoch: isCount,
  until: isCount,
  paid: isCount,
  open: isFlag,
  use: (value) => ["price", "other"].includes(value),
  stoppedAt: isCount,
};
const isDay = (value) => typeof value === "string" && /^\d{4}-\d\d-\d\d$/.test(value);
const TODAY = { day: isDay, count: isCount };
const PERIOD = { from: isCount, to: isCount, spent: { price: EACH, other: EACH } };
const BOOK = { leases: { api: LEASE, reader: LEASE }, periods: [PERIOD] };
const APPROVAL = {
  revision: isCount,
  meteredAt: isCount,
  limits: ALL,
  price: EACH,
  rates: { gib: isCount, vcpu: isCount, gb: isCount },
  used: ALL,
  others: ALL,
};
const WHOLE_BOOK = { ...BOOK, seen: isCount, cleaned: isCount, periods: [{ ...PERIOD, ...APPROVAL }] };
const LOOKING = { at: isCount, asked: isCount, owed: isCount, failures: isCount };
const STOPPING = { at: isCount, names: [(value) => ["api", "reader"].includes(value)] };
const READER_LEASE = { epoch: isCount, until: isCount, stopBy: isCount, over: isFlag };
const CLOSING = { revision: isCount, since: isCount, tries: isCount, confirmed: isCount };

// `isGone` is what this very stop said, and true when none was asked for.
async function look(object, name, command, isGone) {
  const { container, storage } = object.ctx;
  const { kv } = storage;
  const alarm = await storage.getAlarm().catch(() => "unavailable");
  // Nothing is waited for from here, so all of it is from one moment.
  let closed = kv.get(CLOSED);
  const running = isFlag(container?.running) ? container.running : "unavailable";
  // It ran again, so the time at which it was gone is not true any more, also when it stops by itself.
  if (running === true && isSound(closed) && closed.confirmed !== null) {
    closed = note(storage, () => ({ confirmed: null }));
  }
  const seen = shutdown(object, closed, running, alarm);
  const state = isGone || seen === "unavailable" ? seen : "not_confirmed";
  const isRetry = alarm !== null && alarm === closed?.retry; // ours, and not a time that is to be kept
  const isSettled = ["not_asked", "drained"].includes(state);
  const answer = {
    object: name,
    gate: { open: false, revision: REVISION },
    at: Date.now(),
    running,
    shutdown: state,
    // Nothing is certain to try again by itself.
    operatorMustRetry: isGone === undefined || !(isSettled || (isSound(closed) && isRetry)),
    closed: pick(closed, CLOSING),
    alarms: { set: alarm, isRetry, saved: pick(closed?.saved, [isCount]) },
  };
  const isExport = command === "export";
  if (isExport) answer.audit = auditOf(kv);
  if (name === "reader") return { ...answer, counters: { lease: pick(kv.get("lease"), READER_LEASE) } };
  const book = kv.get("capacity");
  answer.counters = {
    today: pick(kv.get("today"), TODAY),
    book: pick(book, isExport ? WHOLE_BOOK : BOOK),
    looking: pick(kv.get("looking"), LOOKING),
    stopping: pick(kv.get("stopping"), STOPPING),
    lent: pick(kv.get("lent"), { epoch: isCount, until: isCount, stopBy: isCount }),
    pricing: kv.get("pricing") !== undefined,
  };
  // These say who started what, if only as hashes. They must be in the protected backup, and are not here.
  if (isExport) answer.withheld = withheld(kv, book);
  return answer;
}

function shutdown(object, closed, running, alarm) {
  if (closed === undefined) return "not_asked";
  if (!isSound(closed) || running === "unavailable" || alarm === "unavailable") return "unavailable";
  const isBusy = object.closing || object.halting || object.removing || object.starting;
  return isDone(closed) && !running && alarm === null && !isBusy ? "drained" : "not_confirmed";
}

function auditOf(kv) {
  try {
    const { calls, refused } = readAudit(kv);
    return { calls, refused: Object.values(refused).reduce((sum, { times }) => sum + times, 0) };
  } catch {
    return "unavailable";
  }
}

function withheld(kv, book) {
  const rows = (prefix) => {
    let count = 0;
    for (const _ of kv.list({ prefix })) count += 1;
    return count;
  };
  return {
    members: isObject(book?.members) ? Object.keys(book.members).length : book ? "unavailable" : null,
    starts: rows("capacity:start:"),
    deletedMembers: rows("capacity:gone:"),
  };
}
