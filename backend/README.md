# Backend

Flask API for Ashito: accounts with per-device login sessions (JWT), trips →
days → stops, shared trips with roles, ideas, expenses (split and settled),
checklist, lodgings, photos, place search, routes, exchange rates and weather.
PostgreSQL through SQLAlchemy, schema changes as Alembic migrations, photos as
files in a folder (`PHOTOS_DIR`) or in S3-compatible storage (`S3_BUCKET`).
In the image it also serves the built frontend (see `ashito/site.py`).

## Layout

| Path | What |
|---|---|
| `app.py` | API-only entry point (`flask ...`, `python app.py` for development) |
| `wsgi.py` | The image's entry point (`gunicorn wsgi:app`): frontend + API under `/api` |
| `ashito/site.py` | Serves the frontend build (WhiteNoise, SPA fallback, cache headers) next to the API |
| `ashito/__init__.py` | `create_app()`: config, extensions, blueprints, JSON error handlers, metrics |
| `ashito/config.py` | Settings from environment variables (database, JWT key, limits, trusted proxies) |
| `ashito/models.py` | Tables: users, sessions, trips, members, days, stops, ideas, expenses, checklist, lodgings, photos (UUID ids, soft delete) |
| `ashito/access.py` | Who may do what with a trip: one place for every visibility (404) and role (403) check |
| `ashito/validation.py` | Request body validation (types, lengths, ranges, required fields) |
| `ashito/auth.py` | Register, login, sessions with token rotation and reuse detection, logout |
| `ashito/trips.py` | Trip / day / stop CRUD and reordering |
| `ashito/extras.py` | Ideas, expenses, checklist and lodgings (one generic CRUD) |
| `ashito/sharing.py` | Signed invite links, members, roles, leaving |
| `ashito/photos.py`, `storage.py` | Photo upload (resized, thumbnails), HMAC-signed photo URLs, folder or S3 storage, `flask storage-init` (Garage only) |
| `ashito/places.py` | Place search and details via OpenStreetMap services + Wikipedia, cached |
| `ashito/routes.py`, `transit.py` | Walk/bike/drive routes (OpenRouteService, key from `ORS_API_KEY`) and public transit (Transitous), cached |
| `ashito/travelinfo.py` | Exchange rates (ECB via Frankfurter) and weather (Open-Meteo), cached |
| `ashito/ai/` | AI providers behind one interface (`base.py`): Ollama native API, OpenAI-compatible, Anthropic (SDK), a fake for tests; `python -m ashito.ai.check` tries a tool call |
| `ashito/ai/agent.py`, `tools.py`, `api.py` | The trip-planning agent: background turns with every step saved, 12 tools limited to one trip, a question before deleting your items, undo from a change log |
| `ashito/health.py` | Liveness and readiness endpoints (the image's health check uses `/health/ready`) |
| `migrations/` | Alembic migrations (`flask db ...`) |
| `tests/` | pytest (299 tests); `test_isolation.py` proves users can't reach each other's data |

## API (paths as Flask sees them; the site serves them under `/api`)

Every endpoint except register, login and health needs `Authorization: Bearer
<token>`. Errors are JSON `{"error": "..."}` with a fitting status: 400
validation, 401 not logged in, 403 role too low, 404 not found (also for other
users' trips), 409 conflict, 413 too large, 429 rate limited.

```
Accounts
POST   /auth/register  /auth/login     {email, password} -> {access_token, user}
GET    /auth/me
POST   /auth/refresh                   new token for this device, old one stops working
POST   /auth/logout    /auth/logout-all

Trips, days, stops
GET    /trips                    POST /trips             {name, start_date?, end_date?, notes?, id?}
GET    /trips/<id>               PATCH / DELETE /trips/<id>     (GET includes everything in the trip)
POST   /trips/<id>/days          PUT /trips/<id>/days/order     {ids: [...]}
PATCH  /days/<id>                DELETE /days/<id>
POST   /days/<id>/stops          PUT /days/<id>/stops/order     {ids: [...]}
PATCH  /stops/<id>               DELETE /stops/<id>             (PATCH {day_id} moves a stop)

Ideas, expenses, checklist, lodgings   (<kind> = ideas | expenses | checklist | lodgings)
POST   /trips/<id>/<kind>        PATCH / DELETE /<kind>/<id>

Sharing
POST   /trips/<id>/invites       {role: editor|viewer} -> link token (owner)
POST   /trips/<id>/invites/reset every earlier link stops working (owner)
GET    /invites/<token>          POST /invites/<token>/accept
PATCH  /trips/<id>/members/<user>   {role}     DELETE /trips/<id>/members/<user>   (remove, or leave)

Photos
POST   /stops/<id>/photos        multipart field "file"; resized + thumbnail
GET    /photos/<id>/full|thumb?exp=&sig=      signed URL, works in <img src>
DELETE /photos/<id>

Places, routes, travel info
GET    /places/search?q=&lat=&lng=   place search (Photon / OpenStreetMap)
GET    /places/<N|W|R><osm id>       details: hours, website, photo, description
GET    /places/photo?url=            Wikimedia photo through the backend
POST   /routes  {mode: walk|bike|drive|transit, points: [[lat, lng], ...], date?}
GET    /rates?base=ILS           GET /weather?lat=&lng=

AI (when AI_PROVIDER is set; a session is only ever visible to the user who started it)
GET    /ai/status                {enabled, provider, model}
POST   /ai/sessions              {trip_id?}  (editor; no trip: the AI may create one)
GET    /ai/sessions?trip_id=     GET /ai/sessions/<id>?after=<seq>   (poll: new steps only)
POST   /ai/sessions/<id>/messages {text}  -> 202, the turn runs in the background
POST   /ai/sessions/<id>/confirm {approve}   POST /ai/sessions/<id>/cancel   POST /ai/sessions/<id>/undo

Health and metrics
GET    /health  /health/live  /health/ready  /metrics   (/metrics: not served by the site)   
```

## Local development

```sh
python -m venv .venv && .venv/Scripts/pip install -r requirements-dev.txt   # (bin/ on Linux/macOS)
.venv/Scripts/python -m pytest          # in-memory SQLite, nothing else needed
.venv/Scripts/flask --app app db upgrade && .venv/Scripts/python app.py      # SQLite file, port 5000
```

Full stack with Postgres: `docker compose up --build` at the repo root (see the
main README), then open http://localhost:8080.

## Changing the database schema

1. Edit `ashito/models.py`.
2. Against a database at the current schema: `flask db migrate -m "what changed"`.
3. Read the generated file in `migrations/versions/`, then commit it.

The image runs `flask db upgrade` on every start (docker/entrypoint.sh), before
the server starts. Migrations only go forward, so test them on a copy of real
data before releasing, and keep them additive where you can (new columns
nullable, drop old ones in a later release).
