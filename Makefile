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
# How many tests run at once. Each worker has its own databases.
TEST_WORKERS ?= 3

APP := docker compose -f compose.yaml -f compose.app.yaml

.PHONY: check setup migrate db api web cli types ports up down clean setup-api setup-web check-lint check-types check-rules check-tests check-web bench

# CircleCI runs the same parts in two jobs. A new part must also go in .circleci/config.yml.
check: setup ## Set up and run every check. Start here
	@$(MAKE) -j5 check-lint check-types check-rules check-tests check-web

setup: ## Everything except the checks
	@$(MAKE) -j3 migrate setup-web

migrate: db setup-api
	@cd api && uv run stack-finder migrate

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
check-rules: ## The slow tests that need no database
	cd api && uv run pytest -q -n $(TEST_WORKERS) tests/rules tests/projects
check-tests: ## Every other test
	cd api && uv run pytest -q -n $(TEST_WORKERS) --ignore=tests/rules --ignore=tests/projects
check-web:
	cd web && pnpm types:check && pnpm lint && pnpm typecheck && pnpm test && pnpm build

api: ## Run the API
	cd api && uv run uvicorn stack_finder.app:app --reload --port $(API_PORT)

web: ## Run the page
	cd web && pnpm dev --port $(WEB_PORT)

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

bench: export READER_TOKEN := none
bench: setup ## Time the containers against this Mac. See bench/run.py
	$(APP) build --quiet
	api/.venv/bin/python bench/run.py $(ARGS)
