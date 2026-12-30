"""The command line. `make cli ARGS="..."`."""

import argparse
import asyncio
import json
from pathlib import Path

from . import deletion, members, prices
from .db import database_url, migrate


def main() -> None:
    parser = argparse.ArgumentParser(prog="stack-finder")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate", help="create or update the database tables")
    openapi = commands.add_parser("openapi", help="write the API description for the web types")
    openapi.add_argument("path", type=Path)
    prices.add_commands(commands.add_parser("prices", help="manage the price list"))
    deletion.add_commands(commands.add_parser("deletion", help="delete a member for good"))
    members.add_commands(commands.add_parser("members", help="add a member, and what has no owner"))
    args = parser.parse_args()

    if args.command == "migrate":
        print("applied:", ", ".join(asyncio.run(migrate(database_url()))) or "nothing new")
    elif args.command == "openapi":
        from .app import app

        args.path.write_text(json.dumps(app.openapi(), indent=2) + "\n")
    elif args.command in ("prices", "deletion", "members"):
        raise SystemExit(args.run(args))


if __name__ == "__main__":
    main()
