"""Failed-login limit per account, changing a password, reset by mail, the CLI."""
import re

import pytest

from ashito import auth, mail


def login(client, email="alice@example.com", password="correct-horse", ip=None):
    headers = {"CF-Connecting-IP": ip} if ip else {}
    return client.post("/auth/login", json={"email": email, "password": password}, headers=headers)


@pytest.fixture
def outbox(app, monkeypatch):
    """Mail set up; what would be sent lands here."""
    sent = []
    monkeypatch.setitem(app.config, "SMTP_HOST", "smtp.example.com")
    monkeypatch.setitem(app.config, "SMTP_USER", "trips@example.com")
    monkeypatch.setitem(app.config, "PUBLIC_URL", "https://trips.example.com")
    monkeypatch.setattr(mail, "deliver", lambda s, to, subject, body: sent.append((to, subject, body)))
    return sent


def test_an_account_is_locked_after_too_many_failures_from_any_ip(client, alice):
    for i in range(auth.MAX_FAILED_LOGINS):
        assert login(client, password="wrong", ip=f"203.0.113.{i}").status_code == 401
    # Even the right password, from yet another IP, has to wait now.
    res = login(client, ip="198.51.100.7")
    assert res.status_code == 429 and "15 minutes" in res.json["error"]
    # Other accounts aren't affected, and unknown emails are counted the same way.
    assert login(client, "nobody@example.com", "x", ip="198.51.100.8").status_code == 401


def test_a_good_login_clears_the_count(client, alice):
    for i in range(auth.MAX_FAILED_LOGINS - 1):
        login(client, password="wrong", ip=f"203.0.113.{i}")
    assert login(client, ip="198.51.100.7").status_code == 200
    assert login(client, password="wrong", ip="198.51.100.9").status_code == 401
    assert login(client, ip="198.51.100.10").status_code == 200


def test_change_password_logs_out_the_other_devices(client, alice):
    other = {"Authorization": f"Bearer {login(client).json['access_token']}"}
    bad = client.post("/auth/password", json={"current_password": "nope", "new_password": "new-password-1"},
                      headers=alice)
    assert bad.status_code == 403
    short = client.post("/auth/password", json={"current_password": "correct-horse", "new_password": "short"},
                        headers=alice)
    assert short.status_code == 400
    ok = client.post("/auth/password", json={"current_password": "correct-horse", "new_password": "new-password-1"},
                     headers=alice)
    assert ok.status_code == 204
    assert client.get("/auth/me", headers=alice).status_code == 200  # this device stays in
    assert client.get("/auth/me", headers=other).status_code == 401
    assert login(client).status_code == 401
    assert login(client, password="new-password-1").status_code == 200


def test_reset_is_off_without_mail_settings(client, alice):
    assert client.get("/auth/signup").json["reset"] is False
    assert client.post("/auth/forgot", json={"email": "alice@example.com"}).status_code == 503


def test_reset_by_mail(client, alice, outbox):
    assert client.get("/auth/signup").json["reset"] is True
    # Same answer for an unknown address, and nothing is sent.
    assert client.post("/auth/forgot", json={"email": "nobody@example.com"}).json == {"ok": True}
    assert outbox == []
    assert client.post("/auth/forgot", json={"email": " Alice@Example.com "}).json == {"ok": True}
    [(to, subject, body)] = outbox
    assert to == "alice@example.com" and "Reset" in subject
    token = re.search(r"https://trips\.example\.com/reset/(\S+)", body).group(1)

    assert client.post("/auth/reset", json={"token": token, "new_password": "short"}).status_code == 400
    assert client.post("/auth/reset", json={"token": token + "x", "new_password": "brand-new-pass"}).status_code == 400
    assert client.post("/auth/reset", json={"token": token, "new_password": "brand-new-pass"}).status_code == 204
    # Everyone is logged out, the new password works, and the link is used up.
    assert client.get("/auth/me", headers=alice).status_code == 401
    assert login(client, password="brand-new-pass").status_code == 200
    assert client.post("/auth/reset", json={"token": token, "new_password": "another-pass-1"}).status_code == 400


def test_a_reset_link_expires(client, alice, outbox, monkeypatch):
    client.post("/auth/forgot", json={"email": "alice@example.com"})
    token = re.search(r"/reset/(\S+)", outbox[0][2]).group(1)
    monkeypatch.setattr(auth, "RESET_MINUTES", -1)
    assert client.post("/auth/reset", json={"token": token, "new_password": "brand-new-pass"}).status_code == 400


def test_a_mail_failure_doesnt_break_the_request(client, alice, outbox, monkeypatch):
    def down(*a):
        raise OSError("connection refused")
    monkeypatch.setattr(mail, "deliver", down)
    assert client.post("/auth/forgot", json={"email": "alice@example.com"}).json == {"ok": True}


def test_set_password_command(app, client, alice):
    result = app.test_cli_runner().invoke(args=["set-password", "Alice@example.com"])
    assert result.exit_code == 0, result.output
    password = re.search(r"New password for alice@example.com: (\S+)", result.output).group(1)
    assert client.get("/auth/me", headers=alice).status_code == 401
    assert login(client, password=password).status_code == 200
    assert app.test_cli_runner().invoke(args=["set-password", "nobody@example.com"]).exit_code != 0
