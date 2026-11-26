# Entry point of the self-hosted image: Gunicorn runs `wsgi:app`, which serves
# the frontend build (STATIC_DIR) and the API under /api (see tripsync/site.py).
# Without STATIC_DIR it's the bare API, like app.py.
import os

from tripsync import create_app
from tripsync.site import create_site

api = create_app()
app = create_site(api, os.environ["STATIC_DIR"]) if os.environ.get("STATIC_DIR") else api
