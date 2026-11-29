# One image with everything the app needs except the database:
# the built frontend, the Flask API, and the startup script.
# Build: docker compose build   (or: docker build -t ashito .)

# ---- Stage 1: build the frontend (plain HTML/CSS/JS in /src/dist) ----
# The frontend is plain files: build it on the build machine's own platform
# (fast) even when the image is for another one (arm64 under emulation).
FROM --platform=$BUILDPLATFORM node:24-alpine AS frontend
WORKDIR /src
# Dependencies first: this layer is only rebuilt when the lockfile changes.
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ .
# The version shown in the app's menu (the release workflow sets it).
ARG APP_VERSION=dev
RUN VITE_APP_VERSION="$APP_VERSION" npm run build

# ---- Stage 2: the server ----
FROM python:3.11-slim
WORKDIR /app

# Security fixes released since the base image was built (Debian packages,
# and the packaging tools the image ships with). Each image build gets the
# latest; an image scan (Trivy) of 0.0.1 found zlib, zstd and apt fixes here.
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir --upgrade pip setuptools wheel

# The app's own user; the startup script drops to it (see docker/entrypoint.sh).
RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin ashito

COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/ .
COPY --from=frontend /src/dist /app/static
# Gzip copies of the frontend files, served by WhiteNoise when the browser
# accepts them (the main JS file: ~375 kB -> ~120 kB).
RUN python -m whitenoise.compress --no-brotli /app/static
COPY docker/entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod +x /usr/local/bin/entrypoint.sh

ARG APP_VERSION=dev
ENV APP_VERSION=$APP_VERSION \
    FLASK_APP=app.py \
    STATIC_DIR=/app/static \
    DATA_DIR=/data \
    PHOTOS_DIR=/data \
    PYTHONUNBUFFERED=1

EXPOSE 8080
# "Ready" = the app answers and the database is reachable.
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/api/health/ready', timeout=4)"

ENTRYPOINT ["entrypoint.sh"]
# One worker on purpose: rate-limit counters and metrics live in process
# memory. Threads handle concurrent requests. No control socket: unused, and
# the container's files are read-only (compose: read_only).
CMD ["gunicorn", "--bind", "0.0.0.0:8080", "--workers", "1", "--threads", "4", "--no-control-socket", "--access-logfile", "-", "wsgi:app"]
