"""Sending mail (password reset links) through an SMTP server you configure.

Off unless SMTP_HOST is set. With Gmail: SMTP_HOST=smtp.gmail.com,
SMTP_PORT=587, SMTP_USER=you@gmail.com and an app password (not your normal
one) as SMTP_PASSWORD. Port 465 uses TLS from the start; any other port
upgrades with STARTTLS, and mail is never sent over a plain connection.

Mail goes out on a background thread: the request answers at once, the same
way whether or not anything was sent (see auth.forgot_password).
"""
import logging
import smtplib
import ssl
import threading
from email.message import EmailMessage

from flask import current_app

log = logging.getLogger(__name__)
TIMEOUT = 20


def settings(app=None):
    """The SMTP settings, or None when mail isn't set up."""
    config = (app or current_app).config
    if not config.get("SMTP_HOST"):
        return None
    user = config.get("SMTP_USER") or ""
    return {
        "host": config["SMTP_HOST"], "port": config.get("SMTP_PORT") or 587,
        "user": user, "password": config.get("SMTP_PASSWORD") or "",
        "sender": config.get("SMTP_FROM") or user,
    }


def enabled():
    s = settings()
    return bool(s and s["sender"] and current_app.config.get("PUBLIC_URL"))


def deliver(s, to, subject, body):
    message = EmailMessage()
    message["From"], message["To"], message["Subject"] = s["sender"], to, subject
    message.set_content(body)
    context = ssl.create_default_context()
    if s["port"] == 465:
        server = smtplib.SMTP_SSL(s["host"], s["port"], timeout=TIMEOUT, context=context)
    else:
        server = smtplib.SMTP(s["host"], s["port"], timeout=TIMEOUT)
    with server:
        if s["port"] != 465:
            server.starttls(context=context)
        if s["user"]:
            server.login(s["user"], s["password"])
        server.send_message(message)


def send(to, subject, body):
    """Queue one plain-text mail. Failures are logged, never raised."""
    s = settings()
    if s is None:
        return

    def job():
        try:
            deliver(s, to, subject, body)
        except (OSError, smtplib.SMTPException) as e:
            # The address isn't logged in full: logs are read by more people than mailboxes.
            log.error("Could not send mail to %s***: %s", to[:2], e)

    if current_app.config.get("MAIL_INLINE"):  # tests
        job()
    else:
        threading.Thread(target=job, name="mail", daemon=True).start()
