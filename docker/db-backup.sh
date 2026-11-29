#!/bin/sh
# The "backup" service (docker-compose.yml): dumps the database every day at
# BACKUP_TIME (HH:MM, the container's TZ) into /backups as
# ashito-db-<UTC time>.dump and keeps the newest BACKUP_KEEP of them.
# On start it makes one at once if the newest is older than a day (or there
# is none), so a server that was off over night still gets its backup.
#
# Database only: photos never change once uploaded, so copying them every
# night would only fill the disk. Back up the library folder with your
# usual disk backups, or make a full backup with scripts/backup.sh.
#
#   docker compose exec backup db-backup now    # one dump right away
# Restore one with scripts/restore.sh <file>.dump
set -eu

BACKUP_DIR=/backups

# Started as root (the default): run as the backups folder's owner, so the
# dumps belong to you on the host (you can copy, prune and restore them
# without sudo). A folder Docker created is root's: then it's given to the
# postgres user. Also when run by hand: docker compose exec backup db-backup now
if [ "$(id -u)" = "0" ]; then
  if [ "$(stat -c %u "$BACKUP_DIR")" = "0" ]; then
    chown postgres:postgres "$BACKUP_DIR"
  fi
  owner="$(stat -c %u:%g "$BACKUP_DIR")"
  # Dumps from before (written as root): give them to the same owner.
  find "$BACKUP_DIR" -maxdepth 1 -name 'ashito-db-*.dump' ! -user "${owner%:*}" -exec chown "$owner" {} +
  exec su-exec "$owner" "$0" "$@"
fi

TIME="${BACKUP_TIME:-03:00}"
KEEP="${BACKUP_KEEP:-14}"

case "$TIME" in
  [0-1][0-9]:[0-5][0-9] | 2[0-3]:[0-5][0-9]) ;;
  *) echo "BACKUP_TIME must be HH:MM, like 03:00 (got '$TIME')" >&2; exit 1 ;;
esac
case "$KEEP" in
  '' | *[!0-9]* | 0) echo "BACKUP_KEEP must be a number above 0 (got '$KEEP')" >&2; exit 1 ;;
esac

log() { echo "$(date '+%Y-%m-%d %H:%M:%S') $*"; }

dump() {
  name="ashito-db-$(date -u +%Y%m%d-%H%M%S).dump"
  # The dump holds everyone's data: readable by its owner only. Written
  # under a hidden name, then renamed: never a half-written file that looks
  # complete.
  umask 077
  if pg_dump --format=custom --file="$BACKUP_DIR/.$name.partial"; then
    mv "$BACKUP_DIR/.$name.partial" "$BACKUP_DIR/$name"
    log "Backup written: $name ($(du -h "$BACKUP_DIR/$name" | cut -f1))"
  else
    rm -f "$BACKUP_DIR/.$name.partial"
    log "Backup FAILED (will try again at the next scheduled time)" >&2
    return 1
  fi
  # Names sort by time: delete all but the newest KEEP.
  count=$(find "$BACKUP_DIR" -maxdepth 1 -name 'ashito-db-*.dump' | wc -l)
  if [ "$count" -gt "$KEEP" ]; then
    find "$BACKUP_DIR" -maxdepth 1 -name 'ashito-db-*.dump' | sort | head -n "$((count - KEEP))" |
      while read -r old; do
        rm -f "$old"
        log "Deleted old backup: $(basename "$old")"
      done
  fi
}

if [ "${1:-}" = "now" ]; then
  dump
  exit
fi

# Seconds until the next HH:MM (today or tomorrow).
until_next() {
  now=$(( $(date +%H | sed 's/^0//') * 3600 + $(date +%M | sed 's/^0//') * 60 + $(date +%S | sed 's/^0//') ))
  hh=${TIME%:*}
  mm=${TIME#*:}
  target=$(( ${hh#0} * 3600 + ${mm#0} * 60 ))
  wait=$(( (target - now + 86400) % 86400 ))
  [ "$wait" -eq 0 ] && wait=86400
  echo "$wait"
}

log "Database backups every day at $TIME ($(date +%Z)), keeping $KEEP, in $BACKUP_DIR"
if [ -z "$(find "$BACKUP_DIR" -maxdepth 1 -name 'ashito-db-*.dump' -mmin -1440)" ]; then
  log "No backup from the last day: making one now"
  dump || true
fi
while true; do
  sleep "$(until_next)"
  dump || true
done
