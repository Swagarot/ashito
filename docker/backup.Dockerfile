# The "backup" service: nightly database dumps (docker/db-backup.sh).
# Based on the same Postgres image as the database, so pg_dump matches the
# server's version. Build: docker compose build backup
FROM postgres:18.6-alpine
# Alpine's security fixes released since the Postgres image was built, and
# su-exec (Alpine's own, small C) to drop root: the image's gosu is a Go
# program an image scan flags for old Go versions, and we don't need it.
RUN apk upgrade --no-cache && apk add --no-cache su-exec && rm -f /usr/local/bin/gosu
COPY docker/db-backup.sh /usr/local/bin/db-backup
RUN chmod +x /usr/local/bin/db-backup
# Not Postgres's own entrypoint: this container only runs pg_dump.
ENTRYPOINT ["db-backup"]
