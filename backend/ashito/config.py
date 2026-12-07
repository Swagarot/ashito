import os
from datetime import timedelta

from sqlalchemy import URL


def database_url():
    # In Kubernetes the chart passes the connection as separate env vars (the
    # password comes from a Secret). Building the URL here means the password
    # never has to be URL-encoded by hand and never sits in one long string.
    if os.environ.get("POSTGRES_HOST"):
        return URL.create(
            "postgresql+psycopg",  # SQLAlchemy dialect + the psycopg 3 driver
            username=os.environ["POSTGRES_USER"],
            password=os.environ["POSTGRES_PASSWORD"],
            host=os.environ["POSTGRES_HOST"],
            port=int(os.environ.get("POSTGRES_PORT", "5432")),
            database=os.environ["POSTGRES_DB"],
        )
    # Anything else (tests, quick local runs) can pass a full URL. The fallback
    # is a SQLite file, so `flask run` works on a laptop without Postgres.
    return os.environ.get("DATABASE_URL", "sqlite:///ashito-dev.db")


def env_int(name, default):
    value = os.environ.get(name, "").strip()
    if not value:
        return default
    try:
        return int(value)
    except ValueError:
        raise RuntimeError(f"{name} must be a whole number (got {value!r})")


def secret_key():
    """JWT_SECRET_KEY, or the key the container's entrypoint generated on first
    start (DATA_DIR/secret_key). The server gets that one from the entrypoint;
    reading the file here too lets `docker compose exec server ashito ...`
    commands (set-password, see docker/ashito) work: they don't go through
    the entrypoint."""
    key = os.environ.get("JWT_SECRET_KEY")
    if not key and os.environ.get("DATA_DIR"):
        try:
            with open(os.path.join(os.environ["DATA_DIR"], "secret_key")) as f:
                key = f.read().strip()
        except OSError:
            pass
    return key or None


def env_bool(name, default=False):
    value = os.environ.get(name, "").strip().lower()
    if not value:
        return default
    return value in ("1", "true", "yes", "on")


class Config:
    SQLALCHEMY_DATABASE_URI = database_url()
    # Check a pooled connection with a cheap round trip before using it, so a
    # Postgres restart doesn't surface as one failed request per stale connection.
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}

    # Signs the login tokens. Anyone who knows it can mint a token for any
    # user, so in the cluster it comes from a Secret (see the Helm chart).
    JWT_SECRET_KEY = secret_key()
    # One long-lived token per device instead of short access + refresh tokens:
    # the app is meant to work offline for days, and a token that expires
    # mid-trip would lock the user out of syncing. Every online start swaps it
    # for a new one (auth.py), so a stolen copy dies at the next refresh.
    JWT_ACCESS_TOKEN_EXPIRES = timedelta(days=7)

    # Biggest request Flask accepts: a phone photo is 2-8 MB. (ingress-nginx has
    # its own limit, raised for /api in the chart.)
    MAX_CONTENT_LENGTH = 15 * 1024 * 1024

    # Rate-limit counters live in this process's memory. Fine with one Gunicorn
    # worker and one replica; with more replicas each pod counts separately
    # (then point this at Redis).
    RATELIMIT_STORAGE_URI = "memory://"
    RATELIMIT_HEADERS_ENABLED = True

    # What sits in front of the server (see create_app and extensions.client_ip).
    # Defaults: nothing, the browser connects directly.
    TRUSTED_PROXIES = env_int("TRUSTED_PROXIES", 0)
    TRUST_CF_CONNECTING_IP = env_bool("TRUST_CF_CONNECTING_IP")

    # Who can create an account. Off (the default): only the very first
    # account (the server's owner), and people opening a trip invite link.
    # On: anyone who can reach the site.
    ALLOW_REGISTRATION = env_bool("ALLOW_REGISTRATION")

    # Mail for password reset links (mail.py). Off unless SMTP_HOST is set.
    SMTP_HOST = os.environ.get("SMTP_HOST", "").strip()
    SMTP_PORT = env_int("SMTP_PORT", 587)
    SMTP_USER = os.environ.get("SMTP_USER", "").strip()
    SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
    SMTP_FROM = os.environ.get("SMTP_FROM", "").strip()
    # The address people open the app at, e.g. https://trips.example.com. Reset
    # links are built from it, never from the request (a forged Host header
    # could otherwise put an attacker's site into the mail).
    PUBLIC_URL = os.environ.get("PUBLIC_URL", "").strip().rstrip("/")

    # The AI provider (see ai/__init__.py). Off unless AI_PROVIDER is set.
    AI_PROVIDER = os.environ.get("AI_PROVIDER", "")
    AI_MODEL = os.environ.get("AI_MODEL", "")
    # Ollama only: the models people may pick in the chat, comma-separated.
    # Empty = every installed model that can call tools.
    AI_MODELS = os.environ.get("AI_MODELS", "")
    AI_BASE_URL = os.environ.get("AI_BASE_URL", "")
    # Ollama's thinking models: think before each step unless a chat turns
    # it off. false = quicker answers by default (the chat can turn it on).
    AI_THINK = env_bool("AI_THINK", True)
    AI_API_KEY = os.environ.get("AI_API_KEY", "")
    # Ollama only: the context window. Ollama's default is small and it
    # silently drops the oldest messages when a conversation outgrows it.
    AI_NUM_CTX = env_int("AI_NUM_CTX", 16384)
    AI_MAX_TOKENS = env_int("AI_MAX_TOKENS", None)
    AI_EFFORT = os.environ.get("AI_EFFORT", "")
    # Seconds to wait for one model reply (local models on a CPU are slow).
    AI_TIMEOUT = env_int("AI_TIMEOUT", 300)
    # Chats the server works on at once (each is a background thread waiting
    # on the model; a local model usually handles one at a time anyway).
    AI_MAX_JOBS = env_int("AI_MAX_JOBS", 2)
    # Most model calls in one turn (a last resort: loops are caught earlier).
    AI_MAX_STEPS = env_int("AI_MAX_STEPS", 80)
    AI_ANTHROPIC_FALLBACKS = os.environ.get("AI_ANTHROPIC_FALLBACKS", "true").lower() not in ("0", "false", "no")
