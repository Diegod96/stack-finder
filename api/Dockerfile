# The API and the command line. Images are pinned by digest, packages by uv.lock.
FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv

FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2 AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY src src
RUN uv sync --locked --no-dev --no-editable

FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2
COPY --from=build /app/.venv /app/.venv
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1
# Which release this is, for the Worker to check. cloud/wrangler.jsonc gives it.
ARG STACK_FINDER_BUILD_ID=""
ENV STACK_FINDER_BUILD_ID=$STACK_FINDER_BUILD_ID
USER 10001:10001
EXPOSE 8000
CMD ["uvicorn", "stack_finder.app:app", "--host", "0.0.0.0", "--port", "8000"]
