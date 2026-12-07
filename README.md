# Ashito

A map-first trip planner you host yourself: plan trips day by day, keep ideas,
expenses (split between travellers), a checklist, lodgings and photos, and
share a trip with others. It's an installable web app (PWA) that keeps working
offline and syncs when you're back online.

Everything runs as two containers: the app server (frontend + API in one
image) and PostgreSQL.

## Install

Needs Docker with the Compose plugin. No need to clone the repo: the images
are published on GitHub's registry, so two files are enough.

```sh
mkdir ashito && cd ashito
curl -LO https://raw.githubusercontent.com/Swagarot/ashito/main/docker-compose.yml
curl -L -o .env https://raw.githubusercontent.com/Swagarot/ashito/main/example.env
nano .env                  # set DB_PASSWORD (any long random string) and DATA_LOCATION
docker compose up -d
```

Open http://localhost:8080 and create the first account: that's you. After
it, sign-up is closed: others get an account through a trip invite link you
send them (or set `ALLOW_REGISTRATION=true`). Every setting is in `.env` (see
the comments there); `docker-compose.yml` doesn't need editing.

The update, backup and restore scripts (below) are optional. To use them, put
them in a `scripts` folder next to `docker-compose.yml`:

```sh
mkdir scripts && cd scripts
curl -LO https://raw.githubusercontent.com/Swagarot/ashito/main/scripts/backup.sh
curl -LO https://raw.githubusercontent.com/Swagarot/ashito/main/scripts/restore.sh
curl -LO https://raw.githubusercontent.com/Swagarot/ashito/main/scripts/update.sh
chmod +x *.sh && cd ..
```

What you get:

| Container | What it does |
|---|---|
| `ashito_server` | Serves the app and the API on port 8080, runs database migrations on start |
| `ashito_postgres` | PostgreSQL 18 (the official image plus current security fixes); data in `DATA_LOCATION/postgres` |
| `ashito_backup` | Dumps the database every night into `DATA_LOCATION/backups` |

## Data and backups

All data lives in one folder, `DATA_LOCATION` in `.env` (`./data` in
`example.env`). Point it at an absolute path to keep data apart from the app,
e.g. `/srv/ashito` or a mounted disk:

| Under `DATA_LOCATION` | Holds |
|---|---|
| `library/` | Photos (`photos/<id>/full.jpg`, `thumb.jpg`) and the generated `secret_key` |
| `postgres/` | The database files (keep them on a local disk, not a network share) |
| `backups/` | What `scripts/backup.sh` writes |

To put photos or the database somewhere else, set `UPLOAD_LOCATION` or
`DB_DATA_LOCATION`; each overrides its part. With none of the three set, data
goes to `./library` and `./postgres` (how older installs were set up).

Moving existing data: stop the app (`docker compose down`), move `library/`
and `postgres/` into the new folder, set `DATA_LOCATION`, start again.

### Backups

**Automatic:** the `ashito_backup` container dumps the database every day at
`BACKUP_TIME` (default 03:00, in `TZ`) and keeps the newest `BACKUP_KEEP`
(default 14) as `DATA_LOCATION/backups/ashito-db-<time>.dump`. When it starts
and the newest dump is more than a day old, it makes one right away. The dumps
belong to the owner of the `backups` folder (create it yourself to own them;
if Docker creates it, it's given to the container's `postgres` user, uid 70).
One now:

```sh
docker compose exec backup db-backup now
```

These hold the database only. Photos never change once uploaded, so copying
them every night would only fill the disk: back up `DATA_LOCATION/library`
with your usual disk or LXC/VM backups, or take a full backup:

**Full backup** (database, photos and secret key in one file):

```sh
scripts/backup.sh                     # writes DATA_LOCATION/backups/ashito-backup-<UTC time>.tar
scripts/backup.sh /mnt/nas/ashito --keep 14   # another folder, keep the newest 14
```

One file holds everything: a database dump, the upload folder (photos and
`secret_key`), and an `info.txt`. It's safe to run while the app is in use.
On Windows, run the scripts in Git Bash.

To back up every night at 3:00, add a cron job (`crontab -e`):

```sh
0 3 * * * /path/to/ashito/scripts/backup.sh /path/to/backups --keep 14 >/dev/null
```

Keep a copy somewhere other than this machine.

### Restore

```sh
scripts/restore.sh backups/ashito-backup-20261127-030000.tar   # everything
scripts/restore.sh backups/ashito-db-20261129-030000.dump      # the database only; photos stay
```

This replaces all current data with the backup. It asks first, and saves the
current state into `backups/` before changing anything. A backup from an
older version is fine: the server upgrades the database when it starts. To
move to a new machine, install Ashito there, `docker compose up -d`, then
restore.

Don't copy the raw `postgres` folder while the database is running.

## Settings

All in `.env` (see `example.env` for every option):

- `PORT`: the port the app is served on (default 8080).
- `BIND_ADDRESS`: only listen on this address, e.g. `127.0.0.1` when a reverse
  proxy on the same machine is the only way in. Unset: all addresses.
- `ALLOW_REGISTRATION`: `true` lets anyone who reaches the site create an
  account. Default: only the first account, then trip invite links.
- `ORS_API_KEY`: real routes and travel times between stops
  ([openrouteservice.org](https://openrouteservice.org), free). Without it,
  stops are joined by straight lines.
- `JWT_SECRET_KEY`: signs logins and photo links. Left empty, one is
  generated on first start and kept in `UPLOAD_LOCATION/secret_key`.
- `TRUSTED_PROXIES`: set to `1` when a reverse proxy (Caddy, nginx, Traefik)
  is in front, so the login rate limit sees real client IPs. Leave `0` when
  the app is reached directly.
- `TRUST_CF_CONNECTING_IP`: `true` behind a Cloudflare Tunnel (leave
  `TRUSTED_PROXIES` at 0), so rate limits count each visitor, not the tunnel.
- `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` and
  `PUBLIC_URL`: password reset by email ("Forgot password?" on the login
  page). Works with Gmail and an app password; see `example.env`.
- `WEB_THREADS`: requests handled at once (default 8).

### AI (optional)

An AI assistant plans trips with you in a chat and writes them straight into
the trip (one click undoes it). Set `AI_PROVIDER` and friends in
`.env` (examples there) to use **Ollama**, anything **OpenAI-compatible** (LM
Studio, vLLM, OpenRouter...) or **Anthropic**, then check that the model can
call tools:

```sh
docker compose up -d
docker compose exec server python -m ashito.ai.check
```

A server on this machine (Ollama, LM Studio) is reachable from the container
as `host.docker.internal`. With Ollama, keep `AI_NUM_CTX` large enough
(default 16384): Ollama silently drops the oldest messages when a
conversation outgrows it.

With Ollama the chat has a list of the models installed on that server (the
ones that support tool calling), so you can switch per chat; `AI_MODEL` is
the one selected at first, and `AI_MODELS` limits the list. Models that
"think" get a **Think** switch beside it: off is much quicker, on plans more
carefully (`AI_THINK` sets how it starts).

Offline use and installing the app need HTTPS (or `localhost`): put it behind
a reverse proxy with a certificate, or a tunnel, to use it from your phone.

## Security

- **Users:** the app runs as its own user (uid 10001), the backups as the
  folder's owner (or `postgres`), the database as `postgres`. Root is used
  only at start, to give the data folder to that user.
- **Containers:** `no-new-privileges` everywhere; the app and the backup
  container drop all Linux capabilities except the three needed to switch
  user, and their files are read-only (only the data folder and `/tmp` are
  writable). The database port isn't published.
- **Browser:** a Content-Security-Policy lets pages run only Ashito's own
  scripts, and other sites can't frame it (clickjacking). Uploads are decoded
  only as JPEG, PNG, WebP or GIF.
- **Images:** all three are rebuilt every Monday with the base images'
  latest security updates (`latest` and the newest version); scanned with
  Trivy before a release. Get them with
  `docker compose pull && docker compose up -d`.
- **Sign-up** is closed after the first account (see `ALLOW_REGISTRATION`).
- **Logins** are rate-limited per IP, and each account allows 10 failed
  tries per 15 minutes from anywhere, so switching IPs doesn't help a
  guesser. (The other side of that: someone who knows your email can keep
  new logins on your account blocked; devices already logged in keep
  working.)
- **Passwords:** change yours in the menu (your other devices are logged
  out). Forgotten: a reset link by email when SMTP is set up, or
  `docker compose exec server ashito set-password you@example.com`.
- **Put HTTPS in front** when it's reachable beyond your own network (Caddy,
  nginx, a Cloudflare Tunnel, Tailscale): logins and photo links travel in the
  requests. Set `TRUSTED_PROXIES=1` behind a proxy and consider
  `BIND_ADDRESS=127.0.0.1`.
- **DB password:** the app refuses to start with `example.env`'s
  `change-me`. To change the password of an existing database, set it there
  first, then in `.env`, then `docker compose up -d`:

  ```sh
  docker compose exec database psql -U ashito -c "ALTER USER ashito PASSWORD 'the-new-one'"
  ```

## Update

```sh
docker compose pull        # the newest images (or the version in ASHITO_VERSION)
docker compose up -d
```

Or with `scripts/update.sh`, which also fetches the version's
`docker-compose.yml` (it changes now and then; the old one is kept as `.bak`)
and tells you which new settings your `.env` doesn't have yet. It never
changes your settings, apart from `ASHITO_VERSION` when you name a version:

```sh
scripts/update.sh --check  # what would change
scripts/update.sh 0.0.2    # move to a version
scripts/update.sh          # newest build of the version .env names
```

Migrations run automatically on start, and there's a fresh database dump from
the night before. `ASHITO_VERSION` in `.env` pins a version (e.g. `0.0.1`; see the releases on GitHub):
`latest` follows every change on main.

## Development

| Path | What |
|---|---|
| `backend/` | Flask API, tests, migrations ([backend/README.md](backend/README.md)) |
| `frontend/` | React (Vite) PWA ([frontend/README.md](frontend/README.md)) |
| `Dockerfile` | Builds the frontend, then the Python image that serves it and the API |
| `docker/entrypoint.sh` | Startup: data folder ownership, secret key, migrations, server |
| `docker-compose.yml`, `example.env` | The self-hosted stack (pulls the published images) |
| `docker-compose.override.yml` | Loaded automatically in the repo: builds the images from the code instead (`docker compose up -d --build`) |
| `docker/backup.Dockerfile`, `docker/db-backup.sh` | The nightly database backup image |
| `.github/workflows/images.yml` | Builds both images (amd64 + arm64) and publishes them to `ghcr.io/swagarot` |
| `scripts/` | `backup.sh` and `restore.sh` |

```sh
cd backend && python -m venv .venv && .venv/Scripts/pip install -r requirements-dev.txt
.venv/Scripts/python -m pytest      # in-memory SQLite
cd ../frontend && npm ci && npm test && npm run dev   # :5173, proxies /api to :5000
```

## License

[AGPL-3.0](LICENSE). If you run a modified version for others, share your changes under the same license.
