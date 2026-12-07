"""Accounts and login sessions.

Every login creates a session: one row per device (models.AuthSession). Its
token carries the session id ("sid") and a token id ("jti"), and is only
accepted while that jti is the session's current one. Every time the app
starts online (or comes back online), it calls POST /auth/refresh, which swaps
its token for a new 7-day one ("rotation"), so a device that is used keeps
working and a token stolen from it stops working at the next refresh.

If a replaced token is used again later, someone has a copy: the whole session
is revoked (refresh-token rotation with reuse detection, as in OAuth). The
token just replaced stays valid for a short grace, because requests already in
flight still carry it.

Why one long-lived token per device and not short access + refresh tokens:
the app works offline for days, and a token that expires mid-trip would lock
the user out of syncing. Rotation limits what a stolen token is worth without
that.
"""
import datetime as dt
import hashlib
import re
import secrets
import threading
import uuid

import click
from cachetools import TTLCache
from flask import Blueprint, current_app, jsonify
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from flask_jwt_extended import create_access_token, get_jti, get_jwt, get_jwt_identity, jwt_required
from werkzeug.security import check_password_hash, generate_password_hash

from . import mail
from .extensions import db, jwt, limiter
from .models import AuthSession, User, utcnow
from .validation import Text, ValidationError, json_body, load

bp = Blueprint("auth", __name__, url_prefix="/auth")

# Deliberately loose: the only real proof an address works is sending mail to
# it, and there's no mail provider (scope). This just catches typos like
# "roye.gmail.com".
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

CREDENTIALS = {
    "email": Text(254, required=True),
    "password": Text(128, required=True),
}

# Used when the email doesn't exist, so a failed login takes as long either
# way. Otherwise an attacker could tell registered emails apart by timing.
DUMMY_HASH = generate_password_hash("not-a-real-password")


def current_user_id():
    """The logged-in user's ID, from the token's 'sub' claim."""
    return uuid.UUID(get_jwt_identity())


# A request sent just before a rotation can still arrive with the old token.
ROTATION_GRACE = dt.timedelta(minutes=2)
# Rotation keeps a used device logged in; this caps it, so a session (and a
# stolen one nobody noticed) can't live forever.
MAX_SESSION_AGE = dt.timedelta(days=90)


def aware(value):
    # SQLite (tests, laptop) hands datetimes back without a time zone.
    return value if value is None or value.tzinfo else value.replace(tzinfo=dt.timezone.utc)


def issue_token(user, session):
    """A new token for this session; it replaces the session's current one."""
    # identity becomes the token's 'sub' claim. The token is signed, not
    # encrypted: anyone can read it, nobody can change it without the key.
    token = create_access_token(identity=str(user.id), additional_claims={"sid": str(session.id)})
    if session.jti is not None:
        session.previous_jti, session.rotated_at = session.jti, utcnow()
    session.jti = get_jti(token)
    return token


def token_response(user, session=None, status=200):
    if session is None:
        session = AuthSession(id=uuid.uuid4(), user_id=user.id)  # id now: the token needs it
        db.session.add(session)
    token = issue_token(user, session)
    db.session.commit()
    return jsonify({"access_token": token, "user": user.to_dict()}), status


def revoke(session, reason):
    session.revoked_at, session.revoked_reason = utcnow(), reason


@jwt.token_in_blocklist_loader
def token_revoked(header, payload):
    """Runs on every request with a token. True = refuse it (401)."""
    sid = payload.get("sid")
    if sid is None:
        # Issued before sessions existed: valid until it expires (7 days);
        # /auth/refresh turns it into a session.
        return False
    session = db.session.get(AuthSession, uuid.UUID(sid))
    if session is None or session.revoked_at is not None:
        return True
    if payload["jti"] == session.jti:
        return False
    if payload["jti"] == session.previous_jti and utcnow() - aware(session.rotated_at) < ROTATION_GRACE:
        return False
    # A replaced token came back: there's a copy of it somewhere.
    revoke(session, "reused")
    db.session.commit()
    return True


def read_credentials():
    data = load(CREDENTIALS)
    email = data["email"].lower()
    if not EMAIL_RE.match(email):
        raise ValidationError("email is not a valid address")
    # Note: Text() strips whitespace, so a password can't start or end with a
    # space. Accepted to keep one validator; the frontend does the same.
    return email, data["password"]


def signup_open():
    """Anyone may sign up: ALLOW_REGISTRATION is on, or there's no account
    yet (the first one is the server's owner)."""
    if current_app.config.get("ALLOW_REGISTRATION"):
        return True
    return db.session.scalar(db.select(User.id).limit(1)) is None


@bp.get("/signup")
def signup_info():
    """For the login page: show "Create account" to everyone, or only on an
    invite link."""
    return jsonify({"open": signup_open(), "reset": mail.enabled()})


@bp.post("/register")
# Per client IP. Sign-up is rarer than login, so the limit is tighter.
@limiter.limit("10 per hour")
def register():
    email, password = read_credentials()
    if not signup_open():
        # Closed sign-up: only with a valid trip invite (the person who shared
        # the trip vouches for them). Joining is still a separate step.
        invite = json_body().get("invite")
        if not isinstance(invite, str) or not invite:
            return jsonify({"error": "Sign-up is closed on this server. Ask its owner for an invite link."}), 403
        from .sharing import read_invite  # sharing imports this module
        read_invite(invite)  # 404 if the link is broken or expired
    if len(password) < 8:
        raise ValidationError("password must be at least 8 characters")
    if db.session.scalar(db.select(User).filter_by(email=email)):
        # This does reveal that the email is registered. Every sign-up form
        # without email verification has the same leak; accepted.
        return jsonify({"error": "email is already registered"}), 409

    # Werkzeug's default is scrypt with a random salt per password: slow on
    # purpose, so a leaked database is expensive to brute-force.
    user = User(email=email, password_hash=generate_password_hash(password))
    db.session.add(user)
    db.session.flush()  # user.id, for the session
    return token_response(user, status=201)


# --- Failed logins per account ----------------------------------------------------
# The per-IP limit on /login doesn't stop someone who switches IPs from
# guessing one account's password. So each account (any email, existing or
# not: no hint which ones exist) also gets a small number of failed tries per
# 15 minutes. In memory, like the rate limits: one server process.
MAX_FAILED_LOGINS = 10
_failures = TTLCache(maxsize=10_000, ttl=15 * 60)
_failures_lock = threading.Lock()


def too_many_failures(email):
    with _failures_lock:
        return _failures.get(email, 0) >= MAX_FAILED_LOGINS


def failed_login(email):
    with _failures_lock:
        _failures[email] = _failures.get(email, 0) + 1  # also restarts the 15 minutes


def clear_failures(email=None):
    with _failures_lock:
        if email is None:
            _failures.clear()
        else:
            _failures.pop(email, None)


@bp.post("/login")
@limiter.limit("10 per minute")
def login():
    email, password = read_credentials()
    if too_many_failures(email):
        return jsonify({"error": "Too many failed logins for this account. Try again in 15 minutes."}), 429
    user = db.session.scalar(db.select(User).filter_by(email=email))
    password_hash = user.password_hash if user else DUMMY_HASH
    if not check_password_hash(password_hash, password) or user is None:
        failed_login(email)
        # Same message for "no such user" and "wrong password".
        return jsonify({"error": "invalid email or password"}), 401
    clear_failures(email)
    return token_response(user)


@bp.get("/me")
@jwt_required()
def me():
    user = db.session.get(User, current_user_id())
    if user is None:
        # Valid signature, but the account no longer exists.
        return jsonify({"error": "user not found"}), 401
    return jsonify(user.to_dict())


@bp.post("/refresh")
@limiter.limit("30 per minute")
@jwt_required()
def refresh():
    """Swap this device's token for a new one. Answers like login."""
    user = db.session.get(User, current_user_id())
    if user is None:
        return jsonify({"error": "user not found"}), 401
    sid = get_jwt().get("sid")
    session = db.session.get(AuthSession, uuid.UUID(sid)) if sid else None
    if session is not None and utcnow() - aware(session.created_at) > MAX_SESSION_AGE:
        revoke(session, "too_old")
        db.session.commit()
        return jsonify({"error": "session expired, log in again"}), 401
    return token_response(user, session)


@bp.post("/logout")
@jwt_required()
def logout():
    sid = get_jwt().get("sid")
    session = db.session.get(AuthSession, uuid.UUID(sid)) if sid else None
    if session is not None:
        revoke(session, "logout")
        db.session.commit()
    return "", 204


@bp.post("/logout-all")
@jwt_required()
def logout_all():
    """Every device of this user, this one included."""
    sessions = db.session.scalars(
        db.select(AuthSession).filter_by(user_id=current_user_id(), revoked_at=None)
    )
    for session in sessions:
        revoke(session, "logout_all")
    db.session.commit()
    return "", 204


# --- Passwords: change, forgot, reset ------------------------------------------------

def check_new_password(password):
    if not isinstance(password, str) or len(password) < 8 or len(password) > 128:
        raise ValidationError("the new password must be 8 to 128 characters")
    return password


def set_password(user, password, keep_session=None):
    """Set it and log the account out everywhere (except `keep_session`):
    whoever knew the old password loses their logins too."""
    user.password_hash = generate_password_hash(password)
    for session in db.session.scalars(db.select(AuthSession).filter_by(user_id=user.id, revoked_at=None)):
        if keep_session is None or session.id != keep_session:
            revoke(session, "password_changed")
    clear_failures(user.email)


@bp.post("/password")
@limiter.limit("10 per hour")
@jwt_required()
def change_password():
    user = db.session.get(User, current_user_id())
    if user is None:
        return jsonify({"error": "user not found"}), 401
    data = json_body()
    if not check_password_hash(user.password_hash, str(data.get("current_password") or "")):
        return jsonify({"error": "The current password is wrong."}), 403
    sid = get_jwt().get("sid")
    set_password(user, check_new_password(data.get("new_password")), keep_session=uuid.UUID(sid) if sid else None)
    db.session.commit()
    return "", 204


RESET_MINUTES = 60


def reset_serializer():
    return URLSafeTimedSerializer(current_app.config["JWT_SECRET_KEY"], salt="password-reset")


def password_mark(user):
    # Part of the token: once the password changes, older links stop working
    # (so a link works once), without storing anything.
    return hashlib.sha256(user.password_hash.encode()).hexdigest()[:16]


def reset_token(user):
    return reset_serializer().dumps({"u": str(user.id), "p": password_mark(user)})


def user_for_reset(token):
    try:
        data = reset_serializer().loads(str(token), max_age=RESET_MINUTES * 60)
        user = db.session.get(User, uuid.UUID(data["u"]))
    except (BadSignature, SignatureExpired, KeyError, TypeError, ValueError):
        return None
    return user if user is not None and data.get("p") == password_mark(user) else None


@bp.post("/forgot")
@limiter.limit("5 per hour")
def forgot_password():
    """Mail a reset link. Answers the same whether or not the account exists
    (no hint which emails are registered); the mail goes out in the background."""
    if not mail.enabled():
        return jsonify({"error": "Password reset by email isn't set up on this server. Ask its owner."}), 503
    email = str(json_body().get("email") or "").strip().lower()
    user = db.session.scalar(db.select(User).filter_by(email=email)) if EMAIL_RE.match(email) else None
    if user is not None:
        link = f"{current_app.config['PUBLIC_URL']}/reset/{reset_token(user)}"
        mail.send(user.email, "Reset your Ashito password",
                  f"Someone asked to reset the password of your Ashito account.\n\n"
                  f"Choose a new password here (the link works once, for {RESET_MINUTES} minutes):\n{link}\n\n"
                  "If that wasn't you, ignore this mail: nothing changes.\n")
    return jsonify({"ok": True})


@bp.post("/reset")
@limiter.limit("10 per hour")
def reset_password():
    data = json_body()
    user = user_for_reset(data.get("token"))
    if user is None:
        return jsonify({"error": "This reset link is invalid or has expired. Ask for a new one."}), 400
    set_password(user, check_new_password(data.get("new_password")))
    db.session.commit()
    return "", 204


def register_cli(app):
    @app.cli.command("set-password")
    @click.argument("email")
    def set_password_command(email):
        """Give an account a new random password (when mail isn't set up):
        docker compose exec server ashito set-password you@example.com"""
        user = db.session.scalar(db.select(User).filter_by(email=email.strip().lower()))
        if user is None:
            raise click.ClickException(f"No account with the email {email}.")
        password = secrets.token_urlsafe(12)
        set_password(user, password)
        db.session.commit()
        click.echo(f"New password for {user.email}: {password}")
        click.echo("They are logged out everywhere and should change it after logging in (menu, Change password).")
