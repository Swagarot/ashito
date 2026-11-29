#!/usr/bin/env bash
# Restore Ashito from a backup. This REPLACES the current data:
# - ashito-backup-*.tar (scripts/backup.sh): the database AND the data folder
#   (photos, secret key);
# - ashito-db-*.dump (the nightly "backup" container): the database only;
#   photos stay as they are.
#
#   scripts/restore.sh backups/ashito-backup-20261127-120000.tar
#   scripts/restore.sh backups/ashito-db-20261129-030000.dump
#   scripts/restore.sh FILE --yes                     # don't ask
#   scripts/restore.sh FILE --skip-safety-backup      # don't back up the current state first
#
# Before replacing anything it backs up the current state (where backup.sh puts it), so
# a wrong restore can be undone. A backup from an older version is fine: the
# server upgrades the database when it starts.
set -euo pipefail
export MSYS_NO_PATHCONV=1 # Git Bash on Windows: don't rewrite /data into a Windows path

usage() { sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }

file="" yes="" safety=1
while [ $# -gt 0 ]; do
  case "$1" in
    --yes|-y) yes=1; shift ;;
    --skip-safety-backup) safety=""; shift ;;
    -h|--help) usage ;;
    -*) echo "Unknown option: $1" >&2; usage 1 ;;
    *) [ -z "$file" ] || usage 1; file="$1"; shift ;;
  esac
done
[ -n "$file" ] || usage 1
[ -f "$file" ] || { echo "No such file: $file" >&2; exit 1; }
file="$(cd "$(dirname "$file")" && pwd)/$(basename "$file")"

repo="$(cd "$(dirname "$0")/.." && pwd)"
cd "$repo"

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
if [ "$(head -c 5 "$file")" = "PGDMP" ]; then
  # A database dump (pg_dump's custom format starts with "PGDMP").
  only_db=1
  cp "$file" "$work/database.dump"
  echo "Database backup from $(date -r "$file" '+%Y-%m-%d %H:%M' 2>/dev/null || echo 'an unknown time'); photos are kept as they are."
  what="trips and accounts (not photos)"
else
  only_db=""
  tar -C "$work" -xf "$file" 2>/dev/null || { echo "$file is not an Ashito backup (not a tar file or database dump)." >&2; exit 1; }
  for f in info.txt database.dump data.tar; do
    [ -s "$work/$f" ] || { echo "$file is not an Ashito backup (no $f inside)." >&2; exit 1; }
  done
  cat "$work/info.txt"
  what="trips, accounts and photos"
fi
echo

if [ -z "$yes" ]; then
  printf 'This replaces ALL current %s with this backup. Type "restore" to go on: ' "$what"
  read -r answer
  [ "$answer" = "restore" ] || { echo "Cancelled."; exit 1; }
fi

docker compose up -d --wait database

if [ -n "$safety" ]; then
  if docker compose ps --status running --services | grep -qx server; then
    echo "Backing up the current state first..."
    if ! scripts/backup.sh; then
      echo "The safety backup failed, so nothing was changed. Fix it, or rerun with --skip-safety-backup." >&2
      exit 1
    fi
  else
    echo "The server isn't running, so the current state can't be backed up first." >&2
    echo "Start it (docker compose up -d), or rerun with --skip-safety-backup." >&2
    exit 1
  fi
fi

echo "Stopping the server..."
docker compose stop server

echo "Restoring the database..."
docker compose exec -T database sh -c \
  'dropdb -U "$POSTGRES_USER" --if-exists --force "$POSTGRES_DB" && createdb -U "$POSTGRES_USER" "$POSTGRES_DB"'
docker compose exec -T database sh -c \
  'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner --exit-on-error' < "$work/database.dump"

if [ -z "$only_db" ]; then
  echo "Restoring photos and the secret key..."
  # A one-off container with the same /data mount (the server is stopped).
  # tar runs as root, so files keep their owner (the app's uid 10001).
  docker compose run --rm --no-deps -T --entrypoint sh server \
    -c 'find /data -mindepth 1 -delete && tar -xf - -C /data' < "$work/data.tar"
fi

echo "Starting the server (it upgrades the database if the backup is older)..."
docker compose up -d server
echo "Restored from $(basename "$file")."
