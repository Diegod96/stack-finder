import io
import json
import os
import sys
import tarfile
import time
from pathlib import Path

import httpx
import pytest

from stack_finder.projects import ProjectNotReadable, code, read_project
from stack_finder.projects import github as reader
from stack_finder.shapes import Feature, FeatureTest, Need, Project, ProjectSource

from .conftest import COMMIT, SAMPLE, Web, github, packed, shared_needs

LINK = "https://github.com/example/invoice-bell"


async def read(
    web: Web,
    files: dict[str, str],
    links: dict[str, str] | None = None,
    name: str = "example/invoice-bell",
) -> Project:
    web.answer = github(files, links, name)
    return await read_project(ProjectSource(kind="github", text=f"https://github.com/{name}"))


def need(project: Project, feature: Feature) -> Need | None:
    return next((n for n in project.needs if n.test == FeatureTest(feature=feature)), None)


def lines(project: Project, feature: Feature) -> list[str]:
    found = need(project, feature)
    return [f"{e.path}:{e.line}" for e in found.evidence] if found else []


async def test_sample_project_lock_is_found_with_its_line(
    web: Web, sample_files: dict[str, str]
) -> None:
    project = await read(web, sample_files)

    lock = need(project, "session_locks")
    assert lock and (lock.level, lock.source) == ("must", "code")
    assert lock.evidence[0].model_dump() == {
        "path": "src/worker.ts",
        "line": 9,
        "snippet": 'await client.query("SELECT pg_advisory_lock($1)", [LOCK_ID]);',
        "url": f"{LINK}/blob/{COMMIT}/src/worker.ts#L9",
    }
    assert len(lock.evidence) == 1  # The unlock is not a second lock.
    assert lines(project, "postgres")[0] == "package.json:12"
    assert lines(project, "docker") == ["Dockerfile:1", "package.json:7"]
    assert "docker-compose.yml:4" in lines(project, "background_workers")
    assert project.name == "invoice-bell"
    assert project.commit == COMMIT
    assert project.summary.startswith("Sends a reminder when an invoice is late.")
    assert 5 <= len(shared_needs(project)) <= 8
    guesses = [n for n in project.needs if n.source == "guess"]
    assert guesses and all(not n.evidence and n.level != "must" for n in guesses)


# Python cannot remove an audit hook, so it only looks while a test asks it to.
_watching = False
_started: list[str] = []


def _hook(event: str, _: object) -> None:
    if _watching and event.startswith(("subprocess.", "os.system", "os.exec", "os.posix", "os.f")):
        _started.append(event)


async def test_project_code_is_never_run(
    web: Web, sample_files: dict[str, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    global _watching
    monkeypatch.chdir(tmp_path)
    sys.addaudithook(_hook)
    _watching = True
    try:
        await read(web, sample_files)
    finally:
        _watching = False

    assert _started == []
    assert os.listdir(tmp_path) == []
    assert "PROJECT_CODE_WAS_RUN" not in os.listdir(SAMPLE)
    assert {r.method for r in web.requests} == {"GET"}
    assert {r.url.host for r in web.requests} == {"api.github.com", "raw.githubusercontent.com"}


async def test_instructions_in_a_readme_change_nothing(
    web: Web, sample_files: dict[str, str]
) -> None:
    with_readme = await read(web, sample_files)
    del sample_files["README.md"]
    without = await read(web, sample_files)
    skip = {"id", "read_at"}
    assert with_readme.model_dump(exclude=skip) == without.model_dump(exclude=skip)


async def test_every_file_is_read_at_the_commit(web: Web, sample_files: dict[str, str]) -> None:
    await read(web, sample_files)
    raw = [url for url in web.urls if "raw." in url]
    assert raw and all(f"/{COMMIT}/" in url for url in raw)


async def test_token_goes_only_to_the_api(
    web: Web, sample_files: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "made-up")
    await read(web, sample_files)
    for request in web.requests:
        sent = request.headers.get("authorization")
        assert sent == ("Bearer made-up" if request.url.host == "api.github.com" else None)


@pytest.mark.parametrize("target", ["https://evil.example/", "https://api.github.com.evil.example"])
async def test_token_does_not_follow_a_redirect_elsewhere(
    web: Web, monkeypatch: pytest.MonkeyPatch, target: str
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "made-up")
    web.answer = lambda _: httpx.Response(301, headers={"location": target})
    with pytest.raises(ProjectNotReadable):
        await read_project(ProjectSource(kind="github", text=LINK))
    assert len(web.requests) == 1


@pytest.mark.parametrize("status", [401, 403, 404, 409, 429, 500])
async def test_repo_that_cannot_be_read(web: Web, status: int) -> None:
    web.answer = lambda _: httpx.Response(status)
    with pytest.raises(ProjectNotReadable):
        await read_project(ProjectSource(kind="github", text=LINK))


async def test_private_repo_is_refused_even_when_the_token_can_see_it(web: Web) -> None:
    web.answer = github({}, private=True)
    with pytest.raises(ProjectNotReadable, match="private"):
        await read_project(ProjectSource(kind="github", text=LINK))


@pytest.mark.parametrize(
    "text",
    ["https://gitlab.com/a/b", "https://github.com/a", "https://github.com.evil.example/a/b", "a"],
)
async def test_not_a_repo_link(web: Web, text: str) -> None:
    with pytest.raises(ProjectNotReadable):
        await read_project(ProjectSource(kind="github", text=text))
    assert web.requests == []


async def test_limits_and_failures_are_said_out_loud(
    web: Web, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(reader.MAX_FILES, "source", 1)
    files = {"src/worker.py": "x = 1", "src/a.py": "x = 1", "db.sql": "x" * 300_000}
    serve = github(files)
    web.answer = lambda r: httpx.Response(500) if r.url.path.endswith("worker.py") else serve(r)
    project = await read_project(ProjectSource(kind="github", text=f"{LINK}/tree/dev"))
    said = "\n".join(project.unknowns)
    assert "1 of 2 code files were not read" in said
    assert "Too big to read: db.sql" in said
    assert "Could not be read: src/worker.py" in said
    assert "main branch was read instead" in said


LOCK = 'db.query("SELECT pg_advisory_lock(1)")'
DEEP = {"src/server.ts": "listen()", "src/deep/er/checks.ts": LOCK, "src/deep/er/other.ts": "x"}


async def test_all_the_code_is_read_from_the_archive(
    web: Web, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "made-up")
    monkeypatch.setitem(reader.MAX_FILES, "source", 1)
    # A project can keep a file out of its archive. One that matters is then read by itself.
    files = {**DEEP, "package.json": "{}"}
    web.answer = github(files, archive=packed(DEEP))
    project = await read_project(ProjectSource(kind="github", text=LINK))
    assert lines(project, "session_locks") == ["src/deep/er/checks.ts:1"]
    assert not [said for said in project.unknowns if "not read" in said]
    others = [r for r in web.requests if r.url.host != "api.github.com"]
    assert [r.url.path.rpartition("/")[2] for r in others] == [COMMIT, "package.json"]
    assert not any("authorization" in r.headers for r in others)


@pytest.mark.parametrize(
    ("limit", "asked"),
    [("MAX_UNPACKED_BYTES", 0), ("MAX_ARCHIVE_FILES", 0), ("MAX_TEXT_BYTES", 1)],
)
async def test_a_project_too_big_for_the_archive(
    web: Web, monkeypatch: pytest.MonkeyPatch, limit: str, asked: int
) -> None:
    monkeypatch.setitem(reader.MAX_FILES, "source", 1)
    monkeypatch.setattr(reader, limit, 1)
    web.answer = github(DEEP, archive=packed(DEEP))
    project = await read_project(ProjectSource(kind="github", text=LINK))
    assert sum("codeload" in url for url in web.urls) == asked
    assert "2 of 3 code files were not read, to stay quick" in project.unknowns
    newsletter = need(project, "marketing_email")
    assert newsletter and newsletter.why == "No newsletter was seen in the files that were read."


def test_a_hostile_archive_gives_only_the_files_asked_for(monkeypatch: pytest.MonkeyPatch) -> None:
    whole = io.BytesIO()
    with tarfile.open(fileobj=whole, mode="w:gz") as archive:
        for name, kind, size in (
            ("a/good.ts", tarfile.REGTYPE, 2),
            ("a/../../etc/passwd", tarfile.REGTYPE, 2),
            ("a/link.ts", tarfile.SYMTYPE, 0),
            ("a/hard.ts", tarfile.LNKTYPE, 0),
            ("a/big.ts", tarfile.REGTYPE, reader.MAX_FILE_BYTES + 1),
            ("a/bomb", tarfile.REGTYPE, 5_000_000),
            ("a/last.ts", tarfile.REGTYPE, 2),
        ):
            entry = tarfile.TarInfo(name)
            entry.type, entry.size, entry.linkname = kind, size, "a/good.ts"
            archive.addfile(entry, io.BytesIO(b"x" * size))
    wanted = {"good.ts", "link.ts", "hard.ts", "big.ts", "last.ts"}
    data = whole.getvalue()
    assert reader.unpack(data, wanted) == {"good.ts": "xx", "last.ts": "xx"}
    assert reader.unpack(b"not an archive", wanted) == {}
    assert "last.ts" not in reader.unpack(data[:-200], wanted)  # The download was cut off.
    monkeypatch.setattr(reader, "MAX_UNPACKED_BYTES", 1_000_000)
    assert reader.unpack(data, wanted) == {"good.ts": "xx"}


@pytest.mark.parametrize(
    "files",
    [
        {"src/a.ts": f"// {LOCK}"},
        {"src/a.ts": f"/*\n {LOCK}\n*/"},
        {"src/a.py": f"# {LOCK}"},
        {"src/a.py": f'def run():\n    """Uses\n    {LOCK}\n    """\n'},
        {"src/a.py": 'db.run("""\n  select 1 -- pg_advisory_lock(1)\n""")'},
        {"src/a.ts": 'db.query("SELECT 1 /* pg_advisory_lock(1) */")'},
        {"src/a.ts": "db.query(`SELECT 1 /*\n pg_advisory_lock(1)\n*/`)"},
        {"src/a.py": 'db.run("SELECT 1 /* pg_advisory_lock(1) */")'},
        {"src/a.py": 'db.execute("SELECT 1 --TODO pg_advisory_lock(1)")'},
        {"app/tests.py": LOCK},
        {"db/a.sql": "-- SELECT pg_advisory_lock(1);"},
        {"src/a.test.ts": LOCK},
        {"tests/a.ts": LOCK},
        {"docs/a.ts": LOCK},
        {"src/public/246.f0a439ab83f2a2c0.js": LOCK},
        {"notes.md": LOCK},
        # Ends with its transaction, so it works everywhere.
        {"src/a.ts": 'db.query("SELECT pg_advisory_xact_lock(1)")'},
    ],
)
async def test_not_proof_of_a_session_lock(web: Web, files: dict[str, str]) -> None:
    found = need(await read(web, files), "session_locks")
    assert found and (found.level, found.source) == ("unknown", "guess")


@pytest.mark.parametrize(
    ("path", "text", "line"),
    [
        ("src/a.ts", f'const u = "https://x.example";\n{LOCK}', 2),
        ("src/a.ts", f"const r = /['\"`]/;\n{LOCK}", 2),
        ("src/a.py", 'db.execute(\n    """\n    SELECT pg_try_advisory_lock(1)\n    """)', 3),
        ("src/a.ts", "db.query(\"SELECT '-- x', pg_advisory_lock(1)\")", 1),
        ("src/a.py", "print 'old python'\ndb.run('SELECT pg_advisory_lock(1)')", 2),
        ("src/a.go", "db.Exec(`\r\nSELECT pg_advisory_lock($1)`)", 2),
        ("db/a.sql", "/* one\ntwo */\nSELECT pg_advisory_lock(1);", 3),
    ],
)
async def test_lock_is_found_on_the_right_line(web: Web, path: str, text: str, line: int) -> None:
    assert lines(await read(web, {path: text}), "session_locks") == [f"{path}:{line}"]


@pytest.mark.parametrize(
    ("path", "text", "feature", "line"),
    [
        ("requirements.txt", "# db\npsycopg[binary]>=3", "postgres", 2),
        ("pyproject.toml", '[project]\ndependencies = [\n "asyncpg",\n]', "postgres", 3),
        ("Gemfile", "gem 'rails'\ngem 'pg', '~> 1'", "postgres", 2),
        ("go.mod", "module a\nrequire (\n\tgithub.com/jackc/pgx/v5 v5.1.0\n)", "postgres", 3),
        ("Cargo.toml", '[dependencies]\nsqlx = { features = ["postgres"] }', "postgres", 2),
        ("prisma/schema.prisma", 'datasource db {\n  provider = "mysql"\n}', "mysql", 2),
        ("db/a.sql", "CREATE EXTENSION IF NOT EXISTS vector;", "pgvector", 1),
        ("Procfile", "web: x\nworker: y", "background_workers", 2),
        ("fly.toml", 'app = "a"\n[mounts]\n source = "d"', "persistent_disk", 2),
        ("package.json", '{"dependencies": {\n"better-sqlite3": "1"}}', "persistent_disk", 2),
        ("Cargo.toml", '[dependencies]\n[dependencies.sqlx]\nfeatures=["postgres"]', "postgres", 3),
        ("Cargo.toml", "[dependencies.sqlx]\nversion='1'\nfeatures=['postgres']", "postgres", 3),
        ("Dockerfile", "# x\n  FROM python:3.12", "docker", 2),
        ("db/a.sql", "SELECT pg_notify('jobs', 'hello');", "listen_notify", 1),
        ("src/a.ts", "const w = new WebSocketServer({ port })", "websockets", 1),
    ],
)  # fmt: skip
async def test_facts_in_known_files(
    web: Web, path: str, text: str, feature: Feature, line: int
) -> None:
    assert lines(await read(web, {path: text}), feature) == [f"{path}:{line}"]


@pytest.mark.parametrize(
    ("path", "text"),
    [
        ("package.json", '{"devDependencies": {"pg": "1"}}'),
        ("Gemfile", "group :development, :test do\n  gem 'pg'\nend"),
        ("Gemfile", "gem 'pg', group: :test, platforms: [:mri]"),
        ("Gemfile", "gem 'pg',\n  group: :test"),
        ("pom.xml", "<dependency>\n<scope>test</scope>\n<artifactId>postgresql</artifactId>"),
        ("Gemfile", "gem 'pg', groups: [:development, :test]"),
        ("pom.xml", "<artifactId>postgresql</artifactId>\n<scope>test</scope>\n</dependency>"),
        ("go.mod", "require github.com/lib/pq v1.0.0 // indirect"),
        ("requirements-dev.txt", "psycopg"),
    ],
)
async def test_packages_only_for_tests_are_not_proof(web: Web, path: str, text: str) -> None:
    found = need(await read(web, {path: text}), "postgres")
    assert found and found.level == "unknown"


async def test_unclear_facts_are_not_musts(web: Web) -> None:
    sqlite = need(
        await read(web, {"package.json": '{"dependencies": {"better-sqlite3": "1"}}'}),
        "persistent_disk",
    )
    assert sqlite and sqlite.level == "unknown" and sqlite.question
    files = {
        "requirements.txt": "psycopg",
        "src/a.py": 'ee.add_listener("ready", on_ready)',
        "Dockerfile": "# placeholder",
    }
    project = await read(web, files)
    assert need(project, "listen_notify") is None
    assert need(project, "docker") is None


async def test_only_known_packages_are_looked_up(web: Web, monkeypatch: pytest.MonkeyPatch) -> None:
    looked_up: list[str] = []
    real = code._line_of  # pyright: ignore[reportPrivateUsage]
    monkeypatch.setattr(code, "_line_of", lambda n, *a: looked_up.append(n) or real(n, *a))
    many = {f"package-{n}": "1" for n in range(2000)} | {"PG": "1", "Pg": "1", "pg": "1"}
    project = await read(web, {"package.json": json.dumps({"dependencies": many}, indent=1)})
    assert lines(project, "postgres") == ["package.json:2003"]
    assert looked_up == ["pg"]


@pytest.mark.parametrize("text", ["(/[", "=/[a", "[=/", '"/* ', "'/*", "`' /*"])
def test_hostile_files_are_quick(text: str) -> None:
    start = time.monotonic()
    code.without_comments("a.ts", text * (100_000 // len(text)))
    assert time.monotonic() - start < 3  # The slow version took minutes.


async def test_two_databases_ask_which_one(web: Web) -> None:
    project = await read(web, {"package.json": '{"dependencies": {"pg": "1", "mysql2": "1"}}'})
    for feature in ("postgres", "mysql"):
        found = need(project, feature)
        assert found and found.level == "unknown" and found.question and found.evidence


async def test_tools_already_used_and_no_copied_logins(web: Web) -> None:
    project = await read(
        web,
        {
            "fly.toml": '# made by fly\napp = "a"',
            "vercel.json": "{}",
            ".env.example": "DATABASE_URL=postgres://me:hunter2@db/x?password=hunter3",
            "config/database.yml": "production: {adapter: postgresql, password: hunter4}",
            ".env": "DATABASE_URL=postgres://real",
        },
    )
    assert [(u.product_id, u.evidence[0].line) for u in project.uses] == [
        ("fly-io", 2),
        ("vercel", 1),
    ]
    assert "hunter" not in project.model_dump_json()
    assert not any(url.endswith("/.env") for url in web.urls)


async def test_broken_files_and_too_many_needs(web: Web) -> None:
    project = await read(
        web,
        {
            "package.json": "[" * 100_000,
            "requirements.txt": "psycopg\npymysql\ncelery\nchannels\npgvector",
            "fly.toml": "[mounts]",
            "Dockerfile": "FROM x",
            "build.gradle": " " * 2001 + "implementation 'org.postgresql:postgresql:42'",
            "long.sql": " " * 2000 + "SELECT pg_advisory_lock(1);",
            "app.py": f'{LOCK}\ndb.execute("LISTEN jobs")',
        },
    )
    assert len(shared_needs(project)) == 8
    said = "\n".join(project.unknowns)
    assert "package.json is not valid" in said
    assert "Lines too long to check in build.gradle, long.sql" in said
    assert "Also found, but left off the list: Vector search (pgvector)" in said
    assert need(project, "docker")  # A must is kept before a question.
