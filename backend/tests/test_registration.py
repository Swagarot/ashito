"""ALLOW_REGISTRATION off: the first account, and people with an invite link."""
import pytest


@pytest.fixture
def closed(app, monkeypatch):
    monkeypatch.setitem(app.config, "ALLOW_REGISTRATION", False)


def register(client, email, **extra):
    return client.post("/auth/register", json={"email": email, "password": "correct-horse", **extra})


def test_open_by_default_in_tests(client, alice):
    assert client.get("/auth/signup").json == {"open": True}
    assert register(client, "bob@example.com").status_code == 201


def test_first_account_can_always_sign_up(client, closed):
    assert client.get("/auth/signup").json == {"open": True}
    assert register(client, "owner@example.com").status_code == 201
    assert client.get("/auth/signup").json == {"open": False}


def test_closed_after_the_first_account(client, closed):
    register(client, "owner@example.com")
    res = register(client, "stranger@example.com")
    assert res.status_code == 403
    assert "closed" in res.json["error"]


def test_bad_invite_is_refused(client, closed):
    register(client, "owner@example.com")
    assert register(client, "stranger@example.com", invite="not-a-token").status_code == 404
    assert register(client, "stranger@example.com", invite=123).status_code == 403


def test_invite_link_lets_someone_sign_up(client, closed):
    owner = register(client, "owner@example.com").json["access_token"]
    headers = {"Authorization": f"Bearer {owner}"}
    trip = client.post("/trips", json={"name": "Lisbon"}, headers=headers).json
    token = client.post(f"/trips/{trip['id']}/invites", json={"role": "editor"}, headers=headers).json["token"]

    res = register(client, "friend@example.com", invite=token)
    assert res.status_code == 201
    # Signing up doesn't join the trip by itself: that's still the Join button.
    friend = {"Authorization": f"Bearer {res.json['access_token']}"}
    assert client.get(f"/trips/{trip['id']}", headers=friend).status_code in (403, 404)

    # A cancelled link no longer works.
    client.post(f"/trips/{trip['id']}/invites/reset", headers=headers)
    assert register(client, "late@example.com", invite=token).status_code == 404
