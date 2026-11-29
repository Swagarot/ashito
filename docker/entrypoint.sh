#!/bin/sh
# Startup: fix data folder ownership, make a secret key on first run, run the
# database migrations, then start the server (or whatever command was given).
set -eu

DATA_DIR="${DATA_DIR:-/data}"

# example.env's placeholder: everyone who has read it knows this password.
if [ "${POSTGRES_PASSWORD:-}" = "change-me" ]; then
  echo "DB_PASSWORD in .env is still 'change-me'. Set your own (any long random string)." >&2
  echo "A new install needs nothing else; for an existing database see README, Security." >&2
  exit 1
fi

# Started as root (the default): make sure the app's user owns the data
# folder, then restart this script as that user. A host folder bind-mounted
# by Docker is created owned by root, which the app couldn't write to.
if [ "$(id -u)" = "0" ]; then
  mkdir -p "$DATA_DIR"
  if [ "$(stat -c %u "$DATA_DIR")" != "10001" ]; then
    echo "Giving the app's user (uid 10001) ownership of $DATA_DIR"
    chown -R 10001:10001 "$DATA_DIR"
  fi
  export HOME=/home/ashito
  exec setpriv --reuid=10001 --regid=10001 --init-groups "$0" "$@"
fi

# The key that signs logins and photo links. Set JWT_SECRET_KEY yourself, or
# one is generated on first start and kept in the data folder. Losing it only
# logs everyone out.
if [ -z "${JWT_SECRET_KEY:-}" ]; then
  key_file="$DATA_DIR/secret_key"
  if [ ! -s "$key_file" ]; then
    (umask 077; python -c 'import secrets; print(secrets.token_hex(32))' > "$key_file")
    echo "Generated a new secret key in $key_file"
  fi
  JWT_SECRET_KEY="$(cat "$key_file")"
  export JWT_SECRET_KEY
fi

# Bring the database schema up to date. Safe on every start: already-applied
# migrations are skipped. Retries while Postgres is still starting.
tries=0
until flask db upgrade; do
  tries=$((tries + 1))
  if [ "$tries" -ge 30 ]; then
    echo "Database migrations failed; giving up." >&2
    exit 1
  fi
  echo "Waiting for the database..."
  sleep 2
done

exec "$@"
