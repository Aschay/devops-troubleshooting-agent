
# syntax=docker/dockerfile:1

# Set UV_VERSION to the version used by your development environment.
ARG PYTHON_VERSION=3.12
ARG UV_VERSION=0.11.32

FROM ghcr.io/astral-sh/uv:${UV_VERSION} AS uv


# --------------------------------------------------
# Builder
# --------------------------------------------------
FROM python:${PYTHON_VERSION}-slim-bookworm AS builder

COPY --from=uv /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=0 \
    UV_NO_PROGRESS=1

WORKDIR /app

# Install locked production dependencies only.
# The project itself is intentionally excluded from this layer.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    uv sync --locked --no-dev --no-install-project

# Copy project metadata and source.
COPY pyproject.toml uv.lock README.md ./
COPY src/ ./src/

# Install the application as a non-editable package.
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-editable


# --------------------------------------------------
# Runtime
# --------------------------------------------------
FROM python:${PYTHON_VERSION}-slim-bookworm AS runtime

# Runtime libraries for HTTPS and native OpenMP dependencies.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        libgomp1 \
    && rm -rf /var/lib/apt/lists/*

# Dedicated non-root user.
RUN groupadd --system --gid 10001 app \
    && useradd --system \
        --uid 10001 \
        --gid 10001 \
        --no-create-home \
        --home-dir /tmp \
        --shell /usr/sbin/nologin \
        app

WORKDIR /app

# Copy installed environment and migration files.
COPY --from=builder --chown=10001:10001 /app/.venv /app/.venv
COPY --chown=10001:10001 alembic.ini ./
COPY --chown=10001:10001 alembic ./alembic

ENV PATH="/app/.venv/bin:${PATH}" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    HOME=/tmp \
    ENVIRONMENT=production \
    DEBUG=false \
    RELOAD=false

USER 10001:10001

EXPOSE 8888

STOPSIGNAL SIGTERM

# Run Uvicorn directly, with one worker.
CMD ["uvicorn", "devops_agent.main:app", "--host", "0.0.0.0", "--port", "8888", "--workers", "1"]
