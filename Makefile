# Every checkout gets its own ports and database, worked out from its folder.
# If a port is taken, pass another number: make check N=123
ID := $(shell printf '%s' '$(CURDIR)' | cksum | cut -d' ' -f1)
N := $(shell expr $(ID) % 9000)
export DB_PORT := $(shell expr 20000 + $(N))
export API_PORT := $(shell expr 30000 + $(N))
export WEB_PORT := $(shell expr 40000 + $(N))
export COMPOSE_PROJECT_NAME := stack-finder-$(ID)
export DATABASE_URL := postgresql://stack:stack@127.0.0.1:$(DB_PORT)/stack
export API_URL := http://127.0.0.1:$(API_PORT)
export NEXT_TELEMETRY_DISABLED := 1
# Otherwise pyright asks PyPI for a newer version of itself each time.
export PYRIGHT_PYTHON_IGNORE_WARNINGS := 1
# How many tests run at once. Each worker has its own databases.
TEST_WORKERS ?= 4

# Which data was deleted (see README, "The owner"). Belongs to this checkout's database.
LEDGER := $(CURDIR)/.local/ledger.json

APP := docker compose -f compose.yaml -f compose.app.yaml

.PHONY: check setup migrate db preview api web cli types ports up down clean setup-api setup-web check-lint check-types check-tests check-web check-cloud check-layers bench

# GitHub Actions runs the same parts in two jobs. A new part must also go in .github/workflows/check.yml.
check: setup ## Set up and run every check. Start here
	@$(MAKE) -j4 check-lint check-types check-tests check-web check-cloud check-layers

setup: ## Everything except the checks
	@$(MAKE) -j3 migrate setup-web

migrate cli api: export DELETION_LEDGER := $(LEDGER)
migrate: export DELETION_DATABASE_URL := $(DATABASE_URL)
migrate: db setup-api
	@cd api && uv run stack-finder migrate
	@test -e "$(LEDGER)" || { mkdir -p -m 700 "$(CURDIR)/.local" && cd api && uv run stack-finder deletion new; }

db:
	docker compose up --wait --quiet-pull
setup-api:
	cd api && uv sync --locked --quiet
setup-web:
	cd web && pnpm install --frozen-lockfile --silent

check-lint:
	cd api && uv run ruff format --check . && uv run ruff check .
check-types:
	cd api && uv run pyright
check-tests: ## Only some: make check-tests TESTS=tests/rules
	cd api && uv run pytest -q -n $(TEST_WORKERS) $(TESTS)
check-web:
	cd web && pnpm types:check && pnpm lint && pnpm typecheck && pnpm test && pnpm build
check-cloud: ## The Worker alone, with stand-ins for Cloudflare
	node cloud/test/run.mjs cloud/test/worker.test.mjs cloud/test/capacity.test.mjs cloud/test/closed.test.mjs cloud/test/lease.test.mjs cloud/test/approved.test.mjs
# After check-web, because it runs the page that was built there and nothing else may build it then.
check-layers: check-web ## The page, the Worker and the API together, offline
	node cloud/test/run.mjs cloud/test/layers.test.mjs

preview: db ## Look at the page by hand with made-up vendors, offline. Needs `make setup` once
	cd web && pnpm build
	node cloud/test/preview.mjs

# Only for this machine: what the page proves itself with, and where it is.
api: export API_INTERNAL_TOKEN := only-on-this-machine
web: export API_TOKEN := only-on-this-machine
api web: export APP_ORIGIN := http://localhost:$(WEB_PORT)

api: ## Run the API
	cd api && uv run uvicorn stack_finder.app:app --reload --port $(API_PORT)

web: ## Run the page
	cd web && pnpm dev --port $(WEB_PORT) --hostname 127.0.0.1

cli: ## make cli ARGS="migrate"
	cd api && uv run stack-finder $(ARGS)

types: ## Write web/src/api-types.ts from api/src/stack_finder/shapes.py
	cd web && pnpm types

ports:
	@echo "page http://localhost:$(WEB_PORT)  api $(API_URL)  database $(DATABASE_URL)"

up: export READER_TOKEN := $(shell openssl rand -hex 32)
up: ## Run the API and the page reader in containers. Uses the same port as `make api`
	$(APP) up --build --wait
	@echo "api $(API_URL)"
	@echo "price job: docker exec $(COMPOSE_PROJECT_NAME)-api-1 stack-finder prices run"

down clean: export READER_TOKEN := none
down: ## Stop those containers. The database keeps running
	$(APP) rm --stop --force api reader

clean: ## Delete this checkout's database, containers and images
	$(APP) down --volumes --rmi local
	rm -rf "$(CURDIR)/.local"

bench: export READER_TOKEN := none
bench: setup ## Time the containers against this Mac. See bench/run.py
	$(APP) build --quiet
	api/.venv/bin/python bench/run.py $(ARGS)
