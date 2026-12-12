# Ashito: project context

## What this is

Ashito (formerly TripSync) is a self-hosted, Immich-style trip planner: one app image (frontend and
API) plus PostgreSQL, run with `docker compose`. Started 2026-11-26 from the
DevOps course project (separate repos `tripsync-backend`, `tripsync-frontend`,
`tripsync-devops`, now finished and to be archived). New work happens here.
Reason: Roye wants to use the app day to day without running the k3s cluster.

The code was copied from backend `393b70e` and frontend `1575dde` (git archive,
no history). The old history stays in those repos.

## Name

**Ashito**, chosen 2026-11-27: a shorter take on *ashiato* (足跡, "footprints").
"TripSync" was taken, and so were Roamstead (a campground company with a
travel app) and TripScribe (an AI travel-journal app). Ashito checked clean
on 2026-11-27: no app on either store, only empty personal GitHub repos,
ashito.app and ashito.dev not in DNS (ashito.com is registered by someone).
Everything was renamed, including the backend package (`backend/ashito`),
browser storage keys (`ashito.*`) and the DB user/name defaults. The folder
is `ashito`. Public repo: https://github.com/Swagarot/ashito (AGPL-3.0,
published 2026-11-27). Commits use the GitHub noreply address (set in this
repo's git config); never the personal email.

## How it works (differences from the cluster version)

- `Dockerfile` (root): stage 1 builds the frontend; stage 2 is the Python
  image. Gunicorn runs `wsgi:app` = `ashito/site.py`: WhiteNoise serves the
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
- Compose: `server` + `database` (`ashito-postgres` since 0.0.2: the
  official postgres:18.6-alpine plus `apk upgrade`; TCP `pg_isready`
  health check) + `backup`, settings in `.env` (template `example.env`). Data:
  `DATA_LOCATION` (added 2026-11-29 for Roye's move to an LXC) holds
  `library/`, `postgres/` and `backups/`; `UPLOAD_LOCATION` /
  `DB_DATA_LOCATION` override their part (nested compose defaults); none set
  = the old `./library` and `./postgres`. backup.sh reads DATA_LOCATION from
  the environment or `.env` for its default folder.
- Security (2026-11-29, before hosting on the LXC): `ALLOW_REGISTRATION`
  (default off: the first account, then only sign-up with a valid trip
  invite token, `GET /auth/signup` tells the login page); the entrypoint
  refuses `POSTGRES_PASSWORD=change-me`; compose has `no-new-privileges` on
  all three, `cap_drop: ALL` + CHOWN/SETUID/SETGID and `read_only` (tmpfs
  `/tmp`) on server and backup; gunicorn `--no-control-socket` (it wanted
  `$HOME/.gunicorn`); the backup runs via `su-exec` as the backups folder's
  owner (root-owned folder: `postgres`, uid 70), so host users own their
  dumps; `BIND_ADDRESS` optional.
- Versions: tags `v0.0.1`... build images tagged `0.0.1` and `0.0`;
  `APP_VERSION` (build arg from the workflow: `0.0.1` or `main-<sha7>`) shows
  in the app menu and `/api/health`. The AI panel's "Follow on map" toggle
  (localStorage `ashito.ai.follow`) turns AiCamera off.
- AI checks (2026-11-29, after gemma4:12b said "Tokyo Dec 12-14" but left
  day 1 empty, and loops ended the turn): steps with role `check` are user
  messages to the model (current trip + the user's last request) and an
  activity line in the chat. `runaway()` now nudges (`NUDGES` = 2 per user
  message) before stopping; `check_plan()` runs once when the model ends a
  turn that changed the trip, listing `plan_gaps()` (days without stops,
  nights without a stay). `AI_PLAN_CHECK` is off in conftest (scripted
  replies), on in test_agent_checks.py.
- 0.0.1 pass (2026-11-29): AI name searches ("Meiji Jingu") use Nominatim
  `/search` (importance-ranked, viewbox around the point, 1/s lock), Photon
  as fallback; only all-generic queries (`is_kind`, "cheap ramen") keep the
  1.5/5 km Photon box; bus stops/boards/entrances listed last
  (`demote_minor`). Photon had ranked a stadium first and labeled the shrine
  "Assembly point"; its 1.5 km box gave a namesake shrine in Taito.
  Security: CSP + nosniff/X-Frame/Referrer/Permissions headers in site.py
  (`script-src 'self'`; MapLibre needs connect-src tiles.openfreemap.org and
  worker-src blob:), Pillow 13.0.0 (42 CVEs in 12.3), uploads only
  JPEG/PNG/WEBP/GIF, Dockerfile apt upgrade + pip/setuptools/wheel, backup
  image `apk upgrade` + su-exec instead of gosu (Trivy: server debian 0,
  backup 0; Trivy's "setuptools 70.3.0" is stale metadata, installed 84.2).
  (The database then still ran the plain postgres:18.6-alpine; replaced by
  `ashito-postgres` in 0.0.2.) Efficiency: JPEG draft
  decode (48 MP upload 0.58 -> 0.24 s), thumb from the resized copy,
  history loaded once per agent step, index.html cached by mtime.
- 0.0.2 work (2026-12-07, after Roye's Krakow test: 9 days, one stop each):
  prompt says a full day is 3-5 stops (morning, midday + lunch, afternoon,
  evening), `plan_gaps()` also flags middle days under `FULL_DAY_STOPS` (3;
  first/last day may be short), tool `add_stops` (a day's stops in one
  call, max 8, bad ones reported, `refs` for the map glow).
  Itinerary `TravelBar`: transport for all days at once; "Lines"
  Off / Straight (default) / Routes, per device (`ashito.routeLines`,
  settings.js): /routes is only called on "Routes"; otherwise
  `estimateTravel()` (geo.js: straight line x1.3 at a city speed).
  Server: `backend/gunicorn.conf.py` (`WEB_THREADS`, default 8), Brotli
  copies, session `waiting` when all `AI_MAX_JOBS` workers are busy.
  Auth: 10 failed logins per account per 15 min (in memory, any IP),
  `POST /auth/password` (other sessions revoked), `/auth/forgot` +
  `/auth/reset` (itsdangerous token with a hash of the password hash, 1 h,
  one use; needs SMTP_* and PUBLIC_URL, `mail.py`), `ashito set-password`.
  Images: `docker/postgres.Dockerfile` -> `ashito-postgres` (official image
  + `apk upgrade`, su-exec as gosu; Trivy needs the old gosu removed in its
  own layer), workflow rebuilds main and the newest tag every Monday with
  no cache. Roye hosts behind a Cloudflare Tunnel
  (`TRUST_CF_CONNECTING_IP=true`). Not done by choice: per-user AI caps.
- Model picker (2026-12-07, Roye's ask before 0.0.2): `Provider.models()` /
  `with_model()` (Ollama: `/api/tags`, only models with the `tools`
  capability), `GET /ai/models` (60 s cache, `AI_MODELS` allow-list),
  `model` on `POST /ai/sessions`, `PATCH /ai/sessions/<id>` (adds a
  "Switched to" notice), `provider_for(session)` in the agent (a model no
  longer offered falls back to AI_MODEL). UI: a select beside Send, only
  when there are 2+ models; last pick in localStorage `ashito.ai.model`.
  Found while testing: `docker compose exec` runs as root without
  DAC_OVERRIDE, so it can't read `/data/secret_key`; `docker/ashito`
  (in the image) drops to uid 10001 and runs flask:
  `docker compose exec server ashito set-password <email>`; config.py
  reads the key file when JWT_SECRET_KEY is empty.
- `scripts/update.sh [version|--check]` (2026-12-07): for a no-clone
  server. Downloads the tag's (or main's) docker-compose.yml (old: `.bak`)
  and example.env, sets ASHITO_VERSION when a version is given (`.env.bak`),
  lists example.env settings `.env` doesn't mention, then pull + up. Never
  edits other settings. `ASHITO_SOURCE` overrides the download base (tests).
- Saved routes (2026-12-07, Roye: "might as well store it"): table
  `saved_routes` (migration d8a4c1e6f3b2; key = sha256 of mode + rounded
  points, result JSON, created_at). routes.py: the database, then
  OpenRouteService (the in-memory cache was removed at Roye's suggestion: a
  read by key measured 0.8 ms); kept 30 days (`KEEP`), old rows
  deleted on each save; a failed save never loses the answer. Shared by all
  users on purpose. Transit stays memory-only (12 h, timetables). Size
  measured on Postgres with stand-in routes: ~2.5 kB stored for a city day
  (300 points), ~22 kB for 3000 points. Not tested against real ORS here
  (this PC has no ORS_API_KEY).
- Think switch + route loading (2026-12-07, after Roye found the AI slow
  on qwen3.8:27b): Ollama `"think": false` (only ever sent as false),
  `Provider.with_think()`, `AI_THINK` (default true), `ai_sessions.think`
  (nullable = server default; migration e1b7d4a9c5f6), `think` on POST /
  PATCH sessions, `thinking` per model and `think` in `/ai/models`. UI: a
  "Think" checkbox beside the model list for thinking models, remembered in
  localStorage `ashito.ai.think`. Measured on qwen3.8:27b: one prompt 15.8 s
  vs 4.9 s; a 3-stop day through the app in 31 s with thinking off.
  Routes: the trip and print pages load 3 days at once (`loadRoutes`).
  Transit stays ONE request at a time app-wide (`_upstream` lock):
  Transitous answered alone in 0.2-0.6 s but 2-4 at once took 2-6 s each
  and timed out. A day with an unanswered ride is `incomplete` and not
  stored on the device. Not tested: 3 ORS requests at once (no key here).
- Progress while the AI works (2026-12-12, Roye asked for a rough
  estimate): `aiProgress()` in ai/chat.js, shown under "Working": time
  since the request, "N of M days have stops" + a bar (only when the trip
  had empty days when asked; counted at the first poll of the turn), and a
  guess from the pace so far ("about N min left", "finishing up"). No true
  ETA: the model decides its steps as it goes. Live (qwen3.8:27b, think
  off, 3 empty days): 2:44 searching, then all days in 5 s, then ~3 min
  more "finishing up" (checks, notes, answer); so the guess jumps when a
  model researches first and writes in a burst.
- New-user pass (2026-12-12, Roye: the itinerary on the left isn't obvious,
  maps links open coordinates, the PDF map is blank):
  - After an AI request that added days/stops/stays (`plannedLastTurn`),
    the drawer opens on the itinerary on wide screens; the chat shows "The
    full plan is in your itinerary" + "Show the itinerary" (on phones it
    swaps the chat's sheet for the itinerary's).
  - Tips (`components/Tip.jsx`, settings.js `useTips`): one at a time under
    the search bar ("menu", then "search"), "Got it" each; menu "Show tips"
    turns them off, or on again with all shown again. localStorage
    `ashito.tips`, `ashito.tips.seen`.
  - Google Maps (`export.js`): `placeQuery()` = "name, address" when there
    is an address, else coordinates; the AI's "(choose a hotel)" stays keep
    coordinates. One place without an address: `/maps/search/<name>/@lat,
    lng,17z` (undocumented but long-standing).
  - The printed map was only the SVG sketch on a pale box (lines and pins,
    no streets), which read as blank. `trip/mapImage.js` draws the area
    with MapLibre in a hidden box (light "liberty" style, pixelRatio 2,
    `canvasContextAttributes.preserveDrawingBuffer`), JPEG data URL behind
    the sketch; `sketchMap()` returns `bounds` (box corners, same Mercator)
    so they line up. Print waits for it ("Drawing the map…"), the keepsake
    embeds it, credit line under the map. Falls back to the sketch without
    WebGL or after 20 s. Label helpers moved to `components/mapLabels.js`.
  Checked in headless Chrome: both tips, drawer opening after a real
  planning run, the PDF with streets under aligned pins. Not checked on a
  phone-sized screen.
- UI languages (2026-12-12, Roye asked for Hebrew + main languages): the
  app's texts in en/he/es/fr/de/it/ja/zh/ko, the same list as the map's
  name language; one setting ("Language", in the menu and on the login
  page). `src/i18n.js`: `t("English text", {vars})` with English as the key,
  `tn(n, one, other)`, `tk()` marks texts kept in tables (translated where
  shown); `src/locales/<lang>.json`, only the chosen one downloaded (before
  the first paint); `<html lang dir>` set, Hebrew is right to left (Leaflet
  kept left to right inside the map). A language change re-mounts the app
  (`key` in App.jsx). Dates and money use the language. `npm run
  i18n:check` lists texts a language file lacks (exit 1); i18n.test.js
  checks placeholders. Translations are mine (Claude), not reviewed yet,
  Hebrew included. Still English: texts made by the server (API errors, the AI's
  activity lines like "Added the stay…", "Checked the plan…").
  Found while testing Hebrew: since the 0.0.1 CSP, MapLibre's right-to-left
  plugin failed (its worker runs the plugin with eval()), so Hebrew/Arabic
  map labels were drawn reversed. Fix: `WORKER_CSP` ('unsafe-eval'
  'wasm-unsafe-eval') only for `/assets/maplibre-gl-worker-*.js`; pages keep
  `script-src 'self'`.
  Same pass: react-router 8.4.0 -> 8.5.4 (advisories are SSR-only, not
  used here; production deps audit clean; dev-only glob/minimatch left,
  need breaking upgrades); transit rides wait at most `QUEUE_WAIT` 15 s for
  the app-wide lock and a day stops after `DAY_BUDGET` 30 s (rest
  incomplete), so slow Transitous can't hold all request threads; the AI
  chat's clock is its own component and polls with nothing new keep the
  same step list (no re-render / re-parse every second).
- Backups: the `backup` service (`ashito-backup`, built from
  postgres:18.6-alpine so pg_dump matches; `docker/db-backup.sh`) dumps the DB daily at `BACKUP_TIME`, keeps
  `BACKUP_KEEP`, into `DATA_LOCATION/backups/ashito-db-*.dump`, and makes
  one on start if the newest is over a day old. DB only (photos: disk/LXC
  backups or `scripts/backup.sh`). `restore.sh` takes either file (a
  `.dump` restores the DB only). Tested 2026-11-29: startup dump, manual
  `db-backup now`, keep/prune, the scheduled run, db-only restore.

Verified 2026-11-26 on Docker Desktop: build, first start on empty folders
(chown, key generated, all migrations, healthy), register / trip / photo
upload and signed photo read, SPA fallback, gzip, cache headers, restart keeps
data and key, gunicorn runs as uid 10001. Tests: backend 243 + flake8,
frontend 66 + lint. Re-verified the same way after the rename on 2026-11-27
(DB user and name `ashito`, `/api/metrics` 404).

Tests as of 0.0.4 (2026-12-07): backend 362 + flake8, frontend 80 + lint.
This PC's `.env` has the Ollama server but no ORS_API_KEY, so real road
routes can't be tested here (transit can: Transitous needs no key).

## Releases

Tags build the images (`.github/workflows/images.yml`); all three GHCR
packages are public (checked with an anonymous pull each release). Roye's
LXC runs a pinned version and updates with `bash scripts/update.sh <version>`.

- **0.0.1** (2026-11-29): first published version. Hardening for hosting,
  versions in the app, AI checks and nudges, Nominatim for named searches,
  security headers.
- **0.0.2** (2026-12-07): fuller days (`add_stops`, plan check), TravelBar
  and line modes, passwords (change / forgot / reset / `ashito
  set-password`), `ashito-postgres`, weekly rebuilds, the Ollama model
  picker, `scripts/update.sh`.
- **0.0.3** (2026-12-07): routes saved in the database; `update.sh` works
  when started with `sh`.
- **0.0.4** (2026-12-07): Think switch, three days' routes at once, transit
  one at a time app-wide, incomplete transit days retried.
- **0.0.5** (2026-12-12): AI progress line, new-user pass (itinerary hint,
  tips, place links, real map in the PDF), 9 UI languages, Hebrew map
  labels fixed, transit time limits, react-router 8.5.4, What's new page.
- **0.0.6** (2026-12-12): trip cards: a portrait cover photo no longer
  covers the name (the cover's grid row is fixed at 150 px).
- **0.0.7** (2026-12-12): Hebrew: the header menu opened off screen
  (`.menu-popover` now uses `inset-inline-end`).
- **0.0.8** (2026-12-12): new logo (E1, see Plans 3) and the Colour setting
  (teal default, red optional).
- **0.0.9** (2026-12-12): behind https (Roye's Cloudflare domain) the
  trip cards' OSM tiles and Wikimedia photos were blank: the service worker
  (only active on https/localhost, not on http://<tailscale-ip>) fetches them
  itself for its offline cache, and CSP connect-src didn't list those hosts
  (a bug since 0.0.1). connect-src now has tile.openstreetmap.org and
  *.wikimedia.org. A server-only CSP change needs a frontend change too, or
  browsers keep the old service worker with the old policy (sw.js unchanged).
- **0.0.10** (2026-12-12): transit days saved in `saved_routes` too, 7 days
  (`TRANSIT_KEEP`), key = points + travel_date + lang; incomplete days not
  saved (measured: 1.0 s first, 0.011 s after a restart). Itinerary note:
  travel times are estimates, check Google Maps on the day (Roye: people
  will use Google Maps for real). Reminder: the browser's own route copy is
  per address, so a new domain starts empty (then served from the DB).
- **0.1.0** (2026-12-12, first minor version; was going to be 0.0.11): behind Cloudflare Access the installed service
  worker served pages from its copy, so Access's login never showed and API
  calls (redirected to the login) failed. Pages are now NetworkFirst (copy /
  index.html only on failure), needing `navigateFallback: null`,
  `directoryIndex: null` (else "/" is served from the precache) and
  `cacheableResponse: [200]` (Workbox's default stores opaque answers; the
  redirect failed to store and it fell back to the copy). api.js and photo
  uploads use `redirect: "manual"`; an opaqueredirect = sign-in proxy:
  `signInAgain()` reloads once per 30 s (queued photos wait). Tested with a
  stand-in proxy on :8090 (scratchpad fake-access.mjs): login shows on open
  and when it runs out mid-use; offline still opens.

Patch notes: `frontend/src/releases.js` feeds the in-app "What's new" page
(menu link, dot until the newest is seen: localStorage `ashito.seenRelease`).
Add an entry, written for users, with every version tag. English only.

Open: SMTP was only tested with a stand-in server (not real Gmail);
"Waiting for another chat" not tried with 3 chats at once; gemma4:12b not
re-run since 0.0.2; two old `ui-...@example.com` test accounts are still
in the local DB (Roye hasn't said to delete them); a free hosted model
(OpenRouter `:free`, 50 requests/day, 1,000 after a one-time $10) was
discussed but not set up, and offering local + hosted models in one list
would need a second provider.

## Rules

- Never commit secrets, tokens, keys, personal data or internal IPs.
- Ask before pushing; the repo is public.

## Plans

1. **Done:** single-image self-hosted app (this repo), renamed to Ashito.
2. **AI trip-planning agent** (agreed 2026-11-27; steps 1-3 built and in
   use, web search and MCP still to do; the notes below are the history):
   - `backend/ashito/ai/`: one provider interface with three adapters, all
     configured in `.env` (feature off when unset): **Ollama** native API
     (Roye runs an Ollama server; set `num_ctx`, because the default context
     is small and silently drops older messages), **OpenAI-compatible** (LM
     Studio, vLLM, OpenRouter...), **Anthropic**. A fake provider for tests.
   - Tools wrap the existing modules (places, weather, rates, transit); keep
     the list small for local models.
   - **The AI writes directly into the trip**, live, to feel like magic.
     Guardrails: a session is tied to one trip (or creates a new one) and
     can't touch others, sharing, members or account; snapshot at session
     start plus one-click undo; asks before deleting the user's items;
     AI-made items are marked; writes go through the normal code so
     `SyncColumns` update.
   - Runs as a background job with steps saved in the DB (gunicorn has 1
     worker, 4 threads then, 8 since 0.0.2; a long request would block the
     app).
   - **Step 1 done (2026-11-27):** `backend/ashito/ai/`: `base.py` (Message,
     ToolCall, Tool, Reply, Provider, ProviderError; messages round-trip
     through JSON), `ollama.py` (native, `num_ctx`, flags a full context),
     `openai_compat.py`, `anthropic_provider.py` (official SDK 2.14, default
     `claude-opus-5-5`, adaptive thinking, `AI_EFFORT`, server-side
     fallbacks on the models that take them, auto prompt caching), `fake.py`.
     An assistant `Message.raw` holds the provider's own reply, sent back
     unchanged to that provider (Anthropic needs its thinking blocks back as
     they were); others rebuild from the plain fields. Bad AI_* config turns
     AI off with a log line, never stops the app. `GET /ai/status`;
     `python -m ashito.ai.check` (needs no DB or key) tests a real tool
     call. Tested against a fake Ollama through `host.docker.internal`; not
     yet against Roye's real Ollama server.
   - **Step 2 done (2026-11-27), backend only:** `ai/agent.py` (turn loop,
     max 30 model calls, retries, cancel, thread pool `AI_MAX_JOBS`,
     `AI_RUN_INLINE` in tests), `ai/tools.py` (12 tools: get_trip,
     search_places, get_weather, create_trip, update_trip, add/update_day,
     add/update_stop, add_idea, add_checklist_item, delete_item), `ai/api.py`
     (sessions, messages, confirm, cancel, undo; poll with `?after=seq`).
     Tables `ai_sessions`, `ai_steps`, `ai_changes` (migration b3e8f1a6c2d4)
     and `ai_session_id` on trips/days/stops/trip children. Decisions: undo
     uses a per-row change log (before-state) instead of a whole-trip
     snapshot, so it only reverts the AI's writes and skips rows someone
     changed afterwards; refs are 8 hex chars of the id, days are numbers;
     the trip's current state goes in front of each user message (append-
     only history, good for caching). Tested live with qwen3.5:35b: planned
     a day (parallel searches, real coords, photos), rewrote a stop,
     confirmed a delete, undo on Postgres.
   - **Step 3 started (2026-11-27): chat UI on the trips page** for planning
     a new trip from scratch (`frontend/src/ai/`: `AiChat.jsx` lazy-loaded,
     `chat.js` step → chat items + a tiny Markdown subset rendered as React
     elements, never HTML, `session.js` status hook + remembered session in
     localStorage `ashito.ai.newTripSession`). Polls every 1.5 s while
     running, refreshes the trip list when a step changed a trip; Yes/No for
     confirmations, Stop, Undo, "Open the trip". Checked in headless Chrome
     against qwen3.5:35b: a Lisbon weekend in ~65-90 s, no console errors.
     Then (same day) the trip page's "AI" drawer tab (same component with
     `tripId`, one remembered chat per trip, reloads the trip when the AI
     changes it, hidden for viewers) and an "AI" badge on AI-made stops.
     search_places takes lat/lng: results only within ~1.5 km (else ~5 km,
     Photon `bbox`), sorted with km_away. Photon's lat/lon bias alone was too
     weak ("lunch near Kinkaku-ji": 7-11 searches, 2.5 km away; with the box:
     1 search, 600 m, whole turn 24 s).
     Vitest only runs from PowerShell here (Git Bash's path makes it load
     itself twice: "Cannot read properties of undefined (reading 'config')").
   - Then: the trip page's chat is a side panel (opposite the drawer, open by
     default on desktop, a bottom sheet + "AI" button on phones, stays
     mounted when hidden so the AI keeps going). A new-trip chat hands its
     session to the trip it created and navigates there (the prompt says
     create the trip first: ~9 s to the map). Ghost indicators on the map
     (`aiActivity` in ai/chat.js): a pulsing cursor with what it's doing,
     dashed pins for its last search, a glow on rows it just wrote; the map
     glides to the cursor when it's off screen. Tool steps expose `call_id`
     and `data` (search places, written ref) for this.
   - Then: long trips. Per-turn cap is a last resort (`AI_MAX_STEPS` 80);
     `runaway()` stops repeats (same call 3x, get_trip 5x) and 6 errors in a
     row. **Planning notes** (Roye's idea, a per-trip "trip.md"): stored as
     `trips.ai_notes` (Markdown, migration c5f2a9d7e1b8) instead of files, so
     access rules, backups and undo apply. `save_notes` tool; the notes are
     part of the trip overview the model gets with every message, so a new
     chat continues seamlessly. For non-Anthropic providers `shorten()` cuts
     old tool results / old trip states and `fit()` drops the oldest steps
     once over ~60% of AI_NUM_CTX (newest message gets the CURRENT trip +
     notes). Anthropic history stays append-only. The panel shows the notes
     ("What the AI keeps in mind"). Map: FitTo pauses while the AI works;
     AiCamera frames cursor + ghosts in the visible area (max zoom 14, hands
     off 8 s after the user moves the map). Live: 5 days in Tokyo in one
     turn (228 s, 15 stops, notes saved); a new chat resumed from the notes.
   - Zoom fix after Roye's report (world view, "Thinking" over Israel,
     ghost pins in the US from a "Jerusalem" search): ghosts only within
     50 km of where the AI works, an unanchored search follows the result
     nearest the trip, the cursor starts at the trip's destination, and the
     camera also zooms IN when the map is 3+ levels further out than the
     work needs (single point framed at city level, +-0.04 deg). Prompt:
     don't ask for exact dates, rough time is enough, decide when told to
     (qwen kept asking for exact dates).
   - Stays: `add_stay` / `update_stay` tools (a general area per base city,
     "X: central area (choose a hotel)", bookends on, overlap warning); the
     prompt has the AI decide bases and stays first. AI badge on stays.
     Context budget fixed: Ollama's num_ctx also holds the thinking and the
     answer, so history gets 50% of it minus the measured system+tools size
     (25% on a retry); a reply cut off by a full context is retried once with
     the tight budget. Live: 6 days Israel, 3 bases... finished in 280 s.
   - Order: foundation and adapters → agent loop and tools → chat UI →
     web search (optional SearXNG container, `fetch_page` with SSRF
     protection) → MCP server (per-user API tokens) → later: clickable
     interview options if needed, MCP client.
3. **Design:** logo chosen 2026-12-12 on the canvas
   https://claude.ai/artifact/3mTYLKcCohvJMP6TaLndQq (Roye picked E1: two
   running shoe prints + speed lines in the accent rounded square; bare feet
   read worse than shoe prints). `components/Logo.jsx` (`LogoMark`,
   `Wordmark`), `public/favicon.svg` / `icon.svg`, PNG icons rendered from
   them (teal; maskable one with the drawing at 78%). Wordmark: Kanit Black
   Italic, bundled (`src/assets/fonts`, Latin only, OFL text beside it), no
   Google Fonts request (CSP stays 'self'). Colour setting (menu): teal
   default, red optional (`data-accent="red"`, light #d93a26, dark/dim
   #ff5a43; localStorage `ashito.accent`; theme-color meta and mini maps
   follow). Still to do from the original idea: speed-line touches elsewhere.
   Clean and useful first, plain labels. A hint of 90s Japanese
   street-racing style (bold italic type, speed lines, one strong accent
   color), inspired by the genre, never copying a specific anime's logo or
   art. UI pass after the AI basics.
4. **Done (2026-11-27):** `scripts/backup.sh` / `restore.sh` (one tar:
   `pg_dump -Fc`, the `/data` folder, `info.txt` with the migration
   revision; `--keep N`; restore asks, takes a safety backup first, then
   `dropdb`/`createdb` + `pg_restore` and a one-off container for `/data`).
   Tested round trip, retention, cancel, bad file; shellcheck clean.
5. **Done: published images** (first pushed 2026-11-29, see Releases):
   `.github/workflows/images.yml` builds `ghcr.io/swagarot/ashito-server`,
   `ashito-postgres` and `ashito-backup` (amd64 + arm64; frontend stage on $BUILDPLATFORM)
   on pushes to main (`latest`, `sha-*`) and `v*` tags (semver). Compose
   pulls them (`ASHITO_VERSION`, default latest) and reads `.env` with
   `env_file`, keeping only the DB wiring, volumes and port; in the repo
   `docker-compose.override.yml` (auto-loaded) adds `build:`. A server needs
   only docker-compose.yml + .env (tested from an empty folder). New GHCR
   packages have come out public so far (`ashito-postgres` did, unasked).
