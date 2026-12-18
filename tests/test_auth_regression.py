"""Integrated auth regression on a freshly migrated database.

The rest of the auth suite builds tables with db.create_all(). These tests run
the real Alembic chain ("upgrade head") once, copy the resulting SQLite file for
each test, and drive the merged application through the test client the way a
browser would: real routes, real dev outbox, real session cookies. They exist to
catch a merge elsewhere in the app that weakens authentication.

Evidence for each check is recorded in docs/auth_regression.md.
"""
import re
import shutil
from pathlib import Path

import pytest  # pyright: ignore[reportMissingImports]
import sqlalchemy as sa
from flask_migrate import upgrade

from app import create_app
from app.config import TEST_CONFIG
from app.extensions import db
from app.models.user import User

from conftest import preserved_logging

MIGRATIONS_DIR = str(Path(__file__).resolve().parent.parent / "migrations")

PASSWORD = "correct-horse-battery-staple"
NEW_PASSWORD = "purple-elephant-sings-opera"
EMAIL = "regress@example.com"

GENERIC_REGISTER = b"If this email can be used, you will receive a confirmation email."
BAD_LOGIN = b"Invalid email or password."
UNCONFIRMED = b"Please confirm your email before logging in."
RESET_INVALID = b"This password reset link is invalid or has expired."


# ---------------------------------------------------------------- fixtures
def _app_for(db_file, **overrides):
    return create_app({**TEST_CONFIG, "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file.as_posix()}", **overrides})


@pytest.fixture(scope="module")
def migrated_template(tmp_path_factory):
    """One SQLite file built only by `upgrade head`, reused as a template."""
    db_file = tmp_path_factory.mktemp("migrated") / "template.db"
    app = _app_for(db_file)
    with preserved_logging(), app.app_context():
        upgrade(directory=MIGRATIONS_DIR, revision="head")
        db.session.remove()
        db.engine.dispose()
    return db_file


@pytest.fixture
def make_app(migrated_template, tmp_path):
    """Return a factory: a new app on a private copy of the migrated database."""
    apps = []

    def factory(**overrides):
        db_file = tmp_path / f"app{len(apps)}.db"
        shutil.copyfile(migrated_template, db_file)
        app = _app_for(db_file, **overrides)
        apps.append(app)
        return app

    yield factory
    for app in apps:
        with app.app_context():
            db.session.remove()
            db.engine.dispose()


@pytest.fixture
def app(make_app):
    return make_app()


# ---------------------------------------------------------------- helpers
def outbox(app):
    return app.extensions.setdefault("dev_outbox", [])


def last_link(app, prefix):
    bodies = " ".join(m["body"] for m in outbox(app))
    links = re.findall(rf"http://localhost({re.escape(prefix)}\S+)", bodies)
    return links[-1] if links else None


def register(client, email=EMAIL, password=PASSWORD, **extra):
    data = {"name": "Regress", "email": email, "password": password, "confirm_password": password}
    data.update(extra)
    return client.post("/register", data=data)


def login(client, email=EMAIL, password=PASSWORD, **kw):
    return client.post("/login", data={"email": email, "password": password}, **kw)


def logged_in(client):
    return b"Log out" in client.get("/").data


def db_user(app, email=EMAIL):
    with app.app_context():
        user = db.session.execute(db.select(User).filter_by(email=email)).scalar_one()
        db.session.expunge(user)
        return user


def confirmed_user(app, client, email=EMAIL):
    register(client, email=email)
    client.get(last_link(app, "/confirm/"))
    return db_user(app, email)


def request_reset(app, client, email=EMAIL):
    outbox(app).clear()
    client.post("/reset-password", data={"email": email})
    return last_link(app, "/reset-password/")


def set_password(client, path, password=NEW_PASSWORD):
    return client.post(path, data={"password": password, "confirm_password": password})


def csrf_token(html):
    match = re.search(rb'name="csrf_token"[^>]*value="([^"]+)"', html) or re.search(
        rb'value="([^"]+)"[^>]*name="csrf_token"', html
    )
    assert match, "no CSRF token in page"
    return match.group(1).decode()


# ---------------------------------------------------------------- schema baseline
def test_fresh_migration_has_auth_columns(app):
    with app.app_context():
        cols = {c["name"] for c in sa.inspect(db.engine).get_columns("users")}
    assert {"email", "password_hash", "confirmed_at", "role", "session_version", "reset_nonce"} <= cols


# ---------------------------------------------------------------- register / confirm / login
def test_register_outbox_unconfirmed_refused_confirm_then_login(app):
    client = app.test_client()

    r = register(client)
    assert r.status_code == 302
    assert GENERIC_REGISTER in client.get("/").data

    msgs = [m for m in outbox(app) if m["to"] == EMAIL]
    assert len(msgs) == 1 and "Confirm your SecureShop account" == msgs[0]["subject"]
    confirm_path = last_link(app, "/confirm/")
    assert confirm_path

    r = login(client)
    assert r.status_code == 200 and UNCONFIRMED in r.data
    assert not logged_in(client)

    r = client.get(confirm_path)
    assert r.status_code == 200 and b"has been confirmed" in r.data
    assert db_user(app).confirmed_at is not None

    r = login(client)
    assert r.status_code == 302 and r.headers["Location"] == "/"
    assert logged_in(client)


def test_wrong_email_and_wrong_password_same_message(app):
    confirmed_user(app, app.test_client())
    r1 = login(app.test_client(), password="wrong-password-here")
    r2 = login(app.test_client(), email="nobody@example.com")
    assert r1.status_code == r2.status_code == 200
    assert BAD_LOGIN in r1.data and BAD_LOGIN in r2.data
    assert UNCONFIRMED not in r1.data
    # Apart from the echoed email in the form, the two pages are byte-identical.
    assert r1.data.replace(EMAIL.encode(), b"X") == r2.data.replace(b"nobody@example.com", b"X")


def test_sixth_login_in_a_minute_is_429(make_app):
    app = make_app(RATELIMIT_ENABLED=True)
    client = app.test_client()
    codes = [login(client, password="wrong-password-here").status_code for _ in range(6)]
    assert codes == [200] * 5 + [429]


# ---------------------------------------------------------------- password reset
def test_reset_link_works_once_second_use_fails(app):
    client = app.test_client()
    confirmed_user(app, client)
    path = request_reset(app, client)

    assert set_password(client, path).status_code == 302
    assert db_user(app).reset_nonce is None

    r = set_password(client, path, password="another-strong-passphrase")
    assert r.status_code == 400 and RESET_INVALID in r.data
    with app.app_context():
        assert db.session.get(User, db_user(app).id).check_password(NEW_PASSWORD)


def test_newer_reset_link_kills_older_one(app):
    client = app.test_client()
    confirmed_user(app, client)
    older = request_reset(app, client)
    newer = request_reset(app, client)
    assert older != newer

    r = set_password(client, older)
    assert r.status_code == 400 and RESET_INVALID in r.data
    assert set_password(client, newer).status_code == 302


def test_expired_reset_link_fails(app):
    client = app.test_client()
    confirmed_user(app, client)
    path = request_reset(app, client)
    app.config["RESET_TOKEN_MAX_AGE"] = -1  # every issued token is now older than the limit

    r = set_password(client, path)
    assert r.status_code == 400 and RESET_INVALID in r.data
    with app.app_context():
        assert db.session.get(User, db_user(app).id).check_password(PASSWORD)


def test_old_session_logged_out_after_password_reset(app):
    victim_browser = app.test_client()
    confirmed_user(app, victim_browser)
    login(victim_browser)
    assert victim_browser.get("/account/").status_code == 200

    other_browser = app.test_client()
    path = request_reset(app, other_browser)
    assert set_password(other_browser, path).status_code == 302
    assert db_user(app).session_version == 1

    r = victim_browser.get("/account/")
    assert r.status_code == 302 and "/login" in r.headers["Location"]
    assert not logged_in(victim_browser)


# ---------------------------------------------------------------- redirects / logout
@pytest.mark.parametrize("target", ["https://evil.com", "//evil.com", "/\\evil.com"])
def test_external_next_goes_home(app, target):
    client = app.test_client()
    confirmed_user(app, client)
    r = login(client, query_string={"next": target})
    assert r.status_code == 302 and r.headers["Location"] == "/"


def test_logout_is_post_and_csrf_only(make_app):
    app = make_app(WTF_CSRF_ENABLED=True)
    client = app.test_client()

    token = csrf_token(client.get("/register").data)
    register(client, csrf_token=token)
    client.get(last_link(app, "/confirm/"))
    token = csrf_token(client.get("/login").data)
    r = client.post("/login", data={"email": EMAIL, "password": PASSWORD, "csrf_token": token})
    assert r.status_code == 302
    assert logged_in(client)

    assert client.get("/logout").status_code == 405
    assert logged_in(client)

    assert client.post("/logout").status_code == 400  # logged in, no token
    assert client.post("/logout", data={"csrf_token": "forged"}).status_code == 400
    assert logged_in(client)

    token = csrf_token(client.get("/").data)
    assert client.post("/logout", data={"csrf_token": token}).status_code == 302
    assert not logged_in(client)


# ---------------------------------------------------------------- mass assignment / hashing
def test_extra_role_and_credit_fields_ignored_on_register(app):
    client = app.test_client()
    register(
        client,
        role="admin",
        credit_balance="1000000",
        confirmed_at="2020-01-01",
        session_version="99",
        is_admin="1",
    )
    user = db_user(app)
    assert user.role == "customer"
    assert str(user.credit_balance) == "0.00"
    assert user.confirmed_at is None
    assert user.session_version == 0


def test_passwords_stored_only_as_argon2id(app):
    client = app.test_client()
    confirmed_user(app, client)
    register(client, email="second@example.com", password="another-strong-passphrase")
    path = request_reset(app, client)
    set_password(client, path)  # a reset must also write an Argon2id hash

    with app.app_context():
        hashes = db.session.execute(sa.text("SELECT password_hash FROM users")).scalars().all()
    assert len(hashes) == 2
    for h in hashes:
        assert h.startswith("$argon2id$")
        assert PASSWORD not in h and NEW_PASSWORD not in h

