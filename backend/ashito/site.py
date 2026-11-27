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
from pathlib import Path

from werkzeug.middleware.dispatcher import DispatcherMiddleware
from werkzeug.wrappers import Response
from whitenoise import WhiteNoise


def create_site(api_app, static_dir):
    index = Path(static_dir) / "index.html"

    def spa_fallback(environ, start_response):
        # Only page loads get index.html; a missing file or another method is a 404.
        if environ["REQUEST_METHOD"] in ("GET", "HEAD") and index.is_file():
            res = Response(index.read_bytes(), mimetype="text/html")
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

    return DispatcherMiddleware(static, {"/api": api_without_metrics})
