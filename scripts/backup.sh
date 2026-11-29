#!/usr/bin/env bash
# Back up Ashito: the database and the data folder (photos, secret key) into
# one file, ashito-backup-<UTC time>.tar. Safe while the app is running.
#
#   scripts/backup.sh                    # into DATA_LOCATION/backups (else ./backups)
#   scripts/backup.sh /mnt/nas/ashito    # into another folder
#   scripts/backup.sh --keep 14          # and delete all but the newest 14
#
# Run it from anywhere; it uses the docker compose stack in this repo (and its
# .env). Restore with scripts/restore.sh.
set -euo pipefail
export MSYS_NO_PATHCONV=1 # Git Bash on Windows: don't rewrite /data into a Windows path

usage() { sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }

out_dir="" keep=""
while [ $# -gt 0 ]; do
  case "$1" in
    --keep) keep="${2:-}"; shift 2 || usage 1 ;;
    -h|--help) usage ;;
    -*) echo "Unknown option: $1" >&2; usage 1 ;;
    *) out_dir="$1"; shift ;;
  esac
done
if [ -n "$keep" ] && ! [ "$keep" -gt 0 ] 2>/dev/null; then
  echo "--keep needs a number above 0" >&2
  exit 1
fi

repo="$(cd "$(dirname "$0")/.." && pwd)"
if [ -z "$out_dir" ]; then
  # Next to the rest of the data when .env sets DATA_LOCATION (a relative
  # path there is relative to this repo, as docker compose reads it).
  data="${DATA_LOCATION:-}"
  if [ -z "$data" ] && [ -f "$repo/.env" ]; then
    data="$(sed -n 's/^[[:space:]]*DATA_LOCATION[[:space:]]*=[[:space:]]*//p' "$repo/.env" | tail -n 1 | tr -d "\r\"'")"
  fi
  case "$data" in
    "") out_dir="$repo/backups" ;;
    /* | [A-Za-z]:[/\\]*) out_dir="$data/backups" ;;
    *) out_dir="$repo/$data/backups" ;;
  esac
fi
mkdir -p "$out_dir"
out_dir="$(cd "$out_dir" && pwd)"
cd "$repo"

stamp="$(date -u +%Y%m%d-%H%M%S)"
name="ashito-backup-$stamp"
work="$(mktemp -d "$out_dir/.$name.XXXXXX")"
trap 'rm -rf "$work"' EXIT

# The database first, then the files: the photos folder is then at least as
# new as the dump (a photo without a row is harmless; a row without its file
# would show a broken image).
echo "Dumping the database..."
docker compose exec -T database sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom' \
  > "$work/database.dump"

echo "Copying photos and the secret key..."
docker compose exec -T server tar -C /data -cf - . > "$work/data.tar"

revision="$(docker compose exec -T database sh -c \
  'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "select version_num from alembic_version"' | tr -d '\r')"
cat > "$work/info.txt" <<EOF
Ashito backup
created: $(date -u +%Y-%m-%dT%H:%M:%SZ)
database revision: $revision
files: database.dump (pg_dump custom format), data.tar (the /data folder)
restore: scripts/restore.sh $name.tar
EOF

# Written next to the final name, then renamed: an interrupted run never
# leaves a half-written backup that looks complete.
tar -C "$work" -cf "$work/$name.tar" info.txt database.dump data.tar
mv "$work/$name.tar" "$out_dir/$name.tar"
echo "Backup written: $out_dir/$name.tar ($(du -h "$out_dir/$name.tar" | cut -f1))"

if [ -n "$keep" ]; then
  # Globs expand sorted, and the names sort by time: the oldest come first.
  backups=()
  for f in "$out_dir"/ashito-backup-*.tar; do
    [[ "$(basename "$f")" =~ ^ashito-backup-[0-9]{8}-[0-9]{6}\.tar$ ]] && backups+=("$f")
  done
  for ((i = 0; i < ${#backups[@]} - keep; i++)); do
    rm -f "${backups[i]}"
    echo "Deleted old backup: $(basename "${backups[i]}")"
  done
fi
