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

from ..shapes import CodeRef, Feature, UsedTool
from .needs import Clue

MAX_EVIDENCE = 3
MAX_LINE = 2_000  # Longer lines are generated code.

# --- Which files matter ------------------------------------------------------

# Not proof that the app does something, or not written by its authors.
_SKIP_DIR = re.compile(
    r"(^|/)(node_modules|vendor|third_party|packaging|dist|build|out|target|coverage|\.next|\.github"
    r"|\.devcontainer|docs?|documentation|website|tests?|__tests__|testing|testdata|specs?|e2e"
    r"|cypress|playwright|fixtures?|__mocks__|mocks?|examples?|samples?|benchmarks?|stories)/",
    re.I,
)
_SKIP_FILE = re.compile(
    r"(^|/)(test_[^/]*|(tests?|specs?)\.\w+|conftest\.py|[^/]*[._-](test|tests|spec|stories)\.\w+|[^/]*\.(min|d)\.\w+"
    r"|[^/]*requirements[^/]*(dev|test|lint|docs?)[^/]*|(dev|test|lint|docs?)[^/]*\.txt"
    r"|[^/]*compose[^/]*\btest[^/]*)$",
    re.I,
)
_MANIFEST = re.compile(
    r"(^|/)(package\.json|pyproject\.toml|Pipfile|[^/]*requirements[^/]*\.txt|requirements/[^/]+"
    r"\.txt|Gemfile|go\.mod|Cargo\.toml|composer\.json|mix\.exs|pom\.xml|build\.gradle(\.kts)?"
    r"|[^/]+\.csproj)$"
)
_COMPOSE = re.compile(r"(^|/)(docker-)?compose[^/]*\.ya?ml$")
_DOCKERFILE = re.compile(r"(^|/)(Dockerfile|Containerfile)$")
_ENV_EXAMPLE = re.compile(r"(^|/)\.?env[^/]*\.(example|sample|template|dist)$")
_DB_CONFIG = re.compile(
    r"(^|/)([^/]+\.prisma|drizzle\.config\.\w+|config/database\.yml|db/schema\.rb"
    r")$"
)
_SOURCE = re.compile(r"\.(js|jsx|ts|tsx|mjs|cjs|py|rb|go|rs|java|kt|cs|php|ex|exs|scala)$")
# Old projects have hundreds of these. Kept apart so they cannot crowd out the app's own code.
_MIGRATION = re.compile(r"(^|/)(migrations?|migrate|alembic/versions)/")
_ENTRY = re.compile(r"(^|/)(server|main|index|app)$")
_DATABASE_WORDS = re.compile(
    r"advisory|locks?|postgres|pg|db|database|sql|queue|workers?|jobs?|listen|notify|pubsub"
    r"|migrat\w*|scheduler?|cron|leader|vector|extensions?"
)
_APP_WORDS = re.compile(
    r"server|main|app|store|storage|repo|repository|models?|sockets?|websockets?|realtime"
    r"|settings|config|init|index"
)
_PAGE_WORDS = re.compile(r"components?|styles?|locales?|i18n|ui|public|static|assets|icons?")

# Product ids from the tool list, for tools a project is already set up to use.
USED_FILES = {
    "fly.toml": "fly-io",
    "render.yaml": "render",
    "vercel.json": "vercel",
    "netlify.toml": "netlify",
    "railway.json": "railway",
    "railway.toml": "railway",
    "heroku.yml": "heroku",
    "supabase/config.toml": "supabase",
}
USED_PACKAGES = {
    "@neondatabase/serverless": "neon",
    "@planetscale/database": "planetscale",
    "@supabase/supabase-js": "supabase",
}
_USED = re.compile(rf"(^|/)({'|'.join(re.escape(name) for name in USED_FILES)})$")


def kind_of(path: str) -> str | None:
    """manifest, config, database or source. None when the file is not worth reading."""
    if _SKIP_DIR.search(path) or _SKIP_FILE.search(path):
        return None
    if _MANIFEST.search(path):
        return "manifest"
    if path.endswith("Procfile") or any(
        rule.search(path) for rule in (_COMPOSE, _DOCKERFILE, _ENV_EXAMPLE, _DB_CONFIG, _USED)
    ):
        return "config"
    if path.endswith(".sql") or (_SOURCE.search(path) and _MIGRATION.search(path)):
        return "database"
    return "source" if _SOURCE.search(path) else None


def reading_order(path: str) -> tuple[int, int, str]:
    """Files most likely to use the database come first, then those nearest the top."""

    def words(text: str) -> list[str]:
        return re.findall(r"[a-z0-9]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", text).lower())

    folder, _, name = path.rpartition("/")
    # Files that start a program show what it does, so read those near the top.
    score = 6 if path.count("/") <= 2 and _ENTRY.search(path.rpartition(".")[0]) else 0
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
    **dict.fromkeys(
        "js jsx ts tsx mjs cjs go rs java kt kts cs scala prisma gradle mod".split(), "slash"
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


_PACKAGE_FACTS: dict[Feature, tuple[str, str]] = {
    "postgres": (
        "The app connects to Postgres with the {} package.",
        "pg postgres @neondatabase/serverless @vercel/postgres @supabase/supabase-js "
        "psycopg psycopg2 psycopg2-binary psycopg-binary asyncpg pg8000 "
        "github.com/lib/pq github.com/jackc/pgx tokio-postgres sqlx/postgres diesel/postgres "
        "sea-orm/sqlx-postgres postgrex postgresql npgsql "
        "npgsql.entityframeworkcore.postgresql ext-pdo_pgsql ext-pgsql",
    ),
    "mysql": (
        "The app connects to MySQL with the {} package.",
        "mysql mysql2 mysqlclient pymysql aiomysql @planetscale/database "
        "github.com/go-sql-driver/mysql sqlx/mysql diesel/mysql sea-orm/sqlx-mysql myxql "
        "mysql-connector-j mysql-connector-java mysqlconnector ext-pdo_mysql ext-mysqli",
    ),
    "pgvector": ("The app uses the {} package.", "pgvector github.com/pgvector/pgvector-go"),
    "session_locks": (
        "The {} package holds Postgres locks for a whole session.",
        "good_job with_advisory_lock",
    ),
    "background_workers": (
        "The {} package runs jobs in a separate worker process.",
        "celery sidekiq rq dramatiq resque",
    ),
    "websockets": (
        "The app keeps live connections open with the {} package.",
        "socket.io channels",
    ),
}
_SQLITE = set("better-sqlite3 sqlite3 github.com/mattn/go-sqlite3 modernc.org/sqlite".split())
_KNOWN = {name for _, listed in _PACKAGE_FACTS.values() for name in listed.split()}
_KNOWN |= _SQLITE | USED_PACKAGES.keys()


# --- Rules over lines --------------------------------------------------------


@dataclass
class Rule:
    feature: Feature
    files: Callable[[str], bool]
    pattern: re.Pattern[str]
    why: str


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

# The rules that find a database come first.
RULES = [
    Rule(
        "postgres",
        _in(_DB_CONFIG),
        re.compile(r"""\b(?:provider|dialect|adapter)\s*[=:]\s*["']?postgres(?:ql)?\b"""),
        "The database settings name Postgres.",
    ),
    Rule(
        "mysql",
        _in(_DB_CONFIG),
        re.compile(r"""\b(?:provider|dialect|adapter)\s*[=:]\s*["']?mysql2?\b"""),
        "The database settings name MySQL.",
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
        "postgres", _in(_COMPOSE), re.compile(_POSTGRES_IMAGE), "The Docker setup starts Postgres."
    ),
    Rule(
        "mysql",
        _in(_COMPOSE),
        re.compile(r"""^\s*image:\s*["']?(?:\S*/)?(?:mysql|mariadb)(?![\w-])"""),
        "The Docker setup starts MySQL.",
    ),
    Rule(
        "postgres",
        _in(_ENV_EXAMPLE),
        re.compile(r"\bpostgres(?:ql)?(?:\+\w+)?://"),
        "The example settings point to Postgres.",
    ),
    Rule(
        "mysql",
        _in(_ENV_EXAMPLE),
        re.compile(r"\bmysql2?(?:\+\w+)?://"),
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
        _in(_COMPOSE),
        re.compile(r"^\s+command:.*\b(?:worker|celery|sidekiq)\b", re.I),
        "The Docker setup starts a separate worker.",
    ),
    Rule(
        "background_workers",
        _in(_COMPOSE),
        re.compile(r"^(?: {2}| {4}|\t)[\w-]*worker[\w-]*:\s*$", re.I),
        "The Docker setup starts a separate worker.",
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


# --- Putting it together -----------------------------------------------------


@dataclass
class Repo:
    """Files read from one commit. `files` maps a path to its text."""

    full_name: str
    commit: str
    files: dict[str, str]


@dataclass
class Findings:
    clues: dict[Feature, Clue] = field(default_factory=dict[Feature, Clue])
    uses: list[UsedTool] = field(default_factory=list[UsedTool])
    unknowns: list[str] = field(default_factory=list[str])


# Settings files can hold a real login. Never copy one.
_SECRET = re.compile(
    r"""(\w://|(?:password|passwd|pwd|secret|token)\w*["']?\s*[:=]\s*)"""
    r"""(?:"[^"]*"|'[^']*'|[^\s,}]+)""",
    re.I,
)


def analyse(repo: Repo) -> Findings:
    """Everything the rules find. Same files, same answer."""
    result = Findings()
    raw_lines = {path: text.split("\n") for path, text in repo.files.items()}
    lines = {path: without_comments(path, text).split("\n") for path, text in repo.files.items()}

    def ref(path: str, index: int) -> CodeRef:
        snippet = _SECRET.sub(r"\1...", raw_lines[path][index].strip())[:200]
        return CodeRef(
            path=path,
            line=index + 1,
            snippet=snippet,
            url=f"https://github.com/{repo.full_name}/blob/{repo.commit}/{quote(path)}"
            f"#L{index + 1}",
        )

    def add(feature: Feature, path: str, index: int, why: str) -> None:
        clue = result.clues.setdefault(feature, Clue("must", "code", why))
        found = ref(path, index)
        if found not in clue.evidence and len(clue.evidence) < MAX_EVIDENCE:
            clue.evidence.append(found)

    def use(product_id: str, path: str, index: int) -> None:
        if all(tool.product_id != product_id for tool in result.uses):
            result.uses.append(UsedTool(product_id=product_id, evidence=[ref(path, index)]))

    sqlite: tuple[str, int] | None = None
    for path, text in repo.files.items():
        if kind_of(path) != "manifest":
            continue
        try:
            found = list(packages(path, text, lines[path]))
        except (ValueError, RecursionError, AttributeError, TypeError):
            result.unknowns.append(f"{path} is not valid, so its packages could not be read")
            continue
        for package, index in found:
            for feature, (why, listed) in _PACKAGE_FACTS.items():
                if package.lower() in listed.split():
                    add(feature, path, index, why.format(package))
            if package in USED_PACKAGES:
                use(USED_PACKAGES[package], path, index)
            if package.lower() in _SQLITE:
                sqlite = sqlite or (path, index)

    for rule in RULES:
        if rule is _LISTEN and "postgres" not in result.clues:
            continue
        for path in filter(rule.files, repo.files):
            for index, line in enumerate(lines[path]):
                if len(line) > MAX_LINE:
                    continue
                if rule.pattern.search(line):
                    add(rule.feature, path, index, rule.why)

    if "postgres" not in result.clues:
        if sqlite and "mysql" not in result.clues and "persistent_disk" not in result.clues:
            add("persistent_disk", *sqlite, "The app uses SQLite, which keeps its data in a file.")
            result.clues["persistent_disk"].level = "unknown"
            result.clues["persistent_disk"].question = "Is a SQLite file where real data lives?"

    # JSON and TOML packages are read by a real parser, so long lines there are no problem.
    long = [
        path
        for path in lines
        if (_app_code(path) or not path.endswith((".json", ".toml", "Pipfile")))
        and any(len(line) > MAX_LINE for line in lines[path])
    ]
    if long:
        more = f" and {len(long) - 3} more files" if len(long) > 3 else ""
        result.unknowns.append(f"Lines too long to check in {', '.join(long[:3])}{more}")

    without_docker = False
    for path in repo.files:
        first = next((i for i, line in enumerate(lines[path]) if line.strip()), 0)
        if match := _USED.search(path):
            use(USED_FILES[match[2]], path, first)
        without_docker |= path in ("vercel.json", "netlify.toml", "Procfile")
        if _DOCKERFILE.search(path) and "docker" not in result.clues:
            start = next(
                (i for i, x in enumerate(lines[path]) if re.match(r"\s*FROM\s+\S", x, re.I)), None
            )
            if start is not None:
                add("docker", path, start, "The project ships with a Dockerfile.")
    if without_docker and "docker" in result.clues:
        result.clues["docker"].level = "nice"
        result.clues["docker"].why += " It is also set up to run without one."
    return result
