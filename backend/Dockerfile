# Multi-stage, so that the image production runs is not the image a developer
# runs. The single-stage version installed requirements-dev.txt -- pytest,
# ruff, mypy, the test fixtures -- into the image that would have been
# deployed, which is both a larger attack surface and a larger download for
# no benefit at runtime.
#
#   base        shared OS packages and the virtualenv layout
#   builder     wheels compiled here; the toolchain never reaches runtime
#   runtime     production: runtime deps only, non-root, read-only friendly
#   development adds the dev dependencies, for docker-compose.override.yml

# --- base --------------------------------------------------------------
FROM python:3.12-slim-bookworm AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    VIRTUAL_ENV=/opt/venv \
    PATH="/opt/venv/bin:$PATH"

WORKDIR /app

# libpq5 for psycopg, curl for the container healthcheck. Both are needed at
# runtime; the compiler is not, and is confined to the builder stage.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libpq5 curl \
 && rm -rf /var/lib/apt/lists/*

# --- builder -----------------------------------------------------------
FROM base AS builder

RUN apt-get update \
 && apt-get install -y --no-install-recommends build-essential libpq-dev \
 && rm -rf /var/lib/apt/lists/*

RUN python -m venv "$VIRTUAL_ENV"

COPY requirements.txt ./
RUN pip install -r requirements.txt

# --- runtime (production default) --------------------------------------
FROM base AS runtime

COPY --from=builder /opt/venv /opt/venv

# Created before the source is copied so the layer is cached, and owned by
# the account that writes to it.
RUN mkdir -p /var/lib/marketpulse/storage \
 && useradd --create-home --uid 10001 appuser \
 && chown -R appuser:appuser /var/lib/marketpulse/storage

COPY --chown=appuser:appuser . .

# Non-root. The API writes nothing outside the storage volume, which lets the
# compose file mount the rest of the filesystem read-only.
USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD curl -fsS http://localhost:8000/health || exit 1

# Workers and proxy settings come from the compose command, which knows the
# deployment. This default is the single-process one, correct for `docker run`.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

# --- development -------------------------------------------------------
# Test and lint tooling, and root, because the source tree is bind-mounted
# from the host and uid 10001 will not own it.
FROM runtime AS development

USER root
COPY requirements-dev.txt ./
RUN pip install -r requirements-dev.txt

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload"]
