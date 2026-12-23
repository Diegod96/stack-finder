"""Times Stack Finder on this Mac against the same work in containers. See README.md.

    make bench ARGS="native docker --sessions 3 --out /somewhere/outside/git"

Each session starts everything fresh, and only one runs at a time, also between two copies of this
program. The database is the checkout's own Postgres and is never counted.
"""

import argparse
import asyncio
import fcntl
import json
import os
import re
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from collections import defaultdict
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx
import load

REPO = Path(__file__).parent.parent
LOCK = Path(tempfile.gettempdir()) / "stack-finder-bench.lock"
TICK = 0.25  # seconds between looks at memory

# What each target may use. Two shared CPUs and the memory split stand in for a small server.
CAPS: dict[str, dict[str, Any] | None] = {
    "native": None,
    "docker": {"api": 0, "reader": 0},
    "docker-2gb": {"cpus": "0,1", "api": "512m", "reader": "1536m"},
    "docker-4gb": {"cpus": "0,1", "api": "1g", "reader": "3g"},
}

# Only shell builtins, so that looking costs next to nothing.
LOOK = r"""
exec 9<> <(:)
while :; do
  rss=0
  for f in /proc/[0-9]*/status; do
    while read -r k v _; do [ "$k" = VmRSS: ] && rss=$((rss + v)); done < "$f"
  done 2>/dev/null
  read -r now < /sys/fs/cgroup/memory.current
  while read -r k v; do case $k in anon) anon=$v;; shmem) shmem=$v;; inactive_file) idle=$v;;
  esac; done < /sys/fs/cgroup/memory.stat
  while read -r k v; do [ "$k" = usage_usec ] && cpu=$v; done < /sys/fs/cgroup/cpu.stat
  while read -r k v; do [ "$k" = oom_kill ] && oom=$v; done < /sys/fs/cgroup/memory.events
  echo "$EPOCHREALTIME $cpu $((rss * 1024)) $((now - idle)) $((anon + shmem)) $oom"
  read -rt TICK -u 9
done
""".replace("TICK", str(TICK))


class Watch:
    """Memory and CPU of the app and the reader, each with all its processes."""

    def __init__(self) -> None:
        self.seen: list[dict[str, Any]] = []
        self.stopped = threading.Event()
        self.children: list[subprocess.Popen[str]] = []
        self.threads: list[threading.Thread] = []

    def _go(self, work: Callable[[], None]) -> None:
        self.threads.append(threading.Thread(target=work, daemon=True))
        self.threads[-1].start()

    def container(self, part: str, name: str) -> None:
        child = subprocess.Popen(
            ["docker", "exec", name, "bash", "-c", LOOK],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        self.children.append(child)

        def work() -> None:
            assert child.stdout
            for line in child.stdout:
                at, cpu, rss, used, own, oom = line.split()
                self.seen.append(
                    dict(part=part, at=float(at), cpu=int(cpu) / 1e6, rss=int(rss))
                    | dict(used=int(used), own=int(own), oom=int(oom))
                )

        self._go(work)

    def processes(self, roots: Callable[[], dict[str, list[int]]]) -> None:
        cpu: dict[str, dict[int, float]] = defaultdict(dict)

        def work() -> None:
            while not self.stopped.wait(TICK):
                for part, pids in trees(roots()).items():
                    for pid, (seconds, _) in pids.items():
                        cpu[part][pid] = max(seconds, cpu[part].get(pid, 0))
                    self.seen.append(
                        dict(part=part, at=time.time(), cpu=sum(cpu[part].values()))
                        | dict(rss=sum(rss for _, rss in pids.values()))
                    )

        def footprints() -> None:  # slower, so on its own
            while not self.stopped.wait(TICK * 2):
                for part, pids in trees(roots()).items():
                    if used := footprint([*pids]):
                        self.seen.append(dict(part=part, at=time.time(), used=used))

        self._go(work)
        self._go(footprints)

    def stop(self) -> None:
        self.stopped.set()
        for child in self.children:
            child.kill()
        for thread in self.threads:
            thread.join(5)

    def between(self, began: float, ended: float) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for part in ("api", "reader"):
            mine = [s for s in self.seen if s["part"] == part]
            inside = [s for s in mine if began - TICK <= s["at"] <= ended + TICK]
            cpu = [s["cpu"] for s in inside if "cpu" in s]
            out[part] = {
                k: max((s[k] for s in inside if k in s), default=0)
                for k in ("rss", "used", "own", "oom")
            } | {"cpu": max(cpu) - min(cpu) if cpu else 0}
        both: dict[int, dict[str, dict[str, float]]] = defaultdict(lambda: defaultdict(dict))
        for s in self.seen:
            if began - TICK <= s["at"] <= ended + TICK:
                for k in ("rss", "used"):
                    if k in s:
                        both[int(s["at"])][k][s["part"]] = max(
                            s[k], both[int(s["at"])][k].get(s["part"], 0)
                        )
        out["both"] = {
            k: max((sum(b[k].values()) for b in both.values()), default=0) for k in ("rss", "used")
        }
        return out


def trees(roots: dict[str, list[int]]) -> dict[str, dict[int, tuple[float, int]]]:
    """Every process under the roots: its CPU seconds and resident bytes."""
    lines = subprocess.run(
        ["ps", "-axo", "pid=,ppid=,rss=,time=,command="], capture_output=True, text=True
    ).stdout.splitlines()
    rows: dict[int, tuple[int, float, int, str]] = {}
    for line in lines:
        pid, ppid, rss, spent, command = [*line.split(None, 4), ""][:5]
        minutes, seconds = spent.rsplit(":", 1)
        whole = sum(int(n) * 60**i for i, n in enumerate(reversed(minutes.split(":")), 1))
        rows[int(pid)] = (int(ppid), whole + float(seconds), int(rss) * 1024, command)
    out: dict[str, dict[int, tuple[float, int]]] = {}
    for part, pids in roots.items():
        mine = set(pids)
        # Chrome's crash handler leaves the tree, but still names the reader's profile folder.
        marks = [f"firecrawl-local-chrome-{pid}-" for pid in pids]
        grew = True
        while grew:
            more = {
                pid
                for pid, (ppid, _, _, command) in rows.items()
                if pid not in mine and (ppid in mine or any(m in command for m in marks))
            }
            mine |= more
            grew = bool(more)
        out[part] = {pid: rows[pid][1:3] for pid in mine if pid in rows}
    return out


def footprint(pids: list[int]) -> int:
    """What macOS says these processes really use, with shared memory counted once."""
    said = subprocess.run(["footprint", *map(str, pids)], capture_output=True, text=True).stdout
    found = re.search(r"Summary Footprint:\s*([\d.]+) (\w+)", said) or re.search(
        r"Footprint:\s*([\d.]+) (\w+)", said
    )
    size = {"B": 1, "KB": 2**10, "MB": 2**20, "GB": 2**30}
    return int(float(found[1]) * size[found[2]]) if found else 0


# --- Starting it both ways ----------------------------------------------------


class Running:
    def __init__(self, api: str, load: list[str], watch: Watch, env: dict[str, str]) -> None:
        self.api, self.load, self.watch, self.env = api, load, watch, env
        self.loading: list[int] = []

    def run(self, phases: str, quotes: str) -> list[dict[str, Any]]:
        with open(REPO / "bench/load.py") as program:
            child = subprocess.Popen(
                [*self.load, "-", phases, quotes],
                stdin=program,
                stdout=subprocess.PIPE,
                text=True,
                env=self.env,
            )
            self.loading[:] = [child.pid]
            said, _ = child.communicate()
            self.loading.clear()
        if child.returncode:
            raise SystemExit(f"load.py failed: {phases}")
        return [json.loads(line) for line in said.splitlines()]


def ready(url: str, seconds: float = 60) -> None:
    until = time.time() + seconds
    while time.time() < until:
        try:
            if httpx.get(url, timeout=5).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.02)
    raise SystemExit(f"{url} did not start")


@contextmanager
def native(reader: str) -> Iterator[Running]:
    port, reader_port = int(os.environ["API_PORT"]), int(os.environ["API_PORT"]) + 1
    env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY")}
    env |= {"FIRECRAWL_CLOUD": "off", "FIRECRAWL_LOCAL_TOKEN": "bench"}
    env |= {"FIRECRAWL_LOCAL_URL": f"http://127.0.0.1:{reader_port}"}
    bin = REPO / "api/.venv/bin"
    quiet: dict[str, Any] = dict(env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    children = [subprocess.Popen([reader, "serve", "--port", str(reader_port)], **quiet)]
    watch = Watch()
    try:
        until = time.time() + 20
        while httpx_status(f"http://127.0.0.1:{reader_port}/health") is None:
            if time.time() > until:
                raise SystemExit("the reader did not start")
            time.sleep(0.02)
        subprocess.run([bin / "stack-finder", "migrate"], check=True, **quiet)
        serve = [bin / "uvicorn", "stack_finder.app:app", "--port", str(port)]
        children.append(subprocess.Popen(serve, **quiet))
        ready(f"http://127.0.0.1:{port}/api/products")
        running = Running(f"http://127.0.0.1:{port}", [str(bin / "python")], watch, env)
        watch.processes(
            lambda: {"reader": [children[0].pid], "api": [children[1].pid, *running.loading]}
        )
        yield running
    finally:
        watch.stop()
        for child in children[::-1]:
            child.send_signal(signal.SIGTERM)
            try:
                child.wait(10)
            except subprocess.TimeoutExpired:
                child.kill()


def httpx_status(url: str) -> int | None:
    try:
        return httpx.get(url, timeout=5).status_code
    except httpx.HTTPError:
        return None


@contextmanager
def docker(caps: dict[str, Any]) -> Iterator[Running]:
    limits = {
        part: {"mem_limit": caps[part], "memswap_limit": caps[part]}
        | ({"cpuset": caps["cpus"]} if "cpus" in caps else {})
        for part in ("api", "reader")
    }
    port = os.environ["API_PORT"]
    env = os.environ | {"READER_TOKEN": os.urandom(16).hex()}
    watch = Watch()
    with tempfile.NamedTemporaryFile("w", suffix=".json") as file:
        json.dump({"services": limits}, file)
        file.flush()
        compose = ["docker", "compose", "--project-directory", str(REPO)]
        for name in (REPO / "compose.yaml", REPO / "compose.app.yaml", file.name):
            compose += ["-f", str(name)]
        go: dict[str, Any] = dict(env=env, check=True, capture_output=True, text=True)
        try:
            subprocess.run([*compose, "up", "-d", "--force-recreate", "api", "reader"], **go)
            ready(f"http://127.0.0.1:{port}/api/products")
            ids = {
                part: subprocess.run([*compose, "ps", "-q", part], **go).stdout.strip()
                for part in ("api", "reader")
            }
            for part, id in ids.items():
                watch.container(part, id)
            load = ["docker", "exec", "-i", ids["api"], "python"]
            yield Running(f"http://127.0.0.1:{port}", load, watch, env)
        finally:
            watch.stop()
            subprocess.run([*compose, "rm", "-sf", "api", "reader"], **go)


# --- One session --------------------------------------------------------------


async def ask_api(base: str) -> list[dict[str, Any]]:
    """Requests that need no reader and no AI, sent from the Mac to both."""
    lines: list[dict[str, Any]] = []
    async with httpx.AsyncClient(base_url=base, timeout=30) as http:
        report = (await http.get("/api/reports/sample")).json()
        body = {"report_id": "sample", "inputs": report["decision"]["inputs"]}
        calls = {
            "sizes": lambda: http.get("/api/sizes"),
            "products (database)": lambda: http.get("/api/products"),
            "decide (ranking)": lambda: http.post("/api/decide", json=body),
        }
        for name, call in calls.items():
            for at_once in (1, 5):
                phase = f"{name} x{at_once}"
                left = [None] * 100

                async def worker(
                    name: str = name, call: Any = call, phase: str = phase, left: Any = left
                ) -> None:
                    while left:
                        left.pop()
                        started = time.time()
                        got = await call()
                        lines.append(
                            dict(phase=phase, at=started, seconds=time.time() - started)
                            | dict(url=name, failure=None if got.is_success else got.status_code)
                            | dict(sha256=load.sha(got.content))
                        )

                began = time.time()
                await asyncio.gather(*(worker() for _ in range(at_once)))
                lines.append(
                    dict(phase=phase, began=began, ended=time.time(), pages=100, at_once=at_once)
                )
    return lines


def session(target: str, phases: str, quotes: str, reader: str) -> dict[str, Any]:
    caps = CAPS[target]
    before = time.time()
    with native(reader) if caps is None else docker(caps) as running:
        start = time.time() - before
        time.sleep(3)  # so that the start itself is not in the first numbers
        lines = asyncio.run(ask_api(running.api)) if "warm" in phases else []
        for phase in phases.split(","):
            lines += running.run(phase, quotes)
        for line in lines:
            if "began" in line:
                line["use"] = running.watch.between(line["began"], line["ended"])
        return {"target": target, "start": start, "at": before, "lines": lines}


# --- What it adds up to -------------------------------------------------------


def summary(sessions: list[dict[str, Any]]) -> str:
    targets = list(dict.fromkeys(s["target"] for s in sessions))
    out = ["| Work | Target | Pages | Median s | p95 s | Pages/s | CPU s/page | Bad |"]
    out += ["|---|---|--:|--:|--:|--:|--:|--:|"]
    phases = dict.fromkeys(x["phase"] for s in sessions for x in s["lines"])
    for phase in phases:
        for target in targets:
            lines = [x for s in sessions if s["target"] == target for x in s["lines"]]
            lines = [x for x in lines if x["phase"] == phase]
            took = sorted(x["seconds"] for x in lines if "seconds" in x)
            if not took:
                continue
            bad = sum(bool(x.get("failure") or x.get("missing")) for x in lines)
            runs = [x for x in lines if "began" in x]
            rate = cpu = "-"
            if runs:
                pages = sum(x["pages"] for x in runs)
                rate = f"{pages / sum(x['ended'] - x['began'] for x in runs):.2f}"
                spent = sum(x["use"][p]["cpu"] for x in runs for p in ("api", "reader"))
                cpu = f"{spent / pages:.3f}"
            p95 = took[min(len(took) - 1, int(len(took) * 0.95))]
            out.append(
                f"| {phase} | {target} | {len(took)} | {statistics.median(took):.3f} "
                f"| {p95:.3f} | {rate} | {cpu} | {bad} |"
            )
    out += ["", "| Peak memory, MiB | Target | App | Reader | Both | App RSS | Reader RSS |"]
    out += ["|---|---|--:|--:|--:|--:|--:|"]
    for phase in phases:
        for target in targets:
            uses = [
                x["use"]
                for s in sessions
                if s["target"] == target
                for x in s["lines"]
                if x["phase"] == phase and "use" in x
            ]
            if uses and " x" in phase:
                columns = ["api used", "reader used", "both used", "api rss", "reader rss"]
                peak = [
                    round(max(u[part][k] for u in uses) / 2**20)
                    for part, k in (c.split() for c in columns)
                ]
                out.append(f"| {phase} | {target} | {' | '.join(map(str, peak))} |")
    out += ["", "| Target | Sessions | Start, s | Out-of-memory kills |", "|---|--:|--:|--:|"]
    for target in targets:
        mine = [s for s in sessions if s["target"] == target]
        kills = sum(
            max((x["use"][p]["oom"] for x in s["lines"] if "use" in x), default=0)
            for s in mine
            for p in ("api", "reader")
        )
        starts = ", ".join(f"{s['start']:.1f}" for s in mine)
        out.append(f"| {target} | {len(mine)} | {starts} | {kills} |")
    return "\n".join([*out, "", parity(sessions)])


def parity(sessions: list[dict[str, Any]]) -> str:
    """Whether every target gave the same text for the same page."""
    texts: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for s in sessions:
        for x in s["lines"]:
            fixed = x.get("url") in load.INPUTS or "missing" not in x
            if fixed and "sha256" in x and not x["failure"]:
                texts[x["url"]][s["target"]].add(x["sha256"])
    differ = [u for u, by in texts.items() if len(set[str]().union(*by.values())) > 1]
    return f"Same output everywhere: {len(texts) - len(differ)} of {len(texts)}. Not: {differ}"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("target", nargs="*", choices=[*CAPS, []], help="none: only add up")
    parser.add_argument("--out", type=Path, required=True, help="a folder outside git")
    parser.add_argument("--sessions", type=int, default=3)
    parser.add_argument("--phases", default="network,first,warm")
    parser.add_argument("--reader", default=shutil.which("firecrawl-local"), help="for native")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    before = asyncio.run(load.inputs()) if args.target else None
    for _ in range(args.sessions):
        for target in args.target:
            with open(LOCK, "w") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                assert before
                done = session(target, args.phases, json.dumps(before["quotes"]), args.reader)
            done |= {"load": os.getloadavg(), "inputs": before["sha256"]}
            (args.out / f"{int(done['at'])}-{target}.json").write_text(json.dumps(done))
            print(f"{target}: done in {time.time() - done['at']:.0f} s", file=sys.stderr)
            time.sleep(2)  # lets another copy of this program take its turn
    if before and asyncio.run(load.inputs()) != before:
        print("WARNING: the test pages changed during the run", file=sys.stderr)
    files = sorted(args.out.glob("*.json"))
    print(summary([json.loads(f.read_text()) for f in files]))


if __name__ == "__main__":
    main()
