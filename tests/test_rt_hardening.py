"""Blue Team regression tests for Red Team findings RT-S02, RT-S03, RT-S12 and RT-S20.

Owner: Youssef. See docs/remediation_log.md for the finding -> test mapping.
"""
import logging
import time
from email.utils import parsedate_to_datetime
from datetime import datetime, timedelta, timezone

import pytest

from app.auth.email import send_email
from app.auth.tokens import make_confirm_token, make_reset_token
from app.extensions import db
from app.models.user import User

PASSWORD = "correct-horse-battery-staple"

EXPECTED_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; form-action 'self'; frame-ancestors 'none'; "
    "base-uri 'self'; object-src 'none'"
)


def make_user(email="buyer@example.com", role="customer"):
    user = User(name="Buyer", email=email, role=role, confirmed_at=datetime.now(timezone.utc))
    user.set_password(PASSWORD)
    db.session.add(user)
    db.session.commit()
    return user


def login(client, user):
    response = client.post("/login", data={"email": user.email, "password": PASSWORD})
    assert response.status_code == 302
    return response


# --------------------------------------------------------------------------- RT-S03


@pytest.mark.parametrize(
    "path",
    ["/", "/login", "/register", "/products", "/cart", "/newsletter/subscribe",
     "/reset-password", "/no-such-page", "/static/css/style.css"],
)
def test_rt_s03_security_headers_on_public_pages_and_static(client, path):
    response = client.get(path)
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert response.headers["Content-Security-Policy"] == EXPECTED_CSP
    assert "Strict-Transport-Security" not in response.headers  # local HTTP demo


def test_rt_s03_security_headers_on_logged_in_and_admin_pages(app, client):
    login(client, make_user("admin@example.com", role="admin"))
    for path in ("/account/", "/admin/", "/admin/users", "/checkout"):
        response = client.get(path)
        assert response.headers["Content-Security-Policy"] == EXPECTED_CSP, path
        assert response.headers["X-Frame-Options"] == "DENY", path
        assert response.headers["X-Content-Type-Options"] == "nosniff", path


def test_rt_s03_csp_never_allows_inline_or_remote_script(client):
    csp = client.get("/").headers["Content-Security-Policy"]
    script_src = next(d for d in csp.split("; ") if d.startswith("script-src"))
    assert script_src == "script-src 'self'"
    assert "unsafe-eval" not in csp and "http" not in csp and "*" not in csp


def test_rt_s03_stricter_route_referrer_policy_is_kept(app, client):
    user = make_user()
    user.reset_nonce = "nonce-value"
    db.session.commit()
    response = client.get(f"/reset-password/{make_reset_token(user.id, user.reset_nonce)}")
    assert response.status_code == 200
    assert response.headers["Referrer-Policy"] == "no-referrer"


# --------------------------------------------------------------------------- RT-S02


def assert_no_store(response):
    assert response.headers.get("Cache-Control") == "no-store"
    assert response.headers.get("Pragma") == "no-cache"


def test_rt_s02_no_store_on_account_pages_when_logged_in(app, client):
    login(client, make_user())
    for path in ("/account/", "/account/profile", "/cart", "/checkout", "/products", "/"):
        assert_no_store(client.get(path))


@pytest.mark.parametrize("path", ["/login", "/register", "/reset-password"])
def test_rt_s02_no_store_on_auth_pages_for_anonymous_visitors(client, path):
    assert_no_store(client.get(path))


def test_rt_s02_no_store_on_reset_and_confirm_link_pages(app, client):
    user = make_user()
    user.reset_nonce = "nonce-value"
    db.session.commit()
    assert_no_store(client.get(f"/reset-password/{make_reset_token(user.id, user.reset_nonce)}"))
    assert_no_store(client.get("/reset-password/not-a-valid-token"))
    assert_no_store(client.get(f"/confirm/{make_confirm_token(user.id)}"))


def test_rt_s02_login_redirect_itself_is_no_store(app, client):
    assert_no_store(login(client, make_user()))


def test_rt_s02_static_files_keep_normal_caching(app, client):
    anonymous = client.get("/static/css/style.css")
    login(client, make_user())
    logged_in = client.get("/static/css/style.css")
    for response in (anonymous, logged_in):
        assert response.status_code == 200
        assert "no-store" not in response.headers.get("Cache-Control", "")
        assert "Pragma" not in response.headers


def test_rt_s02_public_pages_cacheable_for_anonymous_visitors(client):
    assert "no-store" not in client.get("/products").headers.get("Cache-Control", "")


# --------------------------------------------------------------------------- RT-S12


class _Clock:
    """Moves itsdangerous' clock (used to sign and check session cookies)."""

    def __init__(self):
        self.offset = 0

    def time(self):
        return time.time() + self.offset


@pytest.fixture
def clock(monkeypatch):
    fake = _Clock()
    monkeypatch.setattr("itsdangerous.timed.time", fake)
    return fake


def session_cookie(client):
    cookie = client.get_cookie("session")
    assert cookie is not None
    return cookie.value


def replay(client, value, path="/account/"):
    """Send exactly this session cookie, as an attacker replaying a stolen one would.

    A fresh app context per request: the fixture's long-lived context would otherwise
    let Flask-Login reuse the user cached in flask.g by an earlier request.
    """
    client.set_cookie("session", value)
    with client.application.app_context():
        return client.get(path)


def test_rt_s12_default_idle_timeout_is_30_minutes(app):
    assert app.config["PERMANENT_SESSION_LIFETIME"] == timedelta(minutes=30)
    assert app.config["SESSION_REFRESH_EACH_REQUEST"] is True
    assert app.config["REMEMBER_COOKIE_DURATION"] == app.config["PERMANENT_SESSION_LIFETIME"]
    assert app.config["REMEMBER_COOKIE_HTTPONLY"] is True
    assert app.config["REMEMBER_COOKIE_SAMESITE"] == "Lax"


def test_rt_s12_login_cookie_is_permanent_with_session_lifetime(app, client):
    response = login(client, make_user())
    set_cookie = response.headers["Set-Cookie"]
    assert "HttpOnly" in set_cookie and "SameSite=Lax" in set_cookie
    # Permanent session: the cookie carries an expiry 30 minutes ahead (a browser-session
    # cookie would have none).
    expires = parsedate_to_datetime(set_cookie.split("Expires=")[1].split(";")[0])
    remaining = expires - datetime.now(timezone.utc)
    assert timedelta(minutes=29) < remaining <= timedelta(minutes=30, seconds=5)


def test_rt_s12_expired_session_redirects_to_login(app, client, clock):
    login(client, make_user())
    old_cookie = session_cookie(client)
    assert replay(client, old_cookie).status_code == 200

    clock.offset = 31 * 60  # 31 minutes without any request
    response = replay(client, old_cookie)
    assert response.status_code == 302
    assert response.headers["Location"].startswith("/login")


def test_rt_s12_activity_refreshes_the_idle_timer(app, client, clock):
    login(client, make_user())
    clock.offset = 20 * 60
    assert replay(client, session_cookie(client)).status_code == 200
    refreshed = session_cookie(client)

    clock.offset = 45 * 60  # 45 min after login, but only 25 min after the last request
    assert replay(client, refreshed).status_code == 200


def test_rt_s12_session_minutes_env_controls_lifetime(monkeypatch):
    import importlib

    import app.config as config_module

    monkeypatch.setenv("SESSION_MINUTES", "5")
    try:
        reloaded = importlib.reload(config_module)
        assert reloaded.Config.PERMANENT_SESSION_LIFETIME == timedelta(minutes=5)
    finally:
        monkeypatch.delenv("SESSION_MINUTES", raising=False)
        importlib.reload(config_module)


# --------------------------------------------------------------------------- RT-S20


@pytest.mark.parametrize("env", ["", "production", "staging"])
def test_rt_s20_dev_outbox_refused_outside_development_and_test(app, tmp_path, caplog, env):
    caplog.set_level(logging.INFO)
    app.config.update(TESTING=False, SECURESHOP_ENV=env, MAIL_SERVER="", MAIL_DEV_LOG_ONLY=True)
    app.instance_path = str(tmp_path)
    with app.test_request_context():
        assert send_email("jane@example.com", "Reset", "secret link /reset-password/abc") is False
    assert not (tmp_path / "dev_mail").exists()
    assert "dev_outbox" not in app.extensions
    errors = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(errors) == 1
    message = errors[0].getMessage()
    assert "j***@example.com" in message and "jane@" not in message
    assert all("secret link" not in r.getMessage() for r in caplog.records)


@pytest.mark.parametrize("env", ["development", "test"])
def test_rt_s20_dev_outbox_still_works_in_development_and_test(app, tmp_path, env):
    app.config.update(TESTING=False, SECURESHOP_ENV=env, MAIL_SERVER="", MAIL_DEV_LOG_ONLY=True)
    app.instance_path = str(tmp_path)
    with app.test_request_context():
        send_email("jane@example.com", "Hi", "body")
    assert len(list((tmp_path / "dev_mail").glob("*.txt"))) == 1


def test_rt_s20_reset_request_outside_dev_is_generic_and_writes_nothing(app, client, tmp_path):
    make_user("known@example.com")
    app.config.update(TESTING=False, SECURESHOP_ENV="production", MAIL_SERVER="", MAIL_DEV_LOG_ONLY=True)
    app.instance_path = str(tmp_path)
    known = client.post("/reset-password", data={"email": "known@example.com"}, follow_redirects=True)
    unknown = client.post("/reset-password", data={"email": "nobody@example.com"}, follow_redirects=True)
    assert known.status_code == unknown.status_code == 200
    assert b"If an account exists for that email" in known.data
    assert known.data == unknown.data
    assert not (tmp_path / "dev_mail").exists()
