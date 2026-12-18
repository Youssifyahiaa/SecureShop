"""Per-address limit on newsletter confirmation emails (finding PR-05).

Owner: Ali

The IP-based limit (3 signups per minute) does not stop an attacker who keeps
changing IP address from flooding one victim's inbox with confirmation emails.
SecureShop therefore also allows at most one confirmation email per address
every 10 minutes, and answers every request with the same message.
"""

import hashlib
import re

import pytest

from app import create_app
from app.config import TEST_CONFIG
from app.extensions import db, limiter
from app.promotions import routes as newsletter_routes

GENERIC_MESSAGE = "If this email is eligible, please check your inbox for a confirmation link."


@pytest.fixture
def throttled_app():
    """App with rate limiting ON and clean limiter counters before and after."""
    app = create_app({**TEST_CONFIG, "RATELIMIT_ENABLED": True})
    with app.app_context():
        db.create_all()
        limiter.reset()
        yield app
        limiter.reset()
        db.session.remove()
        db.drop_all()


@pytest.fixture
def outbox(monkeypatch):
    sent = []

    def fake_send_email(to, subject, body):
        sent.append(to)
        return False

    monkeypatch.setattr(newsletter_routes, "send_email", fake_send_email)
    return sent


def subscribe(client, email, ip):
    """Submit the newsletter form from a given client IP address."""
    return client.post(
        "/newsletter/subscribe",
        data={"email": email},
        environ_base={"REMOTE_ADDR": ip},
        follow_redirects=True,
    )


def flash_messages(response):
    return re.findall(
        r'class="flash-message[^"]*">\s*(.*?)\s*</div>',
        response.get_data(as_text=True),
        re.S,
    )


def test_rotating_ip_addresses_cannot_flood_one_inbox(throttled_app, outbox):
    client = throttled_app.test_client()
    victim = "victim@example.com"

    responses = [subscribe(client, victim, f"203.0.113.{n}") for n in range(1, 11)]

    # Ten requests from ten different IPs: only ONE email reaches the victim.
    assert outbox == [victim]
    # Every request still gets the same answer: nothing reveals the throttle.
    for response in responses:
        assert response.status_code == 200
        assert flash_messages(response) == [GENERIC_MESSAGE]


def test_case_and_space_variants_count_as_the_same_address(throttled_app, outbox):
    client = throttled_app.test_client()

    subscribe(client, "Victim@Example.com", "203.0.113.1")
    subscribe(client, "  VICTIM@example.COM ", "203.0.113.2")

    assert outbox == ["victim@example.com"]


def test_different_addresses_are_not_affected(throttled_app, outbox):
    client = throttled_app.test_client()

    for n, email in enumerate(["a@example.com", "b@example.com", "c@example.com"], 1):
        subscribe(client, email, f"198.51.100.{n}")

    assert outbox == ["a@example.com", "b@example.com", "c@example.com"]


def test_ip_limit_still_applies(throttled_app, outbox):
    client = throttled_app.test_client()

    statuses = [
        subscribe(client, f"user{n}@example.com", "192.0.2.7").status_code
        for n in range(4)
    ]

    assert statuses == [200, 200, 200, 429]


def test_limiter_never_stores_the_email_address(throttled_app, outbox, monkeypatch):
    seen = []
    real_hit = limiter.limiter.hit

    def spy(item, *identifiers, **kwargs):
        seen.append(identifiers)
        return real_hit(item, *identifiers, **kwargs)

    monkeypatch.setattr(limiter.limiter, "hit", spy)
    subscribe(throttled_app.test_client(), "private@example.com", "203.0.113.9")

    digest = hashlib.sha256(b"private@example.com").hexdigest()
    assert ("newsletter-confirmation-email", digest) in seen
    assert not any("private@example.com" in str(ids) for ids in seen)


def test_throttle_is_off_when_rate_limiting_is_disabled(app, client, outbox):
    """The normal test config disables rate limits; signups then always send."""
    for _ in range(3):
        client.post("/newsletter/subscribe", data={"email": "again@example.com"})

    assert outbox == ["again@example.com"] * 3
