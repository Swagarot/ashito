# The extension objects are created here, unbound, and attached to the app in
# create_app(). That way models.py and the blueprints can import them without
# importing the app itself (which would be a circular import).
from flask import current_app, request
from flask_jwt_extended import JWTManager
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_migrate import Migrate
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()
migrate = Migrate()
jwt = JWTManager()


def client_ip():
    """The address rate limits are counted per.

    Directly exposed (the default), that's the connection's own address: any
    header could be faked by the client. Behind a Cloudflare Tunnel, every
    request arrives from cloudflared, and Cloudflare puts the real visitor's
    IP in CF-Connecting-IP (replacing any value the visitor sent). Set
    TRUST_CF_CONNECTING_IP=true only in that setup. Other reverse proxies:
    TRUSTED_PROXIES (see create_app), which makes ProxyFix set remote_addr
    from X-Forwarded-For.
    """
    if current_app.config.get("TRUST_CF_CONNECTING_IP"):
        return request.headers.get("CF-Connecting-IP") or get_remote_address()
    return get_remote_address()


limiter = Limiter(key_func=client_ip)
