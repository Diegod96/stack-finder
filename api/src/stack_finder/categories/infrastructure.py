"""Databases, app hosting and servers. They share their needs, so they share one file.

`projects/code.py` has the rules that find these needs, as they look at more than one line.
"""

import re

from ..shapes import Category, Feature
from .base import Clue, Generic

# In the order they are shown. When there are too many, a must is kept before anything else.
FEATURES: dict[Feature, tuple[str, list[Category]]] = {
    "postgres": ("Postgres", ["database"]),
    "mysql": ("MySQL", ["database"]),
    "session_locks": ("Locks held for a whole session", ["database"]),
    "listen_notify": ("Live messages from the database (LISTEN/NOTIFY)", ["database"]),
    "pgvector": ("Vector search (pgvector)", ["database"]),
    "background_workers": ("A second process that is always running", ["app_hosting"]),
    "persistent_disk": ("A disk that survives restarts", ["app_hosting"]),
    "websockets": ("Live connections (WebSockets)", ["app_hosting"]),
    "eu_region": ("Hosted in Europe", ["database", "app_hosting", "server"]),
    "us_region": ("Hosted in the United States", ["database", "app_hosting", "server"]),
    "docker": ("Runs a Dockerfile", ["app_hosting", "server"]),
    "backups": ("Automatic backups", ["database"]),
    "always_on": ("Stays on all the time", ["database", "app_hosting"]),
}

# Asked about when nothing was found. The most useful question comes first.
DEFAULTS: dict[Feature, Clue] = {
    "postgres": Clue(
        "unknown", "guess", "It is not known which database it uses.", [], "Does it need Postgres?"
    ),
    "session_locks": Clue(
        "unknown",
        "guess",
        "No such lock was seen, but that does not prove there is none.",
        [],
        "Does it use a database lock so that only one copy of a job runs at a time?",
    ),
    "always_on": Clue(
        "unknown",
        "guess",
        "Some cheap plans sleep when nobody is using them, or expire.",
        [],
        "Must it stay on all the time, even when nobody is using it?",
    ),
    "backups": Clue(
        "nice",
        "guess",
        "Lost data is hard to replace, but nothing asks for backups.",
        [],
        "Would losing a day of data be a serious problem?",
    ),
    "background_workers": Clue(
        "unknown",
        "guess",
        "No separate worker was seen.",
        [],
        "Does it run jobs in the background, apart from the web app?",
    ),
}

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

PACKAGE_FACTS: dict[Feature, tuple[str, str]] = {
    "postgres": (
        "The app connects to Postgres with the {} package.",
        "pg postgres @neondatabase/serverless @vercel/postgres @supabase/supabase-js "
        "psycopg psycopg2 psycopg2-binary psycopg-binary asyncpg pg8000 "
        "github.com/lib/pq github.com/jackc/pgx gorm.io/driver/postgres "
        "tokio-postgres sqlx/postgres diesel/postgres sea-orm/sqlx-postgres postgrex "
        "postgresql npgsql npgsql.entityframeworkcore.postgresql ext-pdo_pgsql ext-pgsql",
    ),
    "mysql": (
        "The app connects to MySQL with the {} package.",
        "mysql mysql2 mysqlclient pymysql aiomysql @planetscale/database "
        "github.com/go-sql-driver/mysql gorm.io/driver/mysql "
        "sqlx/mysql diesel/mysql sea-orm/sqlx-mysql myxql "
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
        "channels rocket_ws actix-ws axum/ws",
    ),
}

# What a person writes in a description.
KEYWORDS: dict[Feature, str] = {
    "postgres": r"postgres(?:ql)?",
    "mysql": r"mysql|mariadb",
    "session_locks": r"session[- ](?:level[- ])?locks?|pg_advisory_lock",
    "listen_notify": r"listen\s*(?:/|and)\s*notify|pg_notify",
    "pgvector": r"pgvector",
    "background_workers": r"background (?:workers?|process(?:es)?)|worker process|celery|sidekiq",
    "persistent_disk": r"persistent (?:disk|volume|storage)",
    "websockets": r"web ?sockets?",
    "eu_region": r"(?:hosted|stored|stays?|servers?|region|data) (?:must )?(?:be |stay )?"
    r"(?:in|within) (?:the )?(?:eu|europe)",
    "us_region": r"(?:hosted|stored|stays?|servers?|region|data) (?:must )?(?:be |stay )?"
    r"(?:in|within) (?:the )?(?:us|usa|united states)",
    "docker": r"docker(?:file)?",
    "backups": r"backups?|backed up",
    "always_on": r"always[- ]on|never sleeps?|24/7",
}
# These can mean something else, so they only raise the question, and only when nothing clearer
# was said.
HINTS: dict[Feature, str] = {
    "session_locks": r"advisory[- ]locks?",
    "pgvector": r"vector search",
    "background_workers": r"background (?:jobs?|tasks?)",
    "persistent_disk": r"sqlite",
}

# A quote only counts as proof when it holds these words, so they are the vendors' usual ones.
SUPPORTS: dict[Feature, str] = {
    "postgres": "support Postgres",
    "mysql": "support MySQL",
    "session_locks": "support session-level advisory locks",
    "listen_notify": "support LISTEN/NOTIFY",
    "pgvector": "support pgvector",
    "backups": "support backups",
    "always_on": "run continuously",
    "docker": "support Docker",
    "websockets": "support WebSockets",
    "background_workers": "support background workers",
    "persistent_disk": "support a persistent disk",
    "root_access": "support root access",
    "public_ipv4": "support a public IPv4 address",
    "us_region": "support a US region",
    "eu_region": "support an EU region",
}

# The same for the daily price job, where the name of the feature is not enough.
OFFERS: dict[Feature, str] = {
    "session_locks": "session-level advisory locks",
    "listen_notify": "LISTEN/NOTIFY",
    "us_region": "a region in the United States",
    "eu_region": "a region in the European Union",
}

_HOSTING = re.compile(r"\b(?:heroku|hosting|paas|vercel|netlify|fly\.io)\b", re.I)
GENERIC: dict[str, Generic] = {
    "neon": Generic(
        "Neon Postgres",
        ("neon.com", "neon.tech"),
        re.compile(r"\b(?:postgres(?:ql)?|databases?)\b", re.I),
    ),
    "render": Generic("render.com", ("render.com",), _HOSTING),
    "railway": Generic("railway.com", ("railway.com",), _HOSTING),
}
