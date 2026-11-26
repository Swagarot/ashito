# TripSync self-hosted (tripsync-aio): project context

## What this is

The self-hosted, Immich-style version of TripSync: one app image (frontend and
API) plus PostgreSQL, run with `docker compose`. Started 2026-11-26 from the
DevOps course project (separate repos `tripsync-backend`, `tripsync-frontend`,
`tripsync-devops`, now finished and to be archived). New work happens here.
Reason: Roye wants to use the app day to day without running the k3s cluster.

The code was copied from backend `393b70e` and frontend `1575dde` (git archive,
no history). The old history stays in those repos.

## Name

"TripSync" is taken by other products, so the app gets a **new name before
anything is pushed or published**; not chosen yet. Until then the working name
stays. Places to change when renaming: README, compose (`name:`, container
names, image tag), `frontend/vite.config.js` PWA manifest (name, short_name),
UI text in `frontend/src` (grep "TripSync"), `frontend/index.html` title, the
backend package name `tripsync` (optional; internal only), and this file.

## How it works (differences from the cluster version)

- `Dockerfile` (root): stage 1 builds the frontend; stage 2 is the Python
  image. Gunicorn runs `wsgi:app` = `tripsync/site.py`: WhiteNoise serves the
  build (gzip copies made at build time, `/assets/*` immutable, everything
  else `max-age=0`), unknown paths get index.html, `/api/*` goes to Flask with
  the prefix stripped (replaces nginx + Ingress). `/api/metrics` is blocked.
- `docker/entrypoint.sh`: starts as root, chowns `/data` to uid 10001 if
  needed, drops privileges with `setpriv`, generates `/data/secret_key` if
  `JWT_SECRET_KEY` is empty, runs `flask db upgrade` (retries), `exec "$@"`.
- Photos: `LocalStorage` in `storage.py`, selected by `PHOTOS_DIR` (image:
  `/data`, so files are `/data/photos/<id>/{full,thumb}.jpg`). S3 still works
  with `S3_BUCKET` when `PHOTOS_DIR` is unset.
- Client IP: `TRUSTED_PROXIES` (default 0, ProxyFix off) and
  `TRUST_CF_CONNECTING_IP` (default off). The cluster version trusted one hop
  and CF-Connecting-IP always; the tests set both on (conftest).
- Compose: `server` + `database` (postgres:18.6-alpine, TCP `pg_isready`
  health check), settings in `.env` (template `example.env`), data in
  `UPLOAD_LOCATION` and `DB_DATA_LOCATION` bind mounts.

Verified 2026-11-26 on Docker Desktop: build, first start on empty folders
(chown, key generated, all migrations, healthy), register / trip / photo
upload and signed photo read, SPA fallback, gzip, cache headers, restart keeps
data and key, gunicorn runs as uid 10001. Tests: backend 243 + flake8,
frontend 66 + lint.

## Rules

- Never commit secrets, tokens, keys, personal data or internal IPs.
- Don't push or create the GitHub repo until the new name is chosen.

## Plans

1. **Done:** single-image self-hosted app (this repo).
2. **AI trip-planning agent.** Asks the user questions (dates, budget,
   interests, pace), searches the web, proposes trip plans with options that
   can be saved into a trip. Pluggable model: local AI (e.g. an Ollama-style
   endpoint) or a hosted model; usable or extendable through MCP. Design not
   started.
3. Open ideas for the self-hosted version: a published image (registry +
   CI), a backup command or sidecar, the UI polish pass from the old repo.
