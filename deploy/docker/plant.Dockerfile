# Image for the plant-side and ingestion services: controller, gateway, consumer, migration.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

COPY pyproject.toml README.md ./
COPY src ./src
COPY contracts ./contracts
COPY reference ./reference
RUN pip install --no-cache-dir ".[plant,cloud]" "psycopg[binary]>=3.2" \
 && useradd --create-home --uid 10001 sfm \
 && mkdir -p /data && chown sfm /data

USER sfm
VOLUME ["/data"]
