# The "database" service: the official PostgreSQL image, plus the security
# fixes Alpine released since that image was built (it's rebuilt less often
# than Alpine patches; an image scan of the plain one showed 26 fixable
# HIGH/CRITICAL findings). Same PostgreSQL, same data folder, same settings.
# Rebuilt every week by .github/workflows/images.yml.
# Build: docker compose build database
FROM postgres:18.6-alpine
# The image starts as root and its own startup script drops to the postgres
# user with gosu, a Go program that scans flag for its old Go version. Alpine's
# su-exec takes the same arguments, so it stands in under the same name.
# (Removed in its own step first: scanners then see it's gone from the image.)
RUN apk upgrade --no-cache && apk add --no-cache su-exec && rm /usr/local/bin/gosu
RUN cp /sbin/su-exec /usr/local/bin/gosu
