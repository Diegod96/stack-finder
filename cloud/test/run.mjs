// node cloud/test/run.mjs <files>: `node --test`, but a file without tests, or with a skipped one,
// fails too.
import { run } from "node:test";
import { spec } from "node:test/reporters";
import { resolve } from "node:path";

const files = process.argv.slice(2).map((file) => resolve(file));
const whole = new Set();
let failed = files.length === 0;
// One of them uses the page's own TypeScript.
const execArgv = ["--experimental-strip-types", "--disable-warning=ExperimentalWarning", "--disable-warning=MODULE_TYPELESS_PACKAGE_JSON"];
run({ files, concurrency: true, execArgv })
  .on("test:fail", () => (failed = true))
  .on("test:summary", ({ file, success, counts }) => {
    if (success && counts.passed && counts.passed === counts.tests) whole.add(file);
  })
  .on("close", () => {
    const wrong = files.filter((file) => !whole.has(file));
    if (wrong.length) console.error(`Failed, empty or skipped: ${wrong.join(", ")}`);
    process.exitCode = failed || wrong.length ? 1 : 0;
  })
  .compose(spec)
  .pipe(process.stdout);
