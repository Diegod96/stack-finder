"""Finds facts in a project's files with fixed rules. The files are only ever read as text."""

import io
import json
import re
import tokenize
import tomllib
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

from ..categories import (
    ABOUT,
    LABELS,
    PACKAGE_FACTS,
    USED_FILES,
    USED_PACKAGES,
    WANTED,
    Clue,
    Level,
    Packages,
    Sign,
)
from ..shapes import CodeRef, Feature, MemoryAsk, UsedTool
from .containers import COMPOSE as _COMPOSE
from .containers import DOCKERFILE as _DOCKERFILE
from .containers import KUBERNETES as _KUBERNETES
from .containers import (
    Service,
    app_dockerfile,
    data_folder,
    kept_folder,
    memory_asks,
    own_services,
    services,
    workers,
)

MAX_EVIDENCE = 3
MAX_LINE = 2_000  # Longer lines are generated code.

# --- Which files matter ------------------------------------------------------

# Not proof that the app does something, or not written by its authors.
_SKIP_DIR = re.compile(
    r"(^|/)(node_modules|vendor|third_party|dist|build|out|target|coverage|\.next|\.github"
    r"|\.devcontainer|docs?(-?site)?|documentation|website|tests?([-_][^/]*)?|__tests__|testing|testdata|specs?|e2e"
    r"|cypress|playwright|fixtures?|__mocks__|mocks?|examples?|samples?|benchmarks?|stories)/",
    re.I,
)
_SKIP_FILE = re.compile(
    r"(^|/)(test_[^/]*|(tests?|specs?)\.\w+|conftest\.py|[^/]*[._-](test|tests|tester|spec|stories)\.\w+|[^/]*\.(min|d)\.\w+"
    r"|[^/]*\.[0-9a-f]{16,}\.js"  # Made by a build tool.
    r"|[^/]*requirements[^/]*(dev|test|lint|docs?)[^/]*|(dev|test|lint|docs?)[^/]*\.txt"
    r"|[^/]*compose[^/]*\btest[^/]*"
    r"|(Docker|Container)file\.(dev|test|ci|e2e|lint|local|debug|base|j2|tmpl|template|example)\w*)$",
    re.I,
)
_MANIFEST = re.compile(
    r"(^|/)(package\.json|pyproject\.toml|Pipfile|[^/]*requirements[^/]*\.txt|requirements/[^/]+"
    r"\.txt|Gemfile|go\.mod|Cargo\.toml|composer\.json|mix\.exs|pom\.xml|build\.gradle(\.kts)?"
    r"|[^/]+\.csproj)$"
)
_README = re.compile(r"^readme(\.\w+)?$", re.I)
_ENV_EXAMPLE = re.compile(r"(^|/)\.?env[^/]*\.(example|sample|template|dist)$")
_DB_CONFIG = re.compile(
    r"(^|/)([^/]+\.prisma|drizzle\.config\.\w+|config/database\.yml|db/schema\.rb"
    r")$"
)
_SOURCE = re.compile(
    r"\.(js|jsx|ts|tsx|mjs|cjs|py|rb|go|rs|java|kt|cs|php|ex|exs|scala|vue|svelte)$"
)
# Old projects have hundreds of these. Kept apart so they cannot crowd out the app's own code.
_MIGRATION = re.compile(r"(^|/)(migrations?|migrate|alembic/versions)/")
_HARMLESS = re.compile(
    r"\.(md|mdx|txt|rst|json|lock|sum|css|scss|sass|less|html?|svg|png|jpe?g|gif|webp|ico|pdf"
    r"|woff2?|ttf|otf|map|csv)$|(^|/)(\.|(LICEN[CS]E|COPYING|NOTICE|AUTHORS|CODEOWNERS)$)",
    re.I,
)
_ENTRY = re.compile(r"(^|/)(server|main|index|app)$")
_DATABASE_WORDS = re.compile(
    r"advisory|locks?|postgres|pg|db|database|sql|queue|workers?|jobs?|listen|notify|pubsub"
    r"|migrat\w*|scheduler?|cron|leader|vector|extensions?|sse|triggers?"
)
_APP_WORDS = re.compile(
    r"server|main|app|store|storage|repo|repository|models?|sockets?|websockets?|realtime"
    r"|settings|config|init|index"
)
_PAGE_WORDS = re.compile(r"components?|styles?|locales?|i18n|ui|public|static|assets|icons?")

_USED = re.compile(rf"(^|/)({'|'.join(re.escape(name) for name in USED_FILES)})$")


def kind_of(path: str) -> str | None:
    """One of the kinds in github.MAX_FILES. None when the file is not worth reading."""
    if _SKIP_DIR.search(path) or _SKIP_FILE.search(path):
        return None
    if _MANIFEST.search(path):
        return "manifest"
    if path.endswith("Procfile") or any(
        rule.search(path) for rule in (_COMPOSE, _DOCKERFILE, _ENV_EXAMPLE, _DB_CONFIG, _USED)
    ):
        return "config"
    if _README.search(path):
        return "readme"
    if _KUBERNETES.search(path):
        return "kubernetes"
    if path.endswith(".sql") or (_SOURCE.search(path) and _MIGRATION.search(path)):
        return "database"
    return "source" if _SOURCE.search(path) else None


def is_page(path: str) -> bool:
    """A page can load a payment or login script that no code file mentions."""
    return path.endswith((".html", ".htm")) and not (
        _SKIP_DIR.search(path) or _SKIP_FILE.search(path)
    )


def could_be_code(path: str) -> bool:
    """False for tests, pictures, settings of tools and other files that say nothing about needs."""
    return not (_SKIP_DIR.search(path) or _SKIP_FILE.search(path) or _HARMLESS.search(path))


def reading_order(path: str) -> tuple[int, int, str]:
    """Files most likely to use the database come first, then those nearest the top."""

    def words(text: str) -> list[str]:
        return re.findall(r"[a-z0-9]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", text).lower())

    folder, _, name = path.rpartition("/")
    # Files that start a program show what it does, so read those near the top.
    score = 6 if path.count("/") <= 2 and _ENTRY.search(path.rpartition(".")[0]) else 0
    if kind_of(path) == "database":
        # Every migration is in a folder with that name, so only the rest of its path says more.
        # A file that holds the whole database comes first, and one that undoes a change last.
        before, _, folder = f"{folder}/".rpartition("migrations/")
        score = -20 if "down." in name else 0 if before else 20
    for part, weight in ((words(folder), 1), (words(name)[:-1], 2)):
        score += 3 * weight * any(_DATABASE_WORDS.fullmatch(word) for word in part)
        score += weight * any(_APP_WORDS.fullmatch(word) for word in part)
        score -= 2 * weight * any(_PAGE_WORDS.fullmatch(word) for word in part)
    return -score, path.count("/"), path


# --- Comments are not proof --------------------------------------------------

_QUOTED = r""""(?:\\.|[^"\\\n])*"?|'(?:\\.|[^'\\\n])*'?"""
# The counts stop a hostile file from making this slow.
_REGEX = (
    r"(?<=[(,=:!&|?{;\[]) ?/(?![*/])"
    r"(?:\\.|\[(?:\\.|[^\]\\\n]){0,60}+\]|[^/\\\n\[]){1,100}+/"
)
_SLASH = rf"(?P<comment>//[^\n]*|/\*.*?(?:\*/|\Z))|{_REGEX}|`(?:\\.|[^`\\])*`?|{_QUOTED}"
_HASH = (
    r'(?P<comment>(?<!\S)#[^\n]*|@(?:module)?doc\s+(?:~S)?""".*?(?:"""|\Z))'
    rf'|""".*?(?:"""|\Z)|{_QUOTED}'
)
_COMMENTS = {
    "slash": re.compile(_SLASH, re.S),
    "php": re.compile(_SLASH.replace("//[^", r"(?://|\#(?!\[))[^", 1), re.S),
    "hash": re.compile(_HASH, re.S),
    "sql": re.compile(r"(?P<comment>--[^\n]*|/\*.*?(?:\*/|\Z))|'(?:''|[^'])*'?", re.S),
    "xml": re.compile(r"(?P<comment><!--.*?(?:-->|\Z))", re.S),
}
_SQL_COMMENT = re.compile(r"/\*.*?(?:\*/|\Z)|--[^\n]*", re.S)
_SQL_TEXT_OR_COMMENT = re.compile(rf"'(?:''|[^'])*'|{_SQL_COMMENT.pattern}", re.S)
_PYTHON_STRING = re.compile(rf"""\"{{3}}.*?\"{{3}}|'{{3}}.*?'{{3}}|{_QUOTED}""", re.S)
_STYLES = {
    "php": "php",
    "sql": "sql",
    "xml": "xml",
    "csproj": "xml",
    "html": "xml",
    "htm": "xml",
    **dict.fromkeys(
        "js jsx ts tsx mjs cjs vue svelte go rs java kt kts cs scala prisma gradle mod".split(),
        "slash",
    ),
}


def _blank(text: str) -> str:
    return re.sub(r"[^\n]", " ", text)


def without_comments(path: str, text: str) -> str:
    """The same text with comments and docstrings turned into spaces, so lines still match."""
    if path.endswith(".json"):
        return text
    if path.endswith(".py"):
        try:
            return _python_without_comments(text)
        except (tokenize.TokenError, SyntaxError, RecursionError):
            pass  # Not valid for this Python version. The simpler rule below still works.
    style = _COMMENTS[_STYLES.get(path.rpartition(".")[2], "hash")]
    return style.sub(
        lambda m: _blank(m[0]) if m.groupdict()["comment"] else _without_sql_comments(m[0]), text
    )


def _only_scripts(page: str) -> str:
    """The words on a page are not code, so only its script tags stay. Lines still match."""
    at, kept = 0, ""
    for script in re.finditer(r"<script\b.*?(?:</script>|\Z)", page, re.S | re.I):
        kept += _blank(page[at : script.start()]) + script[0]
        at = script.end()
    return kept + _blank(page[at:])


def _without_sql_comments(quoted: str) -> str:
    """SQL inside a string can have its own comments, and its own strings that look like them."""
    if quoted[0] not in "\"'`":
        return quoted
    rule = _SQL_COMMENT if quoted[0] == "'" else _SQL_TEXT_OR_COMMENT
    return rule.sub(lambda m: m[0] if m[0][0] == "'" else _blank(m[0]), quoted)


def _python_without_comments(text: str) -> str:
    lines = text.split("\n")
    starts_statement = True
    for token in tokenize.generate_tokens(io.StringIO(text).readline):
        docstring = token.type == tokenize.STRING and starts_statement
        if token.type == tokenize.COMMENT or docstring:
            (first, start), (last, end) = token.start, token.end
            for row in range(first - 1, last):
                line = lines[row]
                a = start if row == first - 1 else 0
                b = end if row == last - 1 else len(line)
                lines[row] = line[:a] + " " * (b - a) + line[b:]
        if token.type not in (tokenize.NL, tokenize.COMMENT):
            starts_statement = token.type in (tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT)
    return _PYTHON_STRING.sub(lambda m: _without_sql_comments(m[0]), "\n".join(lines))


# --- Packages ----------------------------------------------------------------

_LINE_PACKAGES = {
    "requirements": re.compile(r"^([A-Za-z0-9][\w.-]*)"),
    "Gemfile": re.compile(r"""^\s*gem\s+["']([^"']+)"""),
    "go.mod": re.compile(r"^\s*(?:require\s+)?([\w.-]+\.\w+/\S+?)(?:/v\d+)?\s+v\d"),
    "mix.exs": re.compile(r"\{:(\w+),(?!.*only:)"),
    "pom.xml": re.compile(r"<artifactId>([\w.-]+)</artifactId>"),
    "gradle": re.compile(
        r"""\b(?:implementation|api|runtimeOnly|compile)\b[^"'\n]*["'][\w.-]+:([\w.-]+)"""
    ),
    "csproj": re.compile(r'<PackageReference\s+Include="([^"]+)"'),
}


def _line_of(name: str, lines: list[str], section: str) -> int:
    """The line that names a package, looking after the heading of its section."""
    heading = re.compile(section)
    start = next((i for i, line in enumerate(lines) if heading.search(line)), 0)
    spelled = re.escape(name).replace("_", "[-_.]").replace(r"\-", "[-_.]")
    wanted = re.compile(rf"""(?:^\s*|["'])({spelled})(?=["'\s=<>~!\[;@.]|$)""", re.I)
    return next((i for i in range(start, len(lines)) if wanted.search(lines[i][:MAX_LINE])), start)


def _cargo_lines(name: str, features: list[str], lines: list[str]) -> list[int]:
    """The line of a Rust package, then of each of its features."""
    own_table = re.compile(
        rf"""^\s*\[(?:workspace\.)?dependencies\.["']?{re.escape(name)}["']?\]"""
    )
    start = next((i for i, line in enumerate(lines) if own_table.search(line)), None)
    next_entry = r"^\s*\[\w"
    if start is None:
        start = _line_of(name, lines, r"^\s*\[(workspace\.)?dependencies\]")
        next_entry += r"|^\s*[\w-]+\s*="
    after = range(start + 1, len(lines))
    end = next((i for i in after if re.search(next_entry, lines[i])), len(lines))
    return [start] + [
        next((i for i in range(start, end) if re.search(rf"""["']{f}["']""", lines[i])), start)
        for f in features
    ]


def _always_built(raw: str) -> set[str]:
    """The Rust packages and features that are in the app unless somebody turns them off."""
    data = tomllib.loads(raw)
    features = _table(data, "features")
    on: set[str] = set()
    todo = ["default"]
    while todo:
        if (item := todo.pop()) not in on:
            on.add(item)
            todo += map(str, features.get(item, []))
    chosen = {item.removeprefix("dep:").partition("/")[0] for item in on if "?/" not in item}
    built = {item for item in on if "?/" not in item}
    for table in (_table(data, "dependencies"), _table(data, "workspace", "dependencies")):
        for package, wanted in table.items():
            if package in chosen or not _table(wanted, "optional"):
                chosen.add(package)
                built |= {package, *(f"{package}/{f}" for f in _table(wanted, "features"))}
    # "sqlx?/postgres" only counts when something else brings in sqlx.
    built |= {item.replace("?/", "/") for item in on if item.partition("?/")[0] in chosen}
    return built


def _known(names: Iterable[str]) -> list[str]:
    """The packages a rule knows, once each however they are spelled."""
    return list({n.lower(): n for n in names if n.lower() in _KNOWN}.values())


def _whole_gem(lines: list[str], index: int) -> str:
    """A gem line, with the lines it continues on."""
    end = index
    while lines[end].rstrip().endswith(",") and end < min(index + 8, len(lines) - 1):
        end += 1
    return " ".join(lines[index : end + 1])


def _only_for_tests(groups: str) -> bool:
    return not re.search(r":(?!development|test)\w+", groups)


def _table(data: Any, *keys: str) -> Any:
    for key in keys:
        data = data.get(key) if isinstance(data, dict) else None  # pyright: ignore
    return data or {}


def packages(path: str, raw: str, lines: list[str]) -> Iterator[tuple[str, int]]:
    """Known packages the app itself depends on, with line indexes. Test-only ones are left out.

    Raises ValueError or RecursionError when the file is broken.
    """
    name = path.rpartition("/")[2]
    if name in ("package.json", "composer.json"):
        section = "dependencies" if name == "package.json" else "require"
        for package in _known(_table(json.loads(raw), section)):
            yield package, _line_of(package, lines, rf'"{section}"\s*:')
    elif name in ("pyproject.toml", "Pipfile"):
        data = tomllib.loads(raw)
        listed: Any = _table(data, "project", "dependencies")
        items = [str(item) for item in listed] if isinstance(listed, list) else []  # pyright: ignore
        names = [re.split(r"[^\w.-]", item, maxsplit=1)[0] for item in items]
        for found, section in (
            (names, r"^\s*dependencies\s*="),
            (_table(data, "tool", "poetry", "dependencies"), r"^\[tool\.poetry\.dependencies\]"),
            (_table(data, "packages") if name == "Pipfile" else {}, r"^\[packages\]"),
        ):
            for package in _known(found):
                yield package, _line_of(package, lines, section)
    elif name == "Cargo.toml":
        data = tomllib.loads(raw)
        # Optional databases are often listed as features of the app itself.
        listed = [str(item) for wanted in _table(data, "features").values() for item in wanted]
        for item in dict.fromkeys(listed):
            if (feature := item.replace("?/", "/")) in _KNOWN:
                yield feature, next((i for i, line in enumerate(lines) if item in line), 0)
        tables = (_table(data, "dependencies"), _table(data, "workspace", "dependencies"))
        for table in tables:
            for package, wanted in table.items():
                # One Rust package can speak to several databases. Its features say which.
                features = [
                    feature
                    for feature in dict.fromkeys(_table(wanted, "features"))
                    if f"{package}/{feature}" in _KNOWN
                ]
                if features or package in _KNOWN:
                    line, *feature_lines = _cargo_lines(package, features, lines)
                    yield package, line
                    for feature, index in zip(features, feature_lines, strict=True):
                        yield f"{package}/{feature}", index
    else:
        kind = next((k for k in _LINE_PACKAGES if name.endswith(k)), "requirements")
        raw_lines = raw.split("\n")
        test_group = False
        for index, line in enumerate(lines):
            if kind == "Gemfile":
                if group := re.match(r"\s*group\s+(.*)\bdo\b", line):
                    test_group = _only_for_tests(group[1])
                elif re.match(r"end\b", line):
                    test_group = False
                own = re.search(
                    r"\bgroups?(?::|\s*=>)\s*(\[[^\]]*\]|:\w+)", _whole_gem(lines, index)
                )
                if own and _only_for_tests(own[1]):
                    continue
            if kind == "pom.xml":
                before = "\n".join(lines[max(0, index - 8) : index]).rpartition("<dependency>")[2]
                after = "\n".join(lines[index : index + 8]).partition("</dependency>")[0]
                if "<scope>test</scope>" in before + after:
                    continue
            if test_group or (kind == "go.mod" and "// indirect" in raw_lines[index]):
                continue
            if match := _LINE_PACKAGES[kind].search(line[:MAX_LINE]):
                yield match[1], index


# These can run inside the web app or apart from it, so they only raise the question.
_QUEUES = set("graphile-worker pg-boss bullmq bull good_job solid_queue delayed_job oban".split())
_SQLITE = set(
    "better-sqlite3 sqlite3 aiosqlite github.com/mattn/go-sqlite3 modernc.org/sqlite "
    "gorm.io/driver/sqlite rusqlite "
    "sqlx/sqlite diesel/sqlite sea-orm/sqlx-sqlite ext-pdo_sqlite".split()
)
_KNOWN = {name for _, listed in PACKAGE_FACTS.values() for name in listed.split()}
_KNOWN |= _SQLITE | _QUEUES | USED_PACKAGES.keys() | {"socket.io"}
# What the packages of the other categories show, by package.
_SHOWS: dict[str, list[tuple[Feature, Packages]]] = {}
for _feature, _wanted in WANTED.items():
    for _listed in _wanted.packages:
        for _name in _listed.names.split():
            _SHOWS.setdefault(_name.lower(), []).append((_feature, _listed))
_KNOWN |= _SHOWS.keys() | {name for about in ABOUT.values() for name in about.used_packages}


# --- Rules over lines --------------------------------------------------------


@dataclass
class Rule:
    feature: Feature
    files: Callable[[str], bool]
    pattern: re.Pattern[str]
    why: str
    names_database: bool = False  # Stronger than a package, which can be there for other reasons.


def _in(rule: re.Pattern[str]) -> Callable[[str], bool]:
    return lambda path: bool(rule.search(path))


def _app_code(path: str) -> bool:
    return kind_of(path) in ("source", "database", "config")


_FLY_OR_RENDER = re.compile(r"(^|/)(fly\.toml|render\.yaml)$")
_POSTGRES_IMAGE = (
    r"""^\s*image:\s*["']?(?:\S*/)?(?:postgres|postgis|pgvector|timescaledb[\w-]*)(?![\w-])"""
)

# Counts only when Postgres was found. Other things can start with this word.
_LISTEN = Rule(
    "listen_notify",
    _app_code,
    re.compile(r"""["'`]LISTEN\s+["\w#${%\\]"""),
    "The code waits for messages from Postgres.",
)

# Counts only when a database server was found, and the lock was not turned off.
# https://www.prisma.io/docs/orm/prisma-migrate/workflows/development-and-production
_PRISMA_LOCK_OFF = r"PRISMA_SCHEMA_DISABLE_ADVISORY_LOCK\s*[:= ]\s*[\"']?(?:1|true)\b"
_PRISMA = Rule(
    "session_locks",
    lambda path: _app_code(path) or path.endswith("package.json"),
    re.compile(rf"^(?!.*{_PRISMA_LOCK_OFF}).*\bprisma migrate deploy\b"),
    "Prisma takes a database lock for the whole session while it updates the tables.",
)

# The rules that find a database come first.
RULES = [
    Rule(
        "postgres",
        _in(_DB_CONFIG),
        re.compile(r"""\b(?:provider|dialect|adapter)\s*[=:]\s*["']?postgres(?:ql)?\b"""),
        "The database settings name Postgres.",
        names_database=True,
    ),
    Rule(
        "mysql",
        _in(_DB_CONFIG),
        re.compile(r"""\b(?:provider|dialect|adapter)\s*[=:]\s*["']?mysql2?\b"""),
        "The database settings name MySQL.",
        names_database=True,
    ),
    Rule(
        "postgres",
        _in(re.compile(r"\.py$")),
        re.compile(r"django\.(?:db\.backends\.postgresql|contrib\.postgres)"),
        "The Django settings name Postgres.",
    ),
    Rule(
        "mysql",
        _in(re.compile(r"\.py$")),
        re.compile(r"django\.db\.backends\.mysql"),
        "The Django settings name MySQL.",
    ),
    Rule(
        "postgres",
        _in(_COMPOSE),
        re.compile(_POSTGRES_IMAGE),
        "The Docker setup starts Postgres.",
        names_database=True,
    ),
    Rule(
        "mysql",
        _in(_COMPOSE),
        re.compile(r"""^\s*image:\s*["']?(?:\S*/)?(?:mysql|mariadb)(?![\w-])"""),
        "The Docker setup starts MySQL.",
        names_database=True,
    ),
    Rule(
        "postgres",
        _in(_ENV_EXAMPLE),
        re.compile(r"\bpostgres(?:ql)?(?:\+\w+)?://|\bDB_CONNECTION=pgsql"),
        "The example settings point to Postgres.",
    ),
    Rule(
        "mysql",
        _in(_ENV_EXAMPLE),
        re.compile(r"\b(?:mysql2?|mariadb)(?:\+\w+)?://|\bDB_CONNECTION=(?:mysql|mariadb)"),
        "The example settings point to MySQL.",
    ),
    # pg_advisory_xact_lock ends with its transaction, so it is not a session lock.
    Rule(
        "session_locks",
        _app_code,
        re.compile(r"""\bpg_(?:try_)?advisory_lock(?:_shared)?(?:\s*\(|["'])""", re.I),
        "The code takes a Postgres lock that lasts for the whole session.",
    ),
    Rule(
        "session_locks",
        _app_code,
        re.compile(r"\bGET_LOCK\s*\("),
        "The code takes a MySQL lock that lasts for the whole session.",
    ),
    _PRISMA,
    Rule(
        "listen_notify",
        _app_code,
        re.compile(r"\bpg_notify\s*\("),
        "The code sends messages through Postgres.",
    ),
    _LISTEN,
    Rule(
        "pgvector",
        _app_code,
        re.compile(
            r"""\bCREATE\s+EXTENSION\s+(?:IF\s+NOT\s+EXISTS\s+)?["\\]*vector\b"""
            r"""|\benable_extension\s*\(?\s*["']vector|^\s*extensions\s*=\s*\[[^\]]*\bvector\b"""
            r"""|^\s*image:\s*["']?pgvector/""",
            re.I,
        ),
        "The database setup turns on pgvector.",
    ),
    Rule(
        "background_workers",
        _in(re.compile(r"(^|/)Procfile$")),
        re.compile(r"^(?:\w*worker\w*|sidekiq|celery|jobs?|clock|scheduler)\s*:", re.I),
        "The Procfile starts a separate worker.",
    ),
    Rule(
        "background_workers",
        _in(_FLY_OR_RENDER),
        re.compile(r"""^\s*-?\s*type:\s*["']?worker\b|^\s*\w*worker\w*\s*=\s*["']""", re.I),
        "The hosting setup starts a separate worker.",
    ),
    Rule(
        "persistent_disk",
        _in(_FLY_OR_RENDER),
        re.compile(r"^\s*\[+mounts\]+|^\s+disk:\s*$"),
        "The hosting setup attaches a disk.",
    ),
    Rule(
        "websockets",
        lambda path: kind_of(path) == "source",
        re.compile(
            r"""\bnew\s+(?:WebSocketServer|WebSocket\.Server)\s*\(|\bwebsocket\.Upgrader\b"""
            r"""|@\w+\.websocket\(\s*["']"""
        ),
        "The server accepts live connections.",
    ),
]


# --- Clues that need more than one line --------------------------------------

_SQLITE_FILE = re.compile(r"""\burl\s*[:=]\s*["']file:(?!:memory:|[^"']*\bmode=memory)""")
_SQLITE_LINE = re.compile(
    r"""\b(?:provider|dialect|adapter)\s*[=:]\s*["']?sqlite|django\.db\.backends\.sqlite3"""
    rf"""|\bsqlite3?:|=\s*["']?(?:sqlite\b|file:\S+\.(?:db|sqlite))|{_SQLITE_FILE.pattern}"""
)
_DATABASE_LINK = re.compile(r"\b(?:postgres(?:ql)?|mysql2?|mariadb|sqlite3?|mongodb)(?:\+\w+)?:")
_COMMENTED_SETTING = re.compile(r"\s*#+\s*[A-Z][A-Z0-9_]*=\S")
# Knex and Sequelize name the database they run on.
_CLIENTS = {
    "pg": "postgres",
    "postgres": "postgres",
    "mysql": "mysql",
    "mariadb": "mysql",
    "sqlite": "sqlite",
}
_CLIENT = re.compile(
    rf"""\b(?:client|dialect)\s*[:=]\s*["'](?:better-)?({"|".join(_CLIENTS)})\w*["']"""
)
_SOMEONE_ELSES = re.compile(
    r"(?<![\w.])(?![\w.]{0,99}(?:conf|settings|options|opts|env|secret|database|db)\w{0,30}\.)"
    r"(?!this\.\w+\b(?!\.))[\w.]{1,99}\.\w{0,30}connection_?string\b",
    re.I,
)
_TRANSPORTS = re.compile(r"\btransports\s*:\s*\[([^\]]{0,200})\]")
_WEBSOCKET_SWITCH = re.compile(r"[#\s]*\w*(?:ENABLE\w*WEBSOCKET|WEBSOCKETS?_ENABLED)\w*\s*=", re.I)

# Code that wakes itself up every few minutes, so the app and its database are never quiet.
_IMPORT = r"""(?:\bfrom|\bimport|\brequire\()\s*["']"""
_OFTEN = (
    r"""(?:["'`](?:(?:\*|\d+|\*/\d+) )?\*(?:/[1-5])?(?: \*){4}["'`]"""
    r"""|["'`]@every (?:[12]?\d?\ds|[1-5]m)["'`])"""
)
_JOB = re.compile(
    r"(?:\bnew Cron(?:Job)?|\.schedule|\bscheduleJob|@Cron|\.add_job|\.AddFunc)\(([^)]{0,300})"
)
_JOB_OFTEN = re.compile(
    rf"{_OFTEN}|^(?!.*\b(?:weeks|days|hours|minutes)\s*=).*\bseconds\s*=\s*[12]?\d?\d\s*(?:,|$)"
    r"|^(?!.*\b(?:weeks|days|hours)\s*=).*\bminutes\s*=\s*[1-5]\s*(?:,|$)",
    re.S,
)
_JOB_LIBRARY = re.compile(
    rf"{_IMPORT}(?:croner|node-cron|cron|node-schedule|@nestjs/schedule)[\"']"
    r"|\bimport apscheduler\b|\bfrom apscheduler\b|robfig/cron"
)
_NOT_THE_APP = re.compile(r"(^|/)(scripts?|tools?|dev|extra|evals?)/", re.I)  # Run by hand.
# One file for each service that a person may connect with a key of their own.
_THEIR_OWN = re.compile(r"(^|/)(notification-?(providers?|services?|channels?)|notifiers?)/", re.I)
# Each needs its library, and no setting that could make it ask less often. Then the proof.
_NEVER_QUIET = [
    (
        re.compile(r"""\brun\b[^;]{0,200}["']graphile-worker["']"""),
        re.compile(r"\bpreset\b|\bpollInterval\b(?!\s*:\s*[12]?\d{1,5}\s*[,}\n])"),
        re.compile(r"(?<![.\w])run\(\{|\bpollInterval\s*:"),
        "The graphile-worker queue keeps asking the database for work, day and night.",
    ),
    (
        re.compile(rf"{_IMPORT}pg-boss[\"']"),
        re.compile(r"\bnewJobCheckInterval|\bpollingInterval\w*\b(?!\s*:\s*[12]?\d{1,2}\s*[,}\n])"),
        re.compile(r"\.work\("),
        "The pg-boss queue keeps asking the database for work, day and night.",
    ),
]

_WITHOUT_DOCKER = re.compile(
    r"\b(?:non-|without )docker\b|\bfrom source\b|\bpre-?(?:compiled|built) binar"
    r"|\b(?:debian|rpm|homebrew)\b[^.]{0,20}\bpackages?\b"
    r"|\b(?:build|compile|install)\b[^.]{0,60}\byourself\b"
    r"|\bpm2 start\b|\bsystemctl (?:start|enable)\b|\bjava -jar\b|\bmake install\b"
    r"|\b(?:npm|yarn|pnpm|bun)(?: run)? (?:start|serve)(?![\w:-])|\bnode [\w./-]+\.[cm]?js\b"
    r"|\b(?:gunicorn|uvicorn) \w|\bcargo (?:install|build --release)|\bgo (?:install|build)\b",
    re.I,
)
_NOT_A_WAY = re.compile(
    r"\b(?:not|never|cannot|can't|don't|isn't|no longer|unsupported)\b"
    r"|\bdocker (?:run|exec|compose|build)\b",
    re.I,
)

_WRITES_FILES = re.compile(
    r"writeFile|appendFile|createWriteStream|\bopen\([^)\n]{0,200}[\"'][wax]b?\+?[\"']"
    r"|\bos\.(?:Create|WriteFile|OpenFile)\b|\bFile\.(?:write|open)\b|fs::write|File::create"
    r"|file_put_contents|\bfopen\b|write_(?:text|bytes)\("
)
# Any of these words means the app may keep data somewhere, or run something beside itself.
_MAY_KEEP_DATA = re.compile(
    r"sql|postgres|psycopg|mongo|redis|maria|database|prisma|knex|sequelize|typeorm|drizzle"
    r"|supabase|firebase|firestore|dynamo|cassandra|elastic|leveldb|rocksdb|hibernate|jdbc"
    r"|valkey|neo4j|clickhouse|badger|\bpg\b"
    r"|\b(?:\w{0,30}db|\w{0,30}(?<!f)orm|diesel|ecto)\b",
    re.I,
)
_KEEPS_DATA = set("postgres mysql pgvector session_locks listen_notify persistent_disk".split())
_WORKERS = re.compile(r"worker|queue|celery|sidekiq|huey|supervisor", re.I)
_MAY_RUN_MORE = re.compile(
    rf"{_WORKERS.pattern}|cron|schedul|child_process|(?<!re)spawn|cluster|concurrently|npm-run-all",
    re.I,
)

# These start something beside the app, inside the same container.
_STARTS_MORE = re.compile(
    r"\s&(?:\s|$)|\bconcurrently\b|\brun-p\b|--parallel\b|\bpm2\b|foreman|honcho|overmind|\bs6-",
    re.M,
)
_NEW_PROCESS = re.compile(r"child_process|(?<!re)spawn|\bfork\(|\bnew Worker\(")
# A start command that any host can run, in the package.json beside the Dockerfile.
_START = re.compile(
    r"(?:cross-env )?(?:\w+=\S+ )*"
    r"(?:node|next|nuxt|nest|remix-serve|react-router-serve|tsx|bun|deno)\b"
)


def _runs_by_itself(raw: str) -> bool:
    try:
        return bool(_START.match(str(_table(json.loads(raw), "scripts", "start"))))
    except (ValueError, RecursionError):
        return False


def _often(text: str) -> Iterator[int]:
    """Where a timed job is given a time that comes round at least every five minutes."""
    names: set[str] = set()
    for job in _JOB.finditer(text):
        if often := _JOB_OFTEN.search(job[1]):
            yield job.start(1) + often.start()
        # The time can have a name, and be written down somewhere else in the file.
        names.update(re.findall(r"(\w+)\s*$", "\n".join(job[1].split(",")[:2]), re.M))
    for given in re.finditer(rf"""\b(\w+)["']?\s*:?[:=]\s*({_OFTEN})""", text):
        if given[1] in names:
            yield given.start(2)


def _with_options(raw: list[str], kept: list[str]) -> list[str]:
    """Example settings often show the choices as comments. They count when none was made."""
    if any(_DATABASE_LINK.search(line) for line in kept):
        return kept
    pairs = zip(raw, kept, strict=True)
    return [line if _COMMENTED_SETTING.match(line) else rest for line, rest in pairs]


def _only_waits(lines: list[str], index: int) -> bool:
    """A lock dropped on the next line only waits for whoever really holds it."""
    after = next((line for line in lines[index + 1 :] if line.strip()), "")
    return "advisory_unlock" in after


# --- Putting it together -----------------------------------------------------


@dataclass
class Repo:
    """Files read from one commit. `files` maps a path to its text."""

    full_name: str
    commit: str
    files: dict[str, str]
    partial: set[str]  # The kinds of file that were not all read.
    dockerfile: str = ""  # The file that a Dockerfile at the top links to.
    # Source files read only for the categories with their own needs.
    more: dict[str, str] = field(default_factory=dict[str, str])


@dataclass
class Findings:
    clues: dict[Feature, Clue] = field(default_factory=dict[Feature, Clue])
    sqlite: list[CodeRef] = field(default_factory=list[CodeRef])
    uses: list[UsedTool] = field(default_factory=list[UsedTool])
    memory: list[MemoryAsk] = field(default_factory=list[MemoryAsk])
    unknowns: list[str] = field(default_factory=list[str])


# Settings files can hold a real login. Never copy one.
_SECRET_NAME = (
    r"(?:password|passwd|pwd|secret|token|credential"
    r"|(?:api|access|private|auth|encryption)[_-]?key)"
)
_SECRET = re.compile(
    rf"""(\w://)\S+|({_SECRET_NAME}\w{{0,40}}["']?\s{{0,9}}[:=]\s{{0,9}}"""
    rf"""|(?<!\S)--?[\w-]{{0,40}}{_SECRET_NAME}[\w-]{{0,40}}\s{{1,9}})"""
    r"""(?:"[^"]*(?:"|$)|'[^']*(?:'|$)|[^\s,}]+)""",
    re.I,
)
_LEVELS = ("unknown", "nice", "must")


def _signs_in(line: str) -> tuple[list[tuple[Feature, Sign]], list[str]]:
    """The needs of the other categories that a line shows, and the products it uses."""
    return (
        [
            (feature, sign)
            for feature, wanted in WANTED.items()
            for sign in wanted.signs
            if sign.pattern.search(line)
        ],
        [
            product_id
            for about in ABOUT.values()
            for product_id, mark in about.used_code.items()
            if mark.search(line)
        ],
    )


def analyse(repo: Repo) -> Findings:
    """Everything the rules find. Same files, same answer."""
    result = Findings()
    raw_lines = {path: text.split("\n") for path, text in repo.files.items()}
    lines = {path: without_comments(path, text).split("\n") for path, text in repo.files.items()}
    for path in filter(_ENV_EXAMPLE.search, repo.files):
        lines[path] = _with_options(raw_lines[path], lines[path])
    source = {path: "\n".join(lines[path]) for path in repo.files if kind_of(path) == "source"}
    compose = {path: services(lines[path]) for path in repo.files if _COMPOSE.search(path)}

    def ref(path: str, index: int) -> CodeRef:
        snippet = _SECRET.sub(r"\1\2...", raw_lines[path][index].strip()[:1000])[:200]
        return CodeRef(
            path=path,
            line=index + 1,
            snippet=snippet,
            url=f"https://github.com/{repo.full_name}/blob/{repo.commit}/{quote(path)}"
            f"#L{index + 1}",
        )

    def add(
        feature: Feature,
        path: str,
        index: int,
        why: str,
        level: Level = "must",
        question: str | None = None,
    ) -> None:
        """Keep the strongest clue, and only the proof that is as strong."""
        found, clue = ref(path, index), result.clues.get(feature)
        if clue is None or _LEVELS.index(level) > _LEVELS.index(clue.level):
            result.clues[feature] = Clue(level, "code", why, [found], question)
        elif level == clue.level and len(clue.evidence) < MAX_EVIDENCE:
            clue.evidence += [found] if found not in clue.evidence else []

    def use(product_id: str, path: str, index: int) -> None:
        if all(tool.product_id != product_id for tool in result.uses):
            result.uses.append(UsedTool(product_id=product_id, evidence=[ref(path, index)]))

    # Packages.
    drivers: dict[Feature, set[str]] = {}
    for path, text in repo.files.items():
        if kind_of(path) != "manifest":
            continue
        try:
            found = list(packages(path, text, lines[path]))
            built = _always_built(text) if path.endswith("Cargo.toml") else {p for p, _ in found}
        except (ValueError, RecursionError, AttributeError, TypeError):
            result.unknowns.append(f"{path} is not valid, so its packages could not be read")
            repo.partial.add("manifest")
            continue
        for package, index in found:
            for feature, (why, listed) in PACKAGE_FACTS.items():
                if package.lower() in listed.split():
                    if package in built:
                        add(feature, path, index, why.format(package))
                    else:
                        why = f"The app can be built with {package}, but is not unless asked."
                        question = f"Will you use {LABELS[feature]}?"
                        add(feature, path, index, why, "unknown", question)
                    drivers.setdefault(feature, set()).add(package)
            if package in USED_PACKAGES:
                use(USED_PACKAGES[package], path, index)
            for about in ABOUT.values():
                if package in about.used_packages:
                    use(about.used_packages[package], path, index)
            for feature, shows in _SHOWS.get(package.lower(), []):
                why = shows.why.format(package)
                add(feature, path, index, why, shows.level, shows.question)
            if package.lower() in _SQLITE:
                result.sqlite.append(ref(path, index))
            if package == "socket.io":
                why = (
                    "The app keeps live connections open. Socket.IO also works without WebSockets."
                )
                add("websockets", path, index, why, "nice")
            if package == "graphile-worker":
                why = (
                    "The graphile-worker queue is quicker when Postgres can tell it about new jobs."
                )
                add("listen_notify", path, index, why, "nice")
            if package.lower() in _QUEUES:
                why = f"The {package} queue runs jobs in the background."
                question = "Do its jobs run in their own process, apart from the web app?"
                add("background_workers", path, index, why, "unknown", question)

    # A package can be there to talk to other people's databases. Then the code names other
    # databases as its own, and this one's address is part of a record the app keeps.
    own = {_CLIENTS[m[1]] for text in source.values() for m in _CLIENT.finditer(text)}
    for feature in ("postgres", "mysql"):
        names = "|".join(map(re.escape, drivers.get(feature, ())))
        if not own or not names or feature in own:
            continue
        importing = [t for t in source.values() if re.search(rf"""["'](?:{names})["']""", t)]
        if importing and all(map(_SOMEONE_ELSES.search, importing)):
            del result.clues[feature]

    # Single lines.
    names_one = False
    sqlite_files: list[tuple[str, int]] = []
    lock_off = any(
        re.search(_PRISMA_LOCK_OFF, line[:MAX_LINE]) and not line.lstrip().startswith("#")
        for path in filter(_app_code, lines)
        for line in lines[path]
    )
    for rule in RULES:
        if rule is _LISTEN and "postgres" not in result.clues:
            continue
        if rule is _PRISMA and (lock_off or not result.clues.keys() & {"postgres", "mysql"}):
            continue
        hits = [
            (path, index)
            for path in filter(rule.files, repo.files)
            for index, line in enumerate(lines[path])
            if len(line) <= MAX_LINE and rule.pattern.search(line)
        ]
        if rule.feature == "session_locks":
            hits.sort(key=lambda hit: _only_waits(lines[hit[0]], hit[1]))
        for path, index in hits:
            if _ENV_EXAMPLE.search(path) and raw_lines[path][index].lstrip().startswith("#"):
                question = f"Does it need {LABELS[rule.feature]}?"
                add(rule.feature, path, index, rule.why, "unknown", question)
            else:
                add(rule.feature, path, index, rule.why)
                names_one |= rule.names_database
    for path in repo.files:
        if _DB_CONFIG.search(path) or _ENV_EXAMPLE.search(path) or path.endswith(".py"):
            hits = [i for i, line in enumerate(lines[path]) if _SQLITE_LINE.search(line[:MAX_LINE])]
            result.sqlite += [ref(path, index) for index in hits]
            if hits and path.endswith((".prisma", ".ts", ".js")):
                in_file = [i for i in hits if _SQLITE_FILE.search(lines[path][i][:MAX_LINE])]
                sqlite_files += [(path, index) for index in in_file]
    servers = result.clues.keys() & {"postgres", "mysql"}
    if names_one and len(servers) == 1 and not sqlite_files:
        result.sqlite.clear()  # Used beside the real database, or only while developing.
    if not servers:
        for path, index in sqlite_files:
            why = "The database settings keep the data in a SQLite file."
            add("persistent_disk", path, index, why)

    # Live connections.
    for path, text in source.items():
        # A file that also connects to other servers does not say whose options these are.
        if re.search(r"""["']socket\.io["']""", text) and "socket.io-client" not in text:
            for match in _TRANSPORTS.finditer(text):
                index = text.count("\n", 0, match.start())
                if "polling" in match[1]:
                    why = "The app keeps live connections open, and also allows plain polling."
                    add("websockets", path, index, why, "nice")
                elif "websocket" in match[1]:
                    add("websockets", path, index, "The code allows only WebSockets.")
    for path in filter(_ENV_EXAMPLE.search, repo.files):
        for index, line in enumerate(raw_lines[path]):
            if _WEBSOCKET_SWITCH.match(line[:MAX_LINE]) and (
                clue := result.clues.get("websockets")
            ):
                clue.level = "nice"
                clue.why = "The app keeps live connections open, but they can be turned off."
                clue.evidence = [*clue.evidence[: MAX_EVIDENCE - 1], ref(path, index)]
                break

    for path, text in source.items():
        if _NOT_THE_APP.search(path):
            continue
        for library, may_rest, proof, why in _NEVER_QUIET:
            if library.search(text) and not may_rest.search(text):
                for index, line in enumerate(lines[path]):
                    if len(line) <= MAX_LINE and proof.search(line):
                        add("always_on", path, index, why)
        if _JOB_LIBRARY.search(text):
            why = (
                "The app runs a timed job inside its own process every few minutes, day and night."
            )
            for start in _often(text):
                add("always_on", path, text.count("\n", 0, start), why)

    # JSON and TOML packages are read by a real parser, so long lines there are no problem.
    long = [
        path
        for path in lines
        if (_app_code(path) or not path.endswith((".json", ".toml", "Pipfile")))
        and kind_of(path) != "readme"
        and any(len(line) > MAX_LINE for line in lines[path])
    ]
    if long:
        more = f" and {len(long) - 3} more files" if len(long) > 3 else ""
        result.unknowns.append(f"Lines too long to check in {', '.join(long[:3])}{more}")
        repo.partial.add("source")

    # Containers.
    dockerfiles = {
        path: lines[path]
        for path in repo.files
        if _DOCKERFILE.search(path) or path == repo.dockerfile
    }
    if image := app_dockerfile(dockerfiles, repo.dockerfile):
        add("docker", *image, "The project ships with a Dockerfile.")
        if (index := kept_folder(lines[image[0]])) is not None:
            add("persistent_disk", image[0], index, "The container has a folder that must be kept.")
    for path, found in compose.items():
        for worker in workers(found, "\n".join(lines[path]), repo.full_name):
            why = "The Docker setup starts a second process beside the app."
            add("background_workers", path, worker.line, why)
        if (index := data_folder(found, repo.full_name)) is not None:
            add(
                "persistent_disk", path, index, "The Docker setup keeps the app's data in a folder."
            )
    for path in repo.files:
        first = next((i for i, line in enumerate(lines[path]) if line.strip()), 0)
        if match := _USED.search(path):
            use(USED_FILES[match[2]], path, first)
        folder, _, name = path.rpartition("/")
        beside = not folder or bool(image and folder == image[0].rpartition("/")[0])
        host = beside and name in ("vercel.json", "netlify.toml", "Procfile")
        other_way = first if host else None
        if beside and name == "package.json" and _runs_by_itself(repo.files[path]):
            other_way = _line_of("start", lines[path], r'"scripts"\s*:')
        if kind_of(path) == "readme":
            for index, line in enumerate(raw_lines[path]):
                line = re.sub(r"\]\([^)]*\)", "]", line[:MAX_LINE])  # Not where a link goes.
                if _WITHOUT_DOCKER.search(line) and not _NOT_A_WAY.search(line):
                    other_way = index
                    break
        if other_way is not None and (clue := result.clues.get("docker")):
            clue.level = "nice"
            clue.why = "The project ships with a Dockerfile. It is also set up to run without one."
            clue.evidence = [*clue.evidence[: MAX_EVIDENCE - 1], ref(path, other_way)]

    result.memory = [
        MemoryAsk(gb=gb, evidence=ref(path, index))
        for path, index, gb in memory_asks(lines, repo.full_name)
    ]

    _rule_out(repo, result, lines, compose, ref)

    # The other categories, each with its own signs.
    raw_lines |= {path: text.split("\n") for path, text in repo.more.items()}
    lines = {path: found for path, found in lines.items() if _app_code(path)}
    for path, text in repo.more.items():
        code = without_comments(path, text)
        lines[path] = (_only_scripts(code) if is_page(path) else code).split("\n")
    seen: dict[str, tuple[list[tuple[Feature, Sign]], list[str]]] = {}  # Many lines are the same.
    several: dict[tuple[Feature, Sign], list[tuple[str, int]]] = {}
    # Proof from the app itself comes before proof from a script.
    for path in sorted(lines, key=lambda path: bool(_NOT_THE_APP.search(path))):
        for index, line in enumerate(lines[path]):
            if len(line) > MAX_LINE or not (line := line.strip()):
                continue
            if line not in seen:
                seen[line] = _signs_in(line)
            signs, used = seen[line]
            for feature, sign in signs:
                if sign.places > 1:
                    if not _NOT_THE_APP.search(path):
                        several.setdefault((feature, sign), []).append((path, index))
                elif not sign.files or sign.files.search(path):
                    add(feature, path, index, sign.why, sign.level, sign.question)
            for product_id in used if not _THEIR_OWN.search(path) else ():
                use(product_id, path, index)
    for (feature, sign), places in several.items():
        for path, index in places if len(places) >= sign.places else ():
            add(feature, path, index, sign.why, sign.level, sign.question)
    return result


def _rule_out(
    repo: Repo,
    result: Findings,
    lines: dict[str, list[str]],
    compose: dict[str, list[Service]],
    ref: Callable[[str, int], CodeRef],
) -> None:
    """Says what the app does not need, only when enough was read to prove it."""

    def no(feature: Feature, evidence: list[CodeRef], why: str) -> None:
        if evidence and feature not in result.clues:
            result.clues[feature] = Clue("not_needed", "code", why, evidence[:MAX_EVIDENCE])

    code = {path: "\n".join(lines[path]) for path in repo.files if kind_of(path) != "readme"}
    # One service of the project's own is the whole app, however many files were not read.
    # A worker can still run inside it, so nothing may mention one or start one.
    setup = [text for path, text in code.items() if kind_of(path) in ("manifest", "config")]
    starts_more = any(_WORKERS.search(text) or _STARTS_MORE.search(text) for text in setup) or any(
        _NEW_PROCESS.search(text)
        for path, text in code.items()
        if kind_of(path) == "source" and not _NOT_THE_APP.search(path)
    )
    if not repo.partial & {"manifest", "config"} and not starts_more:
        own = {path: own_services(found, repo.full_name) for path, found in compose.items()}
        if all(len(found) < 2 for found in own.values()):
            only = [ref(path, service.line) for path, found in own.items() for service in found]
            no(
                "background_workers",
                only,
                "The project's Docker setup runs the app as one service.",
            )

    manifests = [path for path in code if kind_of(path) == "manifest"]
    if repo.partial or not manifests or all(kind_of(path) != "source" for path in code):
        return

    def line_with(path: str, pattern: str) -> list[CodeRef]:
        found = [i for i, line in enumerate(lines[path]) if re.search(pattern, line[:MAX_LINE])]
        return [ref(path, index) for index in found[:1]]

    keeps_data = result.sqlite or result.clues.keys() & _KEEPS_DATA
    if not keeps_data and not any(_MAY_KEEP_DATA.search(text) for text in code.values()):
        listed = [found for path in manifests for found in line_with(path, "depend|require")]
        no("postgres", listed, "All the code was read, and none of it uses a database.")
        no("session_locks", listed, "There is no database, so there is no such lock.")
        if not any(_WRITES_FILES.search(text) for text in code.values()):
            no("backups", listed, "There is no database to back up.")
    if not starts_more and not any(_MAY_RUN_MORE.search(text) for text in code.values()):
        start = [found for path in manifests for found in line_with(path, r'"start"\s*:')]
        if len(start) == 1:
            no("background_workers", start, "All the code was read, and one command starts it all.")
