"""Reads Dockerfiles, compose files and Kubernetes files as text, one line at a time."""

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from decimal import Decimal
from itertools import pairwise

COMPOSE = re.compile(r"(^|/)(docker-)?compose[^/]*\.ya?ml$")
DOCKERFILE = re.compile(r"(^|/)((Docker|Container)file(\.[\w-]+)?|[\w.-]+\.dockerfile)$", re.I)
_HELM = re.compile(r"(^|/)values\.ya?ml$")
# Helm fills in its templates from the values. An overlay changes a setup that is already counted.
KUBERNETES = re.compile(
    rf"{_HELM.pattern}|^(?!(.*/)?(templates|overlays?)/)(.*/)?"
    r"(((k8s|kube|kubernetes|manifests?|deploy(ment)?s?|kustomize)/.*)"
    r"|((k8s|kubernetes|deployment|statefulset)[\w.-]*))\.ya?ml$"
)
_DOCKER_FOLDER = re.compile(r"(^|/)(docker|containers?|deploy(ment)?)/", re.I)


# --- Dockerfiles -------------------------------------------------------------


def app_dockerfile(files: dict[str, list[str]], linked: str) -> tuple[str, int] | None:
    """The Dockerfile that runs the app, and the line its final image starts on.

    A project can have others, for helpers and for building packages. The app's own is at the
    top or linked from there, or opens a port, or is in a Docker folder.
    """

    def order(path: str) -> tuple[bool, bool, bool, bool, bool, int]:
        name = path.rpartition("/")[2].lower()
        return (
            path != linked,
            "/" in path,
            bool(_PROXY.search(path)),
            not _opens_port(files[path]),
            name.endswith(".dockerfile"),
            path.count("/"),
        )

    for path in sorted(files, key=order):
        lines = files[path]
        starts = [i for i, line in enumerate(lines) if re.match(r"\s*FROM\s+\S", line, re.I)]
        port = _opens_port(lines)
        if starts and (path == linked or "/" not in path or port or _DOCKER_FOLDER.search(path)):
            return path, max((i for i in starts if i < port), default=starts[0])
    return None


def _opens_port(lines: list[str]) -> int:
    """The line that opens a port. 0 when there is none, as an image has to start first."""
    return next((i for i, line in enumerate(lines) if re.match(r"\s*EXPOSE\s", line, re.I)), 0)


def kept_folder(lines: list[str]) -> int | None:
    """The line where a Dockerfile says a folder outlives the container."""
    for index, line in enumerate(lines):
        if re.match(r"\s*VOLUME\s", line, re.I) and not re.search(r"\b(te?mp|cache|logs?)\b", line):
            return index
    return None


# --- Compose files -----------------------------------------------------------

_WORKER = re.compile(r"worker|celery|sidekiq", re.I)
# The options of a web server can say how many workers it has. That is still one web server.
_RUNS_WORKER = re.compile(
    r"^(?!.*\b(?:g|uv|hyper)icorn\b).*(?:(?<![\w-])[\w:-]*worker|celery|sidekiq)", re.I
)
_JOBS = re.compile(r"(^|[-_.])(jobs?|queues?|scheduler|cron|beat|consumers?)($|[-_.])", re.I)
# These answer requests or keep data, even when only a proxy in front of them opens a port.
_SERVES = re.compile(
    r"(^|[-_.])(web|www|app|api|server|backend|frontend|ui|client|site|php|fpm"
    r"|db|database|postgres|mysql|mariadb|redis|cache|storage)($|[-_.\d])",
    re.I,
)
_PROXY = re.compile(r"nginx|caddy|proxy|traefik|gateway", re.I)  # Passes requests to the app.
_ONCE = re.compile(r"(^|[\s:_./-])(migrat\w*|init|seed\w*|setup|tests?|lint|build)($|[\s:_./-])")
_DATA_FOLDER = re.compile(
    r"""^\s*(?:-|target:)(?:.*:|\s)\s*["']?/[^:"']*\b(?:data|storage|uploads?|media)\b"""
)
MAX_SERVICES = 100  # A file with more was made to be slow.


@dataclass
class Service:
    name: str
    line: int
    body: list[tuple[int, str]] = field(default_factory=list[tuple[int, str]])

    def has(self, pattern: str) -> bool:
        return any(re.match(rf"\s*{pattern}", line) for _, line in self.body)

    def value(self, key: str) -> str:
        rule = re.compile(rf"\s*{key}:(.{{0,2000}})")
        return next((m[1] for _, line in self.body if (m := rule.match(line))), "")


def services(lines: list[str]) -> list[Service]:
    found: list[Service] = []
    inside, indent = False, 0
    for index, line in enumerate(lines):
        depth = len(line) - len(line.lstrip())
        if not line.strip():
            continue
        if depth == 0:
            inside, indent = line.startswith("services:"), 0
        elif inside:
            indent = indent or depth
            if depth > indent and found:
                found[-1].body.append((index, line))
            elif match := re.match(r"""\s*["']?([\w.-]+)["']?:""", line):
                found.append(Service(match[1], index))
    return found[:MAX_SERVICES]


def _own_image(image: str, full_name: str) -> bool:
    owner, _, repo = full_name.lower().partition("/")
    words = re.findall(r"\w[\w.-]*", image.lower())
    return any(word in (owner, repo) or word.startswith(f"{repo}-") for word in words)


def own_services(found: list[Service], full_name: str) -> list[Service]:
    """The services that run the project's own code, not a database or a proxy it uses."""
    return [
        service
        for service in found
        if service.has("build:") or _own_image(service.value("image"), full_name)
    ]


def workers(found: list[Service], text: str, full_name: str) -> list[Service]:
    """Services that keep running beside the app and answer no requests."""
    own = own_services(found, full_name)
    open_to_all = [
        service.name for service in own if service.has("ports:") and not _PROXY.search(service.name)
    ]
    called = set(re.findall(r"//([\w.-]{1,60})", text))
    ended = set(re.findall(r"(?<![\w.-])([\w.-]{1,60}):\s+condition: service_completed", text))

    def works(service: Service) -> bool:
        name, command = service.name, service.value("command")
        if _WORKER.search(name) or (_RUNS_WORKER.search(command) and not service.has("ports:")):
            return True
        return (
            service in own
            and any(other != name for other in open_to_all)
            and bool(_JOBS.search(name) or not (_SERVES.search(name) or _PROXY.search(name)))
            and not service.has(r"(ports|expose|profiles):|.*traefik|restart:\s*[\"']?no\b")
            and not _ONCE.search(f"{name} {command}")
            and name not in called | ended
        )

    return [service for service in found if works(service)]


def data_folder(found: list[Service], full_name: str) -> int | None:
    """The line where the project's own service is given a data folder that is kept."""
    for service in own_services(found, full_name):
        inside = False
        in_memory = any("tmpfs" in line for _, line in service.body)
        for index, line in service.body:
            if key := re.match(r"\s*(\w+):\s*(?:#.*)?$", line):
                inside = key[1] == "volumes"
            elif inside and _DATA_FOLDER.match(line) and not (in_memory and "target:" in line):
                return index
    return None


# --- The memory a project asks for -------------------------------------------

_KEY = re.compile(r"""( *)(- +)?["']?([\w./-]{1,100})["']?:(?:\s+(\S.*))?$""")
_INLINE = re.compile(r"""["']?([\w./-]{1,100})["']?\s*:\s*(\{)?([^,{}]*)|\}""")
_MAX_LINE = 2_000  # Longer lines are generated.
_MAX_DEPTH = 20
# Not the project's own process, even when it builds the image itself.
_STORE = re.compile(
    r"(^|[-_./])(db|database|postgres\w*|pg\w*|mysql|mariadb|mongo\w*|redis|valkey|cache|memcached"
    r"|minio|rabbitmq|kafka|elasticsearch|opensearch|clickhouse)($|[-_./:])",
    re.I,
)
# The parts of a Helm chart that run the project's own image when they do not name another.
_OWN_PART = re.compile(
    r"[\w-]*worker|web|www|apps?|api|server|backend|frontend|ui|scheduler|beat|celery|sidekiq",
    re.I,
)
_FOR_DEVELOPING = re.compile(r"[._-](dev\w*|local|debug)\b[^/]*$", re.I)
_AMOUNT = re.compile(r"""["']?(\d{1,15}(?:\.\d{1,6})?)([a-zA-Z]{0,2})["']?""")
_POWERS = {"": 0, "b": 0, "k": 1, "m": 2, "g": 3, "t": 4}

Entry = tuple[tuple[str, ...], str, int]
Ask = tuple[str, int, Decimal]


def _entries(lines: list[str], start: int = 0) -> Iterator[Entry]:
    """Each value in a YAML file with the keys above it and its line. Items of a list have a
    number for a key."""
    above: list[tuple[int, str]] = []
    for index, line in enumerate(lines, start):
        if len(line) > _MAX_LINE or not (match := _KEY.match(line.rstrip())):
            continue
        depth, item = len(match[1]), match[2] or ""
        # A list can start right below its key, without more space.
        while above and (above[-1][0] > 2 * depth if item else above[-1][0] >= 2 * depth):
            above.pop()
        if item:
            above.append((2 * depth + 1, f"#{index}"))
        above.append((2 * (depth + len(item)), match[3]))
        if len(above) > _MAX_DEPTH:
            continue
        path, value = tuple(key for _, key in above), match[4] or ""
        if not value.startswith("{"):
            yield path, value, index
            continue
        inside = list(path)
        for part in _INLINE.finditer(value, 1):
            if part[0] == "}":
                inside = inside[: max(len(path), len(inside) - 1)]
            elif part[2]:
                inside = [*inside, part[1]][:_MAX_DEPTH]
            else:
                yield (*inside, part[1]), part[3].strip(), index


def _gb(text: str, *, docker: bool = False) -> Decimal | None:
    """512Mi and 512m are both 0.5 GB, as memory is sold in powers of 1024 under either name."""
    if docker:  # The amount used when nobody sets the variable.
        text = re.sub(r"\$\{\w+:?-([^{}]*)\}", r"\1", text)
    if not (match := _AMOUNT.fullmatch(text.strip())):
        return None
    unit = match[2]
    if not docker and unit == "m":
        return None  # A thousandth of a byte.
    power = _POWERS.get(unit[:1].lower())
    if power is None or unit[1:].lower() not in ("", "i", "b"):
        return None
    return round(Decimal(match[1]) * 1024**power / 1024**3, 4)


def memory_asks(files: dict[str, list[str]], full_name: str) -> list[Ask]:
    """The memory each of the project's own processes asks for: path, line and GB.

    Requests only, as a limit says what is allowed and not what is needed. Each compose file, Helm
    chart and Kubernetes folder is one way to run the whole project, so they are never added up.
    The one that asks for most counts.
    """
    ways: dict[str, dict[tuple[str, ...], Ask]] = {}
    for path in sorted(files, key=lambda p: (p.count("/"), p)):
        if _FOR_DEVELOPING.search(path):
            continue
        way = path
        if COMPOSE.search(path):
            asks = _compose_asks(files[path], full_name)
        elif _HELM.search(path):
            asks = [] if _STORE.search(path) else _helm_asks(files[path], full_name)
        elif KUBERNETES.search(path):
            way = path.rpartition("/")[0]
            asks = _kubernetes_asks(files[path], full_name)
        else:
            continue
        for process, index, gb in asks:
            ways.setdefault(way, {}).setdefault(process, (path, index, gb))
    most = max(ways.values(), key=lambda way: sum(gb for _, _, gb in way.values()), default={})
    return [ask for ask in most.values() if ask[2]]


def _compose_asks(
    lines: list[str], full_name: str
) -> Iterator[tuple[tuple[str, ...], int, Decimal]]:
    own = {
        service.name
        for service in own_services(services(lines), full_name)
        if not _STORE.search(service.name)
        and not _ONCE.search(service.name)
        and not service.has(r"profiles:|restart:\s*[\"']?no\b")
    }
    for path, value, index in _entries(lines):
        if path[:1] != ("services",) or len(path) < 3 or path[1] not in own:
            continue
        if path[2:] in (("mem_reservation",), ("deploy", "resources", "reservations", "memory")):
            if gb := _gb(value, docker=True):
                yield path[:2], index, gb


def _helm_asks(lines: list[str], full_name: str) -> Iterator[tuple[tuple[str, ...], int, Decimal]]:
    entries = list(_entries(lines))
    images = {path[:-1]: value for path, value, _ in entries if path[-1] == "image" and value}
    images |= {
        path[:-2]: value
        for path, value, _ in entries
        if path[-2:] == ("image", "repository") and value
    }
    off = {path[:-1] for path, value, _ in entries if path[-1] == "enabled" and value == "false"}
    repo = full_name.lower().rpartition("/")[2]
    for path, value, index in entries:
        part = path[:-3]
        if path[-3:] != ("resources", "requests", "memory") or not (gb := _gb(value)):
            continue
        if any(part[:n] in off for n in range(1, len(part) + 1)) or any(map(_STORE.search, part)):
            continue
        if part not in images and not all(
            _OWN_PART.fullmatch(name) or name.lower() == repo for name in part
        ):
            continue
        # A part with no image of its own runs the image of the chart.
        image = images.get(part) or images.get(())
        if not image or (_own_image(image, full_name) and not _STORE.search(image)):
            yield part, index, gb


def _kubernetes_asks(
    lines: list[str], full_name: str
) -> Iterator[tuple[tuple[str, ...], int, Decimal]]:
    starts = [index for index, line in enumerate(lines) if line.startswith("---")]
    for start, end in pairwise([0, *starts, len(lines)]):
        entries = list(_entries(lines[start:end], start))
        said = {path: value.strip("\"'") for path, value, _ in entries}
        kind = said.get(("kind",), "")
        if kind not in ("Deployment", "StatefulSet", "Pod"):
            continue
        for path, value, index in entries:
            container = path[:-3]
            if (
                path[-3:] != ("resources", "requests", "memory")
                or "containers" not in container[-2:]
            ):
                continue
            image, name = said.get((*container, "image"), ""), said.get((*container, "name"), "")
            if not _own_image(image, full_name) or _STORE.search(image) or _STORE.search(name):
                continue
            if gb := _gb(value):
                yield (kind, said.get(("metadata", "name"), ""), name), index, gb
