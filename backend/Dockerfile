FROM python:3.12-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# libpq for psycopg, build-essential only while installing wheels that need it.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libpq5 curl \
 && rm -rf /var/lib/apt/lists/*

COPY requirements.txt requirements-dev.txt ./
RUN pip install -r requirements.txt -r requirements-dev.txt

# Storage dir for the local filesystem backend (S3 replaces this later).
RUN mkdir -p /var/lib/marketpulse/storage

COPY . .

# Non-root: the API never needs to write outside the storage volume.
RUN useradd --create-home --uid 10001 appuser \
 && chown -R appuser:appuser /app /var/lib/marketpulse/storage
USER appuser

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
