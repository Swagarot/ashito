# The "backup" service: nightly database dumps (docker/db-backup.sh).
# Based on the same Postgres image as the database, so pg_dump matches the
# server's version. Build: docker compose build backup
FROM postgres:18.6-alpine
COPY docker/db-backup.sh /usr/local/bin/db-backup
RUN chmod +x /usr/local/bin/db-backup
# Not Postgres's own entrypoint: this container only runs pg_dump.
ENTRYPOINT ["db-backup"]
