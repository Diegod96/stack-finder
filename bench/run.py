"""Times Stack Finder on this Mac against the same work in containers. See README.md.

    make bench ARGS="native docker --sessions 3 --out /somewhere/outside/git"

Each session starts everything fresh, and only one runs at a time, also between two copies of this
program. The database is the checkout's own Postgres and is never counted.
"""

import argparse
import asyncio
import fcntl
import json
import math
import os
import re
import shutil
import signal
import socket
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

# Both answer the sample report without signing in, which the real app does not.
APP = "stack_finder.demo:app"
IN_DOCKER = {
    "command": f"sh -c 'stack-finder migrate && exec uvicorn {APP} --host 0.0.0.0 --port 8000'",
    "healthcheck": {
        "test": 'python -c "from urllib.request import urlopen;'
        " urlopen('http://127.0.0.1:8000/api/reports/sample')\""
    },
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
        self.broken = False
        self.whole_cpu: dict[str, float] = {}  # from macOS at the end. The api's is without load.py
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
        # A container that restarted takes its look along, and its numbers with it.
        self.broken = any(child.poll() is not None for child in self.children)
        for child in self.children:
            child.kill()
        for thread in self.threads:
            thread.join(5)

    def between(self, began: float, ended: float) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        near = [s for s in self.seen if began - TICK <= s["at"] <= ended + TICK]
        for part in dict.fromkeys(s["part"] for s in self.seen):
            mine = [s for s in near if s["part"] == part]
            out[part] = {
                k: max((s[k] for s in mine if k in s), default=None)
                for k in ("rss", "used", "own", "oom")
            } | {"cpu": self._cpu(part, ended) - self._cpu(part, began)}
        out["both"] = {k: self._together(near, k) for k in ("rss", "used")}
        return out

    def _cpu(self, part: str, at: float) -> float:
        """CPU seconds used up to a moment, drawn as a line between the two nearest looks."""
        looks = [(s["at"], s["cpu"]) for s in self.seen if s["part"] == part and "cpu" in s]
        before = max((x for x in looks if x[0] <= at), default=looks[0])
        after = min((x for x in looks if x[0] >= at), default=looks[-1])
        if after[0] <= before[0]:
            return before[1]
        return before[1] + (after[1] - before[1]) * (at - before[0]) / (after[0] - before[0])

    def _together(self, near: list[dict[str, Any]], what: str) -> int | None:
        """The most that both used at once: each look at the reader, and the app's nearest look."""
        app, reader = ([s for s in near if s["part"] == p and what in s] for p in ("api", "reader"))
        if not app or not reader:
            return None
        return max(r[what] + min(app, key=lambda a: abs(a["at"] - r["at"]))[what] for r in reader)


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
        if httpx_status(url) == 200:
            return
        time.sleep(0.02)
    raise SystemExit(f"{url} did not start")


@contextmanager
def native(reader: str) -> Iterator[Running]:
    port, reader_port = int(os.environ["API_PORT"]), int(os.environ["API_PORT"]) + 1
    # The reader gets no more than it does in its container.
    names = ("PATH", "HOME", "TMPDIR", "FIRECRAWL_CHROME_PATH")
    base = {k: os.environ[k] for k in names if k in os.environ}
    base |= {"FIRECRAWL_LOCAL_TOKEN": os.urandom(16).hex()}
    env = base | {"FIRECRAWL_LOCAL_URL": f"http://127.0.0.1:{reader_port}"}
    env |= {"DATABASE_URL": os.environ["DATABASE_URL"]}
    bin = REPO / "api/.venv/bin"
    quiet: dict[str, Any] = dict(env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    children = [
        subprocess.Popen(
            [reader, "serve", "--port", str(reader_port)],
            **quiet | {"env": base | {"FIRECRAWL_CLOUD": "off"}},
        )
    ]
    watch = Watch()
    try:
        until = time.time() + 20
        while httpx_status(f"http://127.0.0.1:{reader_port}/health") is None:
            if time.time() > until:
                raise SystemExit("the reader did not start")
            time.sleep(0.02)
        subprocess.run([bin / "stack-finder", "migrate"], check=True, **quiet)
        serve = [bin / "uvicorn", APP, "--port", str(port)]
        children.append(subprocess.Popen(serve, **quiet))
        ready(f"http://127.0.0.1:{port}/api/reports/sample")
        running = Running(f"http://127.0.0.1:{port}", [str(bin / "python")], watch, env)
        watch.processes(
            lambda: {"reader": [children[0].pid], "api": [children[1].pid, *running.loading]}
        )
        yield running
    finally:
        watch.stop()
        for part, child in [*zip(("reader", "api"), children, strict=False)][::-1]:
            child.send_signal(signal.SIGTERM)
            giving_up = threading.Timer(10, child.kill)
            giving_up.start()
            try:
                used = os.wait4(child.pid, 0)[2]  # with every child it waited for
                watch.whole_cpu[part] = used.ru_utime + used.ru_stime
            except ChildProcessError:  # it had already ended by itself
                pass
            giving_up.cancel()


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
    limits["api"] |= IN_DOCKER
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
        if subprocess.run([*compose, "ps", "-aq", "api", "reader"], **go).stdout.strip():
            raise SystemExit("The containers of `make up` are still there. Run `make down` first.")
        try:
            subprocess.run([*compose, "up", "-d", "--force-recreate", "api", "reader"], **go)
            ready(f"http://127.0.0.1:{port}/api/reports/sample")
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
    """Requests that need no reader, no AI and no sign-in, sent from the Mac to both."""
    lines: list[dict[str, Any]] = []
    async with httpx.AsyncClient(base_url=base, timeout=30) as http:
        report = (await http.get("/api/reports/sample")).json()
        body = {"report_id": "sample", "size": report["decision"]["inputs"]["size"]}
        calls = {
            "sample report": lambda: http.get("/api/reports/sample"),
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


def power() -> str:
    """macOS may slow the processor on battery, so sessions only compare in the same state."""
    said = [
        subprocess.run(["pmset", "-g", what], capture_output=True, text=True).stdout
        for what in ("batt", "live", "therm")
    ]
    source = re.search(r"'(.+?)'", said[0])
    mode = re.search(r"(?:lowpowermode|powermode)\s+(\d)", said[1])
    limit = re.search(r"CPU_Speed_Limit\s*=\s*(\d+)", said[2])
    return (
        f"{source[1] if source else 'unknown'}, power mode {mode[1] if mode else 'unknown'}, "
        f"CPU limit {limit[1] if limit else 'none'}"
    )


def free(port: int) -> None:
    """Otherwise what is already there would be timed, or stopped at the end."""
    try:
        socket.create_connection(("127.0.0.1", port), 1).close()
    except OSError:
        return
    raise SystemExit(f"Port {port} is in use. Stop `make up` or `make api` first.")


def session(target: str, phases: str, quotes: str, reader: str) -> dict[str, Any]:
    caps = CAPS[target]
    for port in (0, 1):
        free(int(os.environ["API_PORT"]) + port)
    before = time.time()
    with native(reader) if caps is None else docker(caps) as running:
        start = time.time() - before
        time.sleep(3)  # so that the start itself is not in the first numbers
        lines: list[dict[str, Any]] = [dict(phase="nothing", began=time.time(), at_once=0)]
        time.sleep(3)  # what being looked at costs
        lines[0] |= {"ended": time.time(), "pages": 0}
        lines += asyncio.run(ask_api(running.api)) if "warm" in phases else []
        for phase in phases.split(","):
            lines += running.run(phase, quotes)
        time.sleep(TICK * 2)
        watch = running.watch
        for line in lines:
            if "began" in line:
                line["use"] = watch.between(line["began"], line["ended"])
        looked = {
            part: max(s["cpu"] for s in watch.seen if s["part"] == part and "cpu" in s)
            for part in ("api", "reader")
        }
    if watch.broken:
        raise SystemExit(f"{target}: a container restarted, so this session does not count")
    out = {"target": target, "start": start, "at": before, "lines": lines, "seen": watch.seen}
    return out | {"cpu_looked": looked, "cpu_whole": watch.whole_cpu}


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
            nearest = math.ceil(0.95 * len(took)) - 1
            bad = sum(bool(x.get("failure") or x.get("missing")) for x in lines)
            runs = [x for x in lines if "began" in x]
            rate = cpu = "-"
            if runs:
                pages = sum(x["pages"] for x in runs)
                rate = f"{pages / sum(x['ended'] - x['began'] for x in runs):.2f}"
                spent = sum(x["use"][p]["cpu"] for x in runs for p in ("api", "reader"))
                cpu = f"{spent / pages:.3f}"
            out.append(
                f"| {phase} | {target} | {len(took)} | {statistics.median(took):.3f} "
                f"| {took[nearest]:.3f} | {rate} | {cpu} | {bad} |"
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
            if uses:
                columns = ["api used", "reader used", "both used", "api rss", "reader rss"]
                peak: list[Any] = []
                for part, k in (c.split() for c in columns):
                    known = [u[part][k] for u in uses if u[part][k] is not None]
                    peak.append(round(max(known) / 2**20) if known else "—")
                out.append(f"| {phase} | {target} | {' | '.join(map(str, peak))} |")
    out += ["", "| Target | Sessions | Start, s | Out-of-memory kills |", "|---|--:|--:|--:|"]
    for target in targets:
        mine = [s for s in sessions if s["target"] == target]
        counts = [
            max((x["use"][p]["oom"] or 0 for x in s["lines"] if "use" in x), default=0)
            for s in mine
            for p in ("api", "reader")
        ]
        kills = "—" if CAPS[target] is None else sum(counts)
        starts = ", ".join(f"{s['start']:.1f}" for s in mine)
        out.append(f"| {target} | {len(mine)} | {starts} | {kills} |")
    states = {s["power"] for s in sessions}
    warning = "DIFFERENT, do not compare: " if len(states) > 1 else ""
    return "\n".join([*out, "", f"Power: {warning}{'; '.join(sorted(states))}", parity(sessions)])


def parity(sessions: list[dict[str, Any]]) -> str:
    """Whether every target gave the same whole text for the same page, each time."""
    if len({json.dumps(s["inputs"], sort_keys=True) for s in sessions}) > 1:
        return "Not compared: the test pages were not the same in every session."
    texts: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for s in sessions:
        for x in s["lines"]:
            if "sha256" in x and not x["phase"].startswith("heavy"):  # those change by themselves
                good = not x["failure"] and not x.get("missing")
                texts[x["url"]][s["target"]].add(x["sha256"] if good else "failed")
    targets = {s["target"] for s in sessions}
    odd = {
        url: {target: sorted(found)[:2] for target, found in by.items()}
        for url, by in texts.items()
        if set(by) != targets or len(set[str]().union(*by.values())) > 1 or "failed" in str(by)
    }
    same = f"{len(texts) - len(odd)} of {len(texts)}"
    return f"Same output from {', '.join(sorted(targets))}: {same}. Not: {odd}"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("target", nargs="*", choices=[*CAPS, []], help="none: only add up")
    parser.add_argument("--out", type=Path, required=True, help="a folder outside git")
    parser.add_argument("--sessions", type=int, default=3)
    parser.add_argument("--phases", default="network,first,warm")
    parser.add_argument("--reader", default=shutil.which("firecrawl-local"), help="for native")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    for _ in range(args.sessions):
        for target in args.target:
            with open(LOCK, "w") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                before, state = asyncio.run(load.inputs()), power()
                done = session(target, args.phases, json.dumps(before["quotes"]), args.reader)
                if asyncio.run(load.inputs()) != before:
                    raise SystemExit("The test pages changed, so this session does not count")
            state = " / ".join(dict.fromkeys([state, power()]))
            done |= {"load": os.getloadavg(), "inputs": before["sha256"], "power": state}
            (args.out / f"{int(done['at'])}-{target}.json").write_text(json.dumps(done))
            print(f"{target}: done in {time.time() - done['at']:.0f} s", file=sys.stderr)
            time.sleep(2)  # lets another copy of this program take its turn
    files = sorted(args.out.glob("*.json"))
    print(summary([json.loads(f.read_text()) for f in files]))


if __name__ == "__main__":
    main()
