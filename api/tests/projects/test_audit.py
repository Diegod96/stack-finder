"""Needs the accuracy audit in docs/accuracy found wrong or missing. Snippets are cut down."""

import json
import time

import pytest

from stack_finder.shapes import Feature

from .conftest import Web
from .test_github import lines, need, read


def package(*names: str, **more: object) -> str:
    return json.dumps({**more, "dependencies": dict.fromkeys(names, "1")}, indent=1)


# Rooms kept in memory: https://github.com/excalidraw/excalidraw-room
ROOM = {
    "package.json": package("express", "socket.io", scripts={"start": "node dist/index.js"}),
    "Dockerfile": 'FROM node:12-alpine\nEXPOSE 80\nCMD ["yarn", "start"]',
    "README.md": "# Rooms\n\n```sh\nyarn start:dev\n```\n# Start with pm2\n\npm2 start pm2.json\n",
    "src/index.ts": 'import { Server } from "socket.io";\nconst io = new Server(server, {\n'
    '  transports: ["websocket", "polling"],\n});',
    ".github/workflows/lint.yml": "on: push",
    "LICENSE": "MIT",
    "tsconfig.json": "{}",
}

# Checks other people's servers: https://github.com/louislam/uptime-kuma
KUMA = {
    "package.json": package("better-sqlite3", "croner", "knex", "mysql2", "pg", "socket.io"),
    "README.md": "### Docker Compose\ndocker compose up -d\n### Non-Docker\nnpm run setup",
    "compose.yaml": "services:\n  uptime-kuma:\n    image: louislam/uptime-kuma:2\n"
    '    volumes:\n      - ./data:/app/data\n    ports:\n      - "3001:3001"',
    "docker/builder-go.dockerfile": "FROM golang AS build",
    "docker/dockerfile": "ARG BASE_IMAGE=a\nFROM b AS build\nRUN npm ci\n"
    'FROM $BASE_IMAGE AS release\nEXPOSE 3001\nCMD ["node", "server/server.js"]\n'
    "FROM b AS pr-test\nEXPOSE 3000",
    "extra/push/Dockerfile": 'FROM node AS build\nENTRYPOINT ["/push"]',
    "server/database.js": 'config = {\n  client: "better-sqlite3",\n};\nconfig = {\n'
    '  client: "mysql2",\n};',
    "server/jobs.js": 'const Cron = require("croner");\nconst jobs = [\n'
    '  { interval: "14 03 * * *", run: clear },\n  { interval: "*/5 * * * *", run: vacuum },\n];\n'
    "for (const job of jobs) new Cron(job.interval, job.run);",
    "server/monitor-types/postgres.js": 'const { Client } = require("pg");\n'
    "const client = new Client(monitor.connectionString);",
}

# Three databases to choose from: https://github.com/dani-garcia/vaultwarden
VAULT = {
    "Cargo.toml": '[features]\nmysql = ["diesel/mysql"]\npostgresql = ["diesel/postgres"]\n'
    'sqlite = ["diesel/sqlite"]\n[dependencies]\nrocket_ws = { version = "0.2.0" }\n'
    'diesel = { version = "2", features = ["chrono"] }',
    ".env.template": "# DATABASE_URL=sqlite://data/db.sqlite3\n"
    "# DATABASE_URL=postgresql://user:password@host/name\n# ENABLE_WEBSOCKET=true",
    "docker/Dockerfile.alpine": "FROM alpine\nVOLUME /data\nEXPOSE 80",
    "docker/Dockerfile.debian": "FROM rust AS build\nFROM debian\nVOLUME /data\nEXPOSE 80",
    "README.md": "Use our container images.\n\n"
    "Alternatively, you can also [build it](https://example.com/Building-binary) yourself.",
    "src/config.rs": 'incomplete_2fa_schedule: String, def, "30 * * * * *".to_owned();',
}

# A web app and a jobs service: https://github.com/knowledgefutures/pubplatform
PUB = {
    "package.json": package(scripts={"start": "turbo start"}),
    "jobs/package.json": package("graphile-worker", "pg"),
    "Dockerfile": "FROM node AS base\nFROM base AS jobs\nFROM base AS app\nEXPOSE 3000",
    "README.md": "## Development\n\npnpm install\npnpm dev",
    "self-host/docker-compose.yml": "services:\n    # the app\n    platform:\n        depends_on:\n"
    "            minio-init:\n                condition: service_completed_successfully\n"
    '        image: ghcr.io/example/platform:latest\n        ports:\n            - "3000:3000"\n\n'
    "    platform-jobs:\n        image: ghcr.io/example/platform-jobs:latest\n"
    "    cache:\n        image: valkey/valkey:8-alpine\n    db:\n        image: postgres:17\n"
    "        volumes:\n            - postgres-data:/var/lib/postgresql/data",
    "jobs/src/index.ts": 'import type { TaskList } from "graphile-worker"\n'
    'import { run } from "graphile-worker"\n'
    "await client.query(`SELECT pg_advisory_lock(${ID})`)\n"
    "await client.query(`SELECT pg_advisory_unlock(${ID})`)\n"
    "const runner = await run({\n  pollInterval: 1000,\n})",
    "core/app/api/sse/route.ts": 'await client.query(`LISTEN "${channel}"`)',
    "core/lib/server/migrate.ts": "await sql`SELECT pg_advisory_lock(${ID})`.execute(db)\n"
    "await migrate()\nawait sql`SELECT pg_advisory_unlock(${ID})`.execute(db)",
}

# https://github.com/miniflux/v2
MINIFLUX = {
    "go.mod": "module miniflux.app/v2\nrequire (\n\tgithub.com/lib/pq v1.12.3\n)",
    "README.md": "Miniflux is available as a Docker image, Debian and RPM packages.",
    "packaging/debian/Dockerfile": 'FROM golang AS build\nCMD ["/src/build.sh"]',
    "packaging/docker/alpine/Dockerfile": "FROM golang AS build\nFROM alpine\nEXPOSE 8080",
    "packaging/rpm/Dockerfile": "FROM rockylinux",
    "internal/cli/scheduler.go": "for range time.Tick(frequency) {\n\tstore.FetchJobs()\n}",
}

# https://github.com/umami-software/umami
UMAMI = {
    "package.json": package("@prisma/client", "pg"),
    "prisma/schema.prisma": 'datasource db {\n  provider = "postgresql"\n}',
    "docker-compose.yml": "services:\n  umami:\n    image: ghcr.io/example/umami:latest\n"
    '    ports:\n      - "3000:3000"\n  db:\n    image: postgres:15-alpine',
    "scripts/check-db.js": "execSync(\n  'prisma migrate deploy', { env })",
}

PROJECTS = {
    "room": ROOM,
    "kuma": KUMA,
    "vault": VAULT,
    "pub": PUB,
    "miniflux": MINIFLUX,
    "umami": UMAMI,
}


@pytest.mark.parametrize(
    ("project", "feature", "level", "proof"),
    [
        ("room", "postgres", "not_needed", "package.json:5"),
        ("room", "session_locks", "not_needed", "package.json:5"),
        ("room", "backups", "not_needed", "package.json:5"),
        ("room", "background_workers", "not_needed", "package.json:3"),
        ("room", "websockets", "nice", "src/index.ts:3"),
        ("room", "docker", "nice", "README.md:8"),
        ("room", "always_on", "unknown", None),
        ("kuma", "postgres", None, None),
        ("kuma", "mysql", "unknown", "package.json:6"),
        ("kuma", "persistent_disk", "must", "compose.yaml:5"),
        ("kuma", "websockets", "nice", "package.json:8"),
        ("kuma", "docker", "nice", "docker/dockerfile:4"),
        ("kuma", "always_on", "must", "server/jobs.js:4"),
        ("vault", "postgres", "unknown", "Cargo.toml:3"),
        ("vault", "mysql", "unknown", "Cargo.toml:2"),
        ("vault", "persistent_disk", "must", "docker/Dockerfile.debian:3"),
        ("vault", "websockets", "nice", ".env.template:3"),
        ("vault", "docker", "nice", "docker/Dockerfile.debian:2"),
        ("vault", "always_on", "unknown", None),
        ("pub", "session_locks", "must", "core/lib/server/migrate.ts:1"),
        ("pub", "listen_notify", "must", "core/app/api/sse/route.ts:1"),
        ("pub", "background_workers", "must", "self-host/docker-compose.yml:11"),
        ("pub", "docker", "must", "Dockerfile:3"),
        ("pub", "always_on", "must", "jobs/src/index.ts:6"),
        ("miniflux", "docker", "nice", "packaging/docker/alpine/Dockerfile:2"),
        ("miniflux", "always_on", "unknown", None),
        ("miniflux", "background_workers", "unknown", None),
        ("umami", "session_locks", "must", "scripts/check-db.js:2"),
        ("umami", "background_workers", "not_needed", "docker-compose.yml:2"),
    ],
)
async def test_audited_needs(
    web: Web, project: str, feature: Feature, level: str | None, proof: str | None
) -> None:
    files = dict(PROJECTS[project])
    links = {"Dockerfile": "docker/Dockerfile.debian"} if project == "vault" else {}
    name = "louislam/uptime-kuma" if project == "kuma" else "example/invoice-bell"
    result = await read(web, files, links=links, name=name)
    found = need(result, feature)
    assert (found.level if found else None) == level
    assert proof is None or proof in lines(result, feature)


ON_SQLITE = "Will it stay on SQLite, or does it need Postgres?"
WILL_YOU = "Will you use Live connections (WebSockets)?"
SQLITE_FILE = 'datasource db {\n  provider = "sqlite"\n  url = "file:./prod.db"\n}'
POSTGRES = "services:\n  db:\n    image: postgres"


@pytest.mark.parametrize(
    ("files", "feature", "question"),
    [
        (KUMA, "mysql", "Which one will you run, SQLite or MySQL/MariaDB?"),
        (VAULT, "postgres", "Which one will you run, SQLite, Postgres or MySQL/MariaDB?"),
        ({"go.mod": "require gorm.io/driver/sqlite v1"}, "postgres", ON_SQLITE),
        ({".env.example": "# DATABASE_URL=sqlite://a.db"}, "postgres", ON_SQLITE),
        (
            {"package.json": package("graphile-worker")},
            "background_workers",
            "Do its jobs run in their own process, apart from the web app?",
        ),
        ({"Cargo.toml": '[features]\na = ["axum/ws"]'}, "websockets", WILL_YOU),
        # The settings say SQLite, and the Docker setup says Postgres.
        (
            {"prisma/schema.prisma": SQLITE_FILE, "compose.yml": POSTGRES},
            "postgres",
            "Which one will you run, SQLite or Postgres?",
        ),
        (
            {"prisma/schema.prisma": SQLITE_FILE, "compose.yml": POSTGRES},
            "persistent_disk",
            "Is a SQLite file where real data lives?",
        ),
    ],
)
async def test_the_question_fits_what_was_found(
    web: Web, files: dict[str, str], feature: Feature, question: str
) -> None:
    found = need(await read(web, files), feature)
    assert found and (found.level, found.question) == ("unknown", question)


async def test_the_lock_is_shown_where_it_is_held(web: Web) -> None:
    held, waits = "core/lib/server/migrate.ts:1", "jobs/src/index.ts:3"
    assert lines(await read(web, PUB), "session_locks") == [held, waits]


async def test_the_files_that_matter_are_read_first(web: Web) -> None:
    """Pubplatform has more migrations and more code than the reader takes."""
    triggers = "core/prisma/consolidated-triggers.sql"
    files = PUB | {triggers: "PERFORM pg_notify('changes', 'x');"}
    files |= {f"core/prisma/migrations/2024{n:04}_a/migration.sql": "SELECT 1;" for n in range(60)}
    files |= {f"core/app/c/components/Button{n}.tsx": "" for n in range(200)}
    project = await read(web, dict(sorted(files.items())))
    assert {f"{triggers}:1", "core/app/api/sse/route.ts:1"} <= set(lines(project, "listen_notify"))
    assert "core/lib/server/migrate.ts:1" in lines(project, "session_locks")


async def test_a_must_is_kept_when_the_list_is_full(web: Web) -> None:
    files = PUB | {
        "core/package.json": package("socket.io"),
        "Dockerfile": "FROM node\nVOLUME /data\nEXPOSE 3000",
    }
    project = await read(web, files)
    kept = need(project, "always_on")
    assert kept and kept.level == "must"
    assert need(project, "websockets") is None
    assert any("WebSockets" in note for note in project.unknowns)


async def test_the_summary_names_only_what_was_found(web: Web) -> None:
    assert (await read(web, ROOM)).summary.endswith(
        "Found in the code: Live connections (WebSockets), Runs a Dockerfile."
    )


@pytest.mark.parametrize(
    ("line", "shown"),
    [
        ("API_KEY=hunter2 npm start", "API_KEY=... npm start"),
        ("npm start -- --api-key hunter2", "npm start -- --api-key ..."),
        ("npm start postgres://me:a,hunter2@host/db now", "npm start postgres://... now"),
    ],
)
async def test_a_login_in_a_readme_is_not_copied(web: Web, line: str, shown: str) -> None:
    found = need(await read(web, {"Dockerfile": "FROM a", "README.md": line}), "docker")
    assert found and found.evidence[-1].snippet == shown


@pytest.mark.parametrize("target", ["app/Dockerfile", "app/server.prod"])
async def test_a_link_at_the_top_says_which_dockerfile_is_the_apps(web: Web, target: str) -> None:
    files = {target: "FROM node\nVOLUME /data", "docker/Dockerfile.helper": "FROM a\nEXPOSE 80"}
    project = await read(web, files, links={"Dockerfile": target})
    assert lines(project, "docker") == [f"{target}:1"]
    assert lines(project, "persistent_disk") == [f"{target}:2"]


COMPOSE = "services:\n  web:\n    build: .\n    ports: ['80:80']\n"
CRON = 'import cron from "node-cron";\n'
BOSS = 'import B from "pg-boss";\n'
GRAPHILE = 'import { run } from "graphile-worker";\n'
APSCHEDULER = "from apscheduler.schedulers.blocking import BlockingScheduler\n"
DISK: Feature = "persistent_disk"


@pytest.mark.parametrize(
    ("files", "feature", "level"),
    [
        # Docker.
        (
            {"Dockerfile": "FROM a", "README.md": "It does not run without Docker."},
            "docker",
            "must",
        ),
        ({"Dockerfile": "FROM a", "README.md": "docker run app node server.js"}, "docker", "must"),
        ({"Dockerfile": "FROM a", "README.md": "npm run start:dev"}, "docker", "must"),
        ({"Dockerfile": "FROM a", "README.md": "npm start"}, "docker", "nice"),
        ({"web/Dockerfile": "FROM a\nEXPOSE 1", "web/vercel.json": "{}"}, "docker", "nice"),
        ({"web/Dockerfile": "FROM a\nEXPOSE 1", "blog/vercel.json": "{}"}, "docker", "must"),
        (
            {"Dockerfile": "FROM a", "package.json": '{"scripts": {\n"start": "node a.js"\n}}'},
            "docker",
            "nice",
        ),
        (
            {"Dockerfile": "FROM a", "package.json": '{"scripts":{"start":"node a.js"}}'},
            "docker",
            "nice",
        ),
        ({"docker/Dockerfile": "FROM a"}, "docker", "must"),
        ({"tools/lint/Dockerfile": "FROM a"}, "docker", None),
        ({"Dockerfile.dev": "FROM a\nEXPOSE 80"}, "docker", None),
        ({"Dockerfile": "FROM a\nVOLUME /tmp"}, "persistent_disk", None),
        # Databases.
        ({"go.mod": "require gorm.io/driver/postgres v1.6.3"}, "postgres", "must"),
        ({".env.example": "DB_CONNECTION=mysql"}, "mysql", "must"),
        ({".env.example": "A=mysql://a\n# A=postgres://a"}, "postgres", None),
        ({".env.example": "# A=postgres://a"}, "postgres", "unknown"),
        ({"go.mod": "require gorm.io/driver/sqlite v1"}, "postgres", "unknown"),
        (
            {"a/settings.py": "django.db.backends.sqlite3\ndjango.db.backends.postgresql"},
            "postgres",
            "unknown",
        ),
        ({"test-env/compose.yml": "services:\n  d:\n    image: postgres"}, "postgres", "unknown"),
        (UMAMI | {"package.json": package("pg", "better-sqlite3")}, "postgres", "must"),
        # The database it runs on can be set up in another file.
        (
            {
                "package.json": package("pg", "mysql2"),
                "a.ts": 'import { Pool } from "pg"; new Pool(config)',
                "b.ts": "knex({ client: 'mysql2' })",
            },
            "postgres",
            "unknown",
        ),
        (
            {
                "package.json": package("pg", "mysql2"),
                "a.ts": 'import "pg"; new Pool({ connectionString: config.pg.connectionString })',
                "b.ts": "knex({ client: 'mysql2' })",
            },
            "postgres",
            "unknown",
        ),
        ({"prisma/schema.prisma": SQLITE_FILE}, DISK, "must"),
        (
            {"prisma/schema.prisma": SQLITE_FILE.replace("./prod.db", ":memory:?cache=shared")},
            DISK,
            "unknown",
        ),
        (
            {
                "Cargo.toml": '[features]\ndefault = ["sqlx?/postgres"]\n[dependencies]\n'
                'sqlx = { version = "1", optional = true }'
            },
            "postgres",
            "unknown",
        ),
        ({"Cargo.toml": '[features]\na = ["diesel/postgres"]'}, "postgres", "unknown"),
        (
            {"Cargo.toml": '[features]\ndefault = ["a"]\na = ["diesel/postgres"]'},
            "postgres",
            "must",
        ),
        (
            {"Cargo.toml": '[dependencies]\ntokio-postgres = { version = "1", optional = true }'},
            "postgres",
            "unknown",
        ),
        ({"compose.yml": f"{COMPOSE}    environment:\n      - A=https://a/data"}, DISK, None),
        ({"compose.yml": f"{COMPOSE}    volumes:\n      - ./data:/app/data"}, DISK, "must"),
        (
            {
                "compose.yml": f"{COMPOSE}    volumes:\n"
                "      - target: /app/data\n        type: tmpfs"
            },
            DISK,
            None,
        ),
        # The app's own settings say where this Postgres is, so it is the app's.
        (
            KUMA | {"server/stats.js": 'require("pg").Pool(process.env.STATS_URL)'},
            "postgres",
            "unknown",
        ),
        (
            UMAMI | {".env.example": "PRISMA_SCHEMA_DISABLE_ADVISORY_LOCK=1"},
            "session_locks",
            "unknown",
        ),
        (
            UMAMI | {"a.ts": 'console.info("PRISMA_SCHEMA_DISABLE_ADVISORY_LOCK")'},
            "session_locks",
            "must",
        ),
        (
            UMAMI | {".env.example": "# PRISMA_SCHEMA_DISABLE_ADVISORY_LOCK=1"},
            "session_locks",
            "must",
        ),
        # Live connections.
        (
            ROOM
            | {
                "src/index.ts": 'import "socket.io"; import { io } from "socket.io-client";\n'
                'new Server(a); io(remote, { transports: ["websocket"] })'
            },
            "websockets",
            "nice",
        ),
        (
            {"a.ts": 'import { io } from "socket.io-client"; io(u, { transports: ["websocket"] })'},
            "websockets",
            None,
        ),
        (
            ROOM | {"src/index.ts": '"socket.io"; ({ transports: ["websocket"] })'},
            "websockets",
            "must",
        ),
        ({"Cargo.toml": '[dependencies]\nrocket_ws = "0.2"'}, "websockets", "must"),
        # Another database could be the one, and then this does not matter.
        (
            {"package.json": package("pg", "mysql2"), "a.ts": "sql`SELECT pg_notify('a', 'b')`"},
            "listen_notify",
            "unknown",
        ),
        # A second process.
        (
            {
                "compose.yml": "services:\n  nginx:\n    build: a\n    ports: ['80:80']\n"
                "  main:\n    build: b"
            },
            "background_workers",
            "unknown",
        ),
        ({"compose.yml": f"{COMPOSE}  mailer:\n    build: ."}, "background_workers", "must"),
        ({"compose.yml": f"{COMPOSE}  api:\n    build: ."}, "background_workers", "unknown"),
        ({"compose.yml": f"{COMPOSE}  migrate:\n    build: ."}, "background_workers", "unknown"),
        (
            {"compose.yml": f"{COMPOSE}  mail:\n    image: axllent/mailpit"},
            "background_workers",
            "not_needed",
        ),
        (
            {"compose.yml": COMPOSE, "Dockerfile": "CMD run-both web worker"},
            "background_workers",
            "unknown",
        ),
        ({"package.json": package("graphile-worker")}, "background_workers", "unknown"),
        (
            {"compose.yml": f"{COMPOSE}    command: gunicorn app:wsgi --workers 4"},
            "background_workers",
            "unknown",
        ),
        (
            {"compose.yml": f"{COMPOSE}  api:\n    build: .\n    command: node worker.js"},
            "background_workers",
            "must",
        ),
        (
            {"compose.yml": f"{COMPOSE}    command: sh -c 'node send.js & node web.js'"},
            "background_workers",
            "unknown",
        ),
        (UMAMI | {"a.ts": 'child_process.spawn("b")'}, "background_workers", "unknown"),
        *(
            (
                {"package.json": package("a", scripts={"start": start}), "a.js": ""},
                "background_workers",
                "unknown",
            )
            for start in ("node a.js & node b.js", "pm2 start all", "run-p web jobs")
        ),
        # Stays on all the time.
        ({"a.py": f"{APSCHEDULER}s.add_job(f, 'interval', seconds = 30)"}, "always_on", "must"),
        (
            {"a.py": f"{APSCHEDULER}s.add_job(f, 'interval', seconds=60 * 60)"},
            "always_on",
            "unknown",
        ),
        ({"a.py": f"{APSCHEDULER}s.add_job(f, hours = 1, seconds=30)"}, "always_on", "unknown"),
        ({"a.ts": f"{GRAPHILE}run({{ pollInterval: 1000 }})"}, "always_on", "must"),
        ({"a.ts": f"{GRAPHILE}run({{ pollInterval: 3600000 }})"}, "always_on", "unknown"),
        ({"a.ts": f"{GRAPHILE}run({{ pollInterval }})"}, "always_on", "unknown"),
        ({"a.ts": f"{BOSS}new B(a).work(q, f)"}, "always_on", "must"),
        (
            {"a.ts": f"{BOSS}new B(a).work(q, {{ pollingIntervalSeconds: 900 }}, f)"},
            "always_on",
            "unknown",
        ),
        ({"a.py": f"{APSCHEDULER}s.add_job(f, 'interval', seconds=30)"}, "always_on", "must"),
        ({"a.py": f"{APSCHEDULER}s.add_job(f, 'interval', seconds=3600)"}, "always_on", "unknown"),
        (
            {"a.py": f"{APSCHEDULER}s.add_job(f, 'interval', hours=1, seconds=30)"},
            "always_on",
            "unknown",
        ),
        (
            {"a.ts": f'{CRON}const example = "* * * * *";\ncron.schedule("0 * * * *", run)'},
            "always_on",
            "unknown",
        ),
        ({"a.ts": f'{CRON}cron.schedule("*/5 * * * *", run)'}, "always_on", "must"),
        ({"a.ts": f'{CRON}cron.schedule("0 * * * *", run)'}, "always_on", "unknown"),
        ({"cron-tester.ts": f'{CRON}cron.schedule("* * * * *", run)'}, "always_on", "unknown"),
        ({"scripts/a.ts": f'{CRON}cron.schedule("* * * * *", run)'}, "always_on", "unknown"),
        ({"a.ts": f'{CRON}cron.schedule("*/30 * * * *", run)'}, "always_on", "unknown"),
        ({"a.ts": f'{CRON}const example = "* * * * *"'}, "always_on", "unknown"),
        (
            {"a.py": 'KINDS = ("cron",)\nschedule = CharField(default="* * * * *")'},
            "always_on",
            "unknown",
        ),
        ({"a.ts": 'import { run } from "./x";\nrun({ pollInterval: 1 })'}, "always_on", "unknown"),
        # Not all of the code was read, so nothing is ruled out.
        (ROOM | {"src/store.c": "x"}, "postgres", "unknown"),
        (ROOM | {"src/big.ts": "x" * 300_000}, "postgres", "unknown"),
        (ROOM | {"src/long.ts": "x" * 3_000}, "postgres", "unknown"),
        (ROOM | {"src/store.ts": 'import "nedb"'}, "postgres", "unknown"),
        (ROOM | {"src/store.ts": 'import "nedb"'}, "backups", "nice"),
        (ROOM | {"src/store.ts": 'fs.writeFileSync("/data/a.json", b)'}, "backups", "nice"),
        (
            {"package.json": package("pg"), "a.ts": "new Pool().query(a)"},
            "session_locks",
            "unknown",
        ),
        ({"package.json": package("pg"), "a.ts": "new Pool().query(a)"}, "backups", "nice"),
        (ROOM | {"Dockerfile": "FROM a\nVOLUME /data"}, "postgres", "unknown"),
        (ROOM | {"src/jobs.ts": "new Worker()"}, "background_workers", "unknown"),
        (ROOM | {"src/jobs.ts": "queue.process(send)"}, "background_workers", "unknown"),
    ],
)
async def test_close_calls(
    web: Web, files: dict[str, str], feature: Feature, level: str | None
) -> None:
    found = need(await read(web, files), feature)
    assert (found.level if found else None) == level


@pytest.mark.parametrize(
    ("path", "text"),
    [
        ("src/a.ts", "_"),
        ("README.md", "]("),
        ("README.md", "install "),
        ("README.md", "npm start token"),
        (".env.example", "ENABLE_"),
        ("compose.yml", "services:\n a:\n  - :/data"),
        ("compose.yml", "services:\n" + "".join(f" a{n}:\n  build: .\n" for n in range(9_000))),
        (
            "Cargo.toml",
            "[features]\n" + "".join(f'a{n} = ["sqlx/mysq\\u006c"]\n' for n in range(6_000)),
        ),
        (
            "Cargo.toml",
            f"[features]\ndefault = [{', '.join(f'"a{n}/b"' for n in range(6_000))}]\n"
            + "[dependencies]\n"
            + "".join(f'b{n} = "1"\n' for n in range(6_000)),
        ),
        ("compose.yml", "services:\n a:\n  command: java " + "a:" * 90_000),
        ("a.ts", "a.conf" * 30_000),
        ("a.ts", CRON + "cron.schedule(a, "),
        ("a.ts", CRON + "".join(f"cron.schedule(a{n}, b) " for n in range(8_000))),
    ],
)
async def test_hostile_files_are_quick(web: Web, path: str, text: str) -> None:
    start = time.monotonic()
    await read(web, {"package.json": package("a"), path: text * (190_000 // len(text))})
    assert time.monotonic() - start < 3
