"""The whole site from one process: the built frontend at /, the API at /api.

In the cluster, nginx served the frontend and an Ingress sent /api to Flask.
Self-hosted, there is one container, so this WSGI app does both jobs:

  /api/...   -> the Flask app, with /api removed (Flask sees /health, as before)
  a file     -> served from the frontend build (WhiteNoise), gzip if the
                browser takes it (the image ships .gz copies of each file)
  anything   -> index.html, so React's router handles /trips/<id>
  else

/api/metrics (Prometheus) is not served: the cluster kept it off the Ingress,
and here there is no Ingress to do that.

Caching matches the old nginx.conf: /assets/* carry a content hash in their
name and are cached forever; everything else (index.html, sw.js, the
manifest) must be revalidated on every visit, or users could get stuck on an
old version of the app.
"""
import re
from pathlib import Path

from werkzeug.middleware.dispatcher import DispatcherMiddleware
from werkzeug.wrappers import Response
from whitenoise import WhiteNoise


def create_site(api_app, static_dir):
    index = Path(static_dir) / "index.html"
    cache = {}  # index.html by its modification time: read from disk once, not on every page load

    def index_html():
        try:
            mtime = index.stat().st_mtime_ns
        except OSError:
            return None
        if cache.get("mtime") != mtime:
            cache.update(mtime=mtime, body=index.read_bytes())
        return cache["body"]

    def spa_fallback(environ, start_response):
        # Only page loads get index.html; a missing file or another method is a 404.
        body = index_html() if environ["REQUEST_METHOD"] in ("GET", "HEAD") else None
        if body is not None:
            res = Response(body, mimetype="text/html")
            res.headers["Cache-Control"] = "no-cache"
        else:
            res = Response("Not found", status=404, mimetype="text/plain")
        return res(environ, start_response)

    static = WhiteNoise(
        spa_fallback,
        root=static_dir,
        index_file=True,
        max_age=0,  # revalidate, except the immutable files below
        immutable_file_test=lambda path, url: url.startswith("/assets/"),
        mimetypes={".webmanifest": "application/manifest+json"},
    )

    def api_without_metrics(environ, start_response):
        if environ.get("PATH_INFO", "").rstrip("/") == "/metrics":
            return Response('{"error": "Not found"}', status=404, mimetype="application/json")(environ, start_response)
        return api_app(environ, start_response)

    return with_security_headers(DispatcherMiddleware(static, {"/api": api_without_metrics}))


# What the browser may load and do on our pages. The point is script-src
# 'self': even if someone got HTML into a page (a place name, a note), the
# browser won't run scripts from anywhere but our own files. Map tiles and
# place photos come from other sites, hence img-src https:; the vector map
# (MapLibre) fetches its style, tiles and fonts from OpenFreeMap and runs its
# workers from blob: URLs. Leaflet positions everything with inline styles.
CSP = "; ".join([
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob: https:",
    # The offline helper (service worker, only on https and localhost) fetches
    # the trip cards' map tiles and place photos itself to keep copies, and
    # its fetches count as connections: without these two it was refused, and
    # tiles and photos stayed blank behind HTTPS (fine on plain http).
    "connect-src 'self' https://tiles.openfreemap.org https://tile.openstreetmap.org https://*.wikimedia.org",
    "worker-src 'self' blob:",
    "font-src 'self' data:",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",  # no framing by other sites (clickjacking)
])

# The map's worker (MapLibre's background thread; it has no page, cookies or
# storage) loads the right-to-left text plugin by fetching it from us and
# running it with eval(), and the plugin compiles WebAssembly. Without this
# the plugin fails and Hebrew and Arabic map labels are drawn letter-reversed.
# Allowed for that one file only; every page keeps the policy above.
WORKER_CSP = CSP.replace("script-src 'self'", "script-src 'self' 'unsafe-eval' 'wasm-unsafe-eval'")
MAP_WORKER = re.compile(r"^/assets/maplibre-gl-worker-[\w-]+\.js$")

SECURITY_HEADERS = [
    ("Content-Security-Policy", CSP),
    ("X-Content-Type-Options", "nosniff"),  # a file is what its type says, never "sniffed" into HTML
    ("X-Frame-Options", "DENY"),  # frame-ancestors for older browsers
    ("Referrer-Policy", "strict-origin-when-cross-origin"),  # other sites see the origin, never trip URLs
    ("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=(), usb=()"),
]


def with_security_headers(app):
    def wrapped(environ, start_response):
        extra = SECURITY_HEADERS
        if MAP_WORKER.match(environ.get("PATH_INFO", "")):
            extra = [(n, WORKER_CSP if n == "Content-Security-Policy" else v) for n, v in SECURITY_HEADERS]

        def start(status, headers, exc_info=None):
            present = {name.lower() for name, _ in headers}
            headers = list(headers) + [(n, v) for n, v in extra if n.lower() not in present]
            return start_response(status, headers, exc_info)
        return app(environ, start)
    return wrapped
