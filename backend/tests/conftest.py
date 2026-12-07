import os
import uuid

import pytest

from ashito import auth, create_app
from ashito.extensions import db, limiter


@pytest.fixture(scope="session")
def app():
    # Locally: an in-memory SQLite database, nothing to install.
    # In Jenkins: TEST_DATABASE_URL points at a throwaway Postgres container,
    # migrated with `flask db upgrade` first, so the tests run on the exact
    # schema production gets (create_all() then finds the tables and does nothing).
    # One app per test session, because the Prometheus counters are process-wide
    # and can't be registered twice.
    app = create_app({
        "TESTING": True,
        "SQLALCHEMY_DATABASE_URI": os.environ.get("TEST_DATABASE_URL", "sqlite://"),
        "JWT_SECRET_KEY": "test-secret-key-at-least-32-bytes-long",
        # The rate-limit tests send their client IP through these headers,
        # as if behind one reverse proxy / Cloudflare Tunnel.
        "TRUSTED_PROXIES": 1,
        "TRUST_CF_CONNECTING_IP": True,
        # Most tests sign up many users (test_registration.py turns it off).
        "ALLOW_REGISTRATION": True,
        # AI jobs run inside the request, so a test sees the finished turn.
        "AI_RUN_INLINE": True,
        # The end-of-turn plan check adds a model call most scripted tests
        # don't expect (test_agent_checks.py turns it on).
        "AI_PLAN_CHECK": False,
        # Mail is "sent" inside the request (tests replace mail.deliver).
        "MAIL_INLINE": True,
    })
    with app.app_context():
        db.create_all()
    yield app


@pytest.fixture(autouse=True)
def clean_state(app):
    # Every test starts with empty tables and fresh rate-limit counters.
    yield
    with app.app_context():
        db.session.rollback()
        for table in reversed(db.metadata.sorted_tables):
            db.session.execute(table.delete())
        db.session.commit()
        limiter.reset()
        auth.clear_failures()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def make_user(client):
    """Register a new user and return the Authorization header for them."""
    def make(email=None, password="correct-horse"):
        email = email or f"user-{uuid.uuid4().hex[:8]}@example.com"
        res = client.post("/auth/register", json={"email": email, "password": password})
        assert res.status_code == 201, res.json
        return {"Authorization": f"Bearer {res.json['access_token']}"}
    return make


@pytest.fixture
def alice(make_user):
    return make_user("alice@example.com")


@pytest.fixture
def bob(make_user):
    return make_user("bob@example.com")


# One of everything, owned by Alice (isolation and sharing tests).
@pytest.fixture
def alices_data(client, alice):
    trip = client.post("/trips", json={"name": "Alice's trip"}, headers=alice).json
    day = client.post(f"/trips/{trip['id']}/days", json={"title": "Alice's day"}, headers=alice).json
    stop = client.post(f"/days/{day['id']}/stops", json={"name": "Alice's stop"}, headers=alice).json
    idea = client.post(f"/trips/{trip['id']}/ideas", json={"name": "Alice's idea"}, headers=alice).json
    expense = client.post(f"/trips/{trip['id']}/expenses", json={
        "amount": 12.5, "currency": "EUR", "category": "food"}, headers=alice).json
    item = client.post(f"/trips/{trip['id']}/checklist", json={"text": "Alice's passport"}, headers=alice).json
    stay = client.post(f"/trips/{trip['id']}/lodgings", json={"name": "Alice's hotel"}, headers=alice).json
    return {"trip": trip["id"], "day": day["id"], "stop": stop["id"],
            "idea": idea["id"], "expense": expense["id"], "item": item["id"], "stay": stay["id"]}
