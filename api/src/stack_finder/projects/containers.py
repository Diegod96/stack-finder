"""Reads Dockerfiles and compose files as text, one line at a time."""

import re
from dataclasses import dataclass, field

COMPOSE = re.compile(r"(^|/)(docker-)?compose[^/]*\.ya?ml$")
DOCKERFILE = re.compile(r"(^|/)((Docker|Container)file(\.[\w-]+)?|[\w.-]+\.dockerfile)$", re.I)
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


def own_services(found: list[Service], full_name: str) -> list[Service]:
    """The services that run the project's own code, not a database or a proxy it uses."""
    owner, _, repo = full_name.lower().partition("/")

    def own(service: Service) -> bool:
        words = re.findall(r"\w[\w.-]*", service.value("image").lower())
        return service.has("build:") or any(
            word in (owner, repo) or word.startswith(f"{repo}-") for word in words
        )

    return [service for service in found if own(service)]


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
