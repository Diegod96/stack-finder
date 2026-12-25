"""The memory a project's own files ask for, and what it does to the starting amounts."""

import time
from decimal import Decimal

import pytest

from stack_finder.shapes import Category
from stack_finder.sizes import SIZES, sizes_for

from .conftest import COMMIT, Web
from .test_github import LINK, read

# An app with a worker beside it: https://github.com/David-Crty/databasement
HELM = """image:
  repository: example/invoice-bell
resources:
  limits:
    memory: 1024Mi
  requests:
    cpu: 100m
    memory: 512Mi
worker:
  enabled: true
  resources:
    limits:
      memory: 512Mi
    requests:
      memory: 256Mi
agents: {}
#  main:
#    resources:
#      requests:
#        memory: 128Mi
"""
KUBERNETES = """apiVersion: apps/v1
kind: Deployment
metadata:
  name: bell
spec:
  template:
    spec:
      initContainers:
      - name: migrate
        image: ghcr.io/example/invoice-bell
        resources: {requests: {memory: 4Gi}}
      containers:
      - name: web
        image: ghcr.io/example/invoice-bell:2
        resources: {limits: {memory: 2Gi}, requests: {cpu: 1, memory: "1Gi"}}
      - name: log-shipper
        image: fluent/fluent-bit
        resources:
          requests:
            memory: 2Gi
---
kind: StatefulSet
metadata:
  name: bell-db
spec:
  template:
    spec:
      containers:
        - image: example/invoice-bell-postgres
          resources:
            requests:
              memory: 8Gi
"""
COMPOSE = """services:
  app:
    build: .
    mem_limit: 4g
    mem_reservation: 384m
  worker:
    build: .
    deploy:
      resources:
        limits:
          memory: 2G
        reservations:
          memory: ${WORKER_MEMORY:-1G}
  migrate:
    build: .
    mem_reservation: 8g
  extra:
    build: .
    profiles: [extra]
    mem_reservation: 8g
  db:
    image: postgres:17
    mem_reservation: 2g
  cache:
    build: ./cache
    mem_reservation: 2g
"""


@pytest.mark.parametrize(
    ("files", "found"),
    [
        ({"helm/bell/values.yaml": HELM}, {"helm/bell/values.yaml:8": 0.5, ":15": 0.25}),
        ({"k8s/app.yaml": KUBERNETES}, {"k8s/app.yaml:15": 1}),
        ({"docker-compose.yml": COMPOSE}, {"docker-compose.yml:5": 0.375, ":13": 1}),
        # Two ways to run the same app are not added up. The one that asks for most counts.
        (
            {"docker-compose.yml": COMPOSE, "chart/values.yaml": HELM},
            {"docker-compose.yml:5": 0.375, ":13": 1},
        ),
        ({"k8s/a.yaml": KUBERNETES, "k8s/b.yaml": KUBERNETES}, {"k8s/a.yaml:15": 1}),
        ({"chart/values.yaml": HELM.replace("enabled: true", "enabled: false")}, {":8": 0.5}),
        # The image of something else, a database the chart brings, and a part nobody can name.
        (
            {"chart/values.yaml": HELM.replace("example/invoice-bell", "bitnami/thing")},
            {},
        ),
        ({"chart/values.yaml": HELM.replace("worker:", "postgresql:")}, {":8": 0.5}),
        ({"chart/values.yaml": HELM.replace("worker:", "meilisearch:")}, {":8": 0.5}),
        ({"charts/redis/values.yaml": HELM}, {}),
        # Not a number, a limit alone, and files that are not how the app is run.
        ({"chart/values.yaml": HELM.replace("512Mi", "{{ x }}").replace("256Mi", "100m")}, {}),
        ({"docker-compose.yml": "services:\n  app:\n    build: .\n    mem_limit: 1g"}, {}),
        ({"docker-compose.dev.yml": COMPOSE, "k8s/overlays/big/app.yaml": KUBERNETES}, {}),
        ({"tests/values.yaml": HELM, "chart/templates/app.yaml": KUBERNETES}, {}),
    ],
)
async def test_only_what_its_own_processes_ask_for(
    web: Web, files: dict[str, str], found: dict[str, float]
) -> None:
    project = await read(web, files)
    lines = [f"{ask.evidence.path}:{ask.evidence.line}" for ask in project.memory]
    assert len(lines) == len(found)
    assert all(line.endswith(wanted) for line, wanted in zip(lines, found, strict=True)), lines
    assert [float(ask.gb) for ask in project.memory] == list(found.values())


async def test_the_starting_memory_is_never_less_than_the_project_asks_for(web: Web) -> None:
    project = await read(web, {"helm/bell/values.yaml": HELM})
    assert project.memory[1].evidence.model_dump() == {
        "path": "helm/bell/values.yaml",
        "line": 15,
        "snippet": "memory: 256Mi",
        "url": f"{LINK}/blob/{COMMIT}/helm/bell/values.yaml#L15",
    }

    def memory(category: Category) -> list[tuple[Decimal, Decimal, Decimal]]:
        found = [size.usage["memory_gb"] for size in sizes_for(category, project)]
        return [(m.low, m.value, m.high) for m in found]

    d = Decimal
    # Everything shares one server. A host gives each process a machine. A database is neither.
    assert memory("server")[:2] == [(d("0.75"), d("0.75"), d("1.5"))] * 2
    assert memory("app_hosting")[:2] == [(d("0.5"), d("0.5"), d(1))] * 2
    assert memory("server")[2] == (d(1), d(2), d(4))  # Our guess is higher.
    project.memory[0].gb = d("1.25")
    assert memory("server")[2] == (d("1.5"), d(2), d(4))
    none = project.model_copy(update={"memory": []})
    assert sizes_for("database", project) == sizes_for("database", none) == sizes_for("database")
    assert SIZES[1].usage["memory_gb"].value == d("0.5")


@pytest.mark.parametrize("path", ["chart/values.yaml", "k8s/a.yaml", "compose.yaml"])
async def test_hostile_files_are_quick(web: Web, path: str) -> None:
    start = time.monotonic()
    for text in ("a: {" * 40_000, "- a: 1\n" * 25_000, " " * 190_000 + "a:", "---\n" * 45_000):
        await read(web, {path: text})
    deep = "\n".join(" " * n + "a:" for n in range(600))
    await read(web, {path: deep})
    assert time.monotonic() - start < 5
