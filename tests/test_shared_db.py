"""Shared demo database: build-shared-db, use-shared-db, the team seed and the purchases view.

Every test points SHARED_DB_PATH and the local database at tmp_path, so the tracked
database/secureshop_shared.db and instance/secureshop.db are never touched.
"""
import re
import sqlite3
from decimal import Decimal
from pathlib import Path

import pytest  # pyright: ignore[reportMissingImports]
import sqlalchemy as sa
from flask_migrate import downgrade, upgrade
from sqlalchemy import func, select

from app import create_app
from app.cli import DEMO_ACCOUNTS, TEAM_ACCOUNTS, TEAM_PASSWORD
from app.config import TEST_CONFIG
from app.extensions import db
from app.models import CreditLedger, Order, User
from test_checkout import authenticate_checkout_client, make_confirmed_user, make_product

MIGRATIONS_DIR = str(Path(__file__).resolve().parent.parent / "migrations")


def _make_app(tmp_path, *, env="development", local_name="local.db"):
    return create_app({
        **TEST_CONFIG,
        "SECURESHOP_ENV": env,
        "SHARED_DB_PATH": str(tmp_path / "shared.db"),
        "SQLALCHEMY_DATABASE_URI": f"sqlite:///{(tmp_path / local_name).as_posix()}",
    })


@pytest.fixture
def dev_app(tmp_path, preserve_logging):
    app = _make_app(tmp_path)
    with app.app_context():
        yield app
        db.session.remove()
        db.engine.dispose()


def _query(path, sql):
    with sqlite3.connect(path) as conn:
        return conn.execute(sql).fetchall()


def _build(app):
    result = app.test_cli_runner().invoke(args=["build-shared-db"])
    assert result.exit_code == 0, result.output
    return Path(app.config["SHARED_DB_PATH"])


# --- build-shared-db ---------------------------------------------------------

@pytest.mark.parametrize("env", ["", "test", "production"])
def test_build_shared_db_refuses_outside_development(tmp_path, env):
    app = _make_app(tmp_path, env=env)
    with app.app_context():
        result = app.test_cli_runner().invoke(args=["build-shared-db"])
        db.engine.dispose()
    assert result.exit_code != 0
    assert "SECURESHOP_ENV=development" in result.output
    assert not (tmp_path / "shared.db").exists()


def test_build_shared_db_builds_fresh_file_with_team_and_no_orders(dev_app, tmp_path):
    shared = tmp_path / "shared.db"
    shared.write_bytes(b"stale content that must be replaced")

    _build(dev_app)

    assert _query(shared, "SELECT count(*) FROM users") == [(8,)]
    emails = {row[0] for row in _query(shared, "SELECT email FROM users")}
    assert emails == {spec["email"] for spec in DEMO_ACCOUNTS}
    assert _query(shared, "SELECT count(*) FROM orders") == [(0,)]
    assert _query(shared, "SELECT count(*) FROM audit_logs") == [(0,)]
    assert _query(shared, "SELECT count(*) FROM products WHERE stock > 0")[0][0] > 0
    assert _query(shared, "SELECT code FROM coupons") == [("WELCOME10",)]
    assert _query(shared, "SELECT type FROM sqlite_master WHERE name = 'purchases'") == [("view",)]
    assert _query(shared, "SELECT count(*) FROM purchases") == [(0,)]
    assert not (tmp_path / "shared.db.building").exists()


def test_build_shared_db_never_reads_the_local_database(dev_app, tmp_path):
    db.create_all()
    make_confirmed_user(email="local-only@example.com")

    shared = _build(dev_app)

    assert _query(shared, "SELECT count(*) FROM users WHERE email = 'local-only@example.com'") == [(0,)]


# --- use-shared-db -----------------------------------------------------------

def test_use_shared_db_copies_file_and_requires_yes_to_overwrite(dev_app, tmp_path):
    shared = _build(dev_app)
    local = tmp_path / "local.db"
    local.write_bytes(b"")  # an existing local DB
    runner = dev_app.test_cli_runner()

    refused = runner.invoke(args=["use-shared-db"])
    assert refused.exit_code != 0
    assert "--yes" in refused.output
    assert local.read_bytes() == b""

    result = runner.invoke(args=["use-shared-db", "--yes"])
    assert result.exit_code == 0, result.output
    assert db.session.scalar(select(func.count(User.id))) == 8
    assert _query(local, "SELECT count(*) FROM purchases") == [(0,)]
    assert _query(shared, "SELECT version_num FROM alembic_version") == _query(
        local, "SELECT version_num FROM alembic_version")


def test_use_shared_db_migrates_an_outdated_copy(dev_app, tmp_path):
    shared = _build(dev_app)
    with sqlite3.connect(shared) as conn:  # simulate a shared file built before the latest migration
        conn.execute("DROP VIEW purchases")
        conn.execute("UPDATE alembic_version SET version_num = 'c91095437c53'")

    result = dev_app.test_cli_runner().invoke(args=["use-shared-db"])
    assert result.exit_code == 0, result.output
    local = tmp_path / "local.db"
    assert _query(local, "SELECT type FROM sqlite_master WHERE name = 'purchases'") == [("view",)]


def test_use_shared_db_refuses_outside_development(tmp_path):
    app = _make_app(tmp_path, env="test")
    with app.app_context():
        result = app.test_cli_runner().invoke(args=["use-shared-db", "--yes"])
        db.engine.dispose()
    assert result.exit_code != 0
    assert not (tmp_path / "local.db").exists()


# --- purchases view ----------------------------------------------------------

def test_purchases_view_shows_buyer_and_product_after_checkout(dev_app, preserve_logging):
    upgrade(directory=MIGRATIONS_DIR, revision="head")
    user = make_confirmed_user(email="mark@example.com")
    product = make_product(price="10.00", stock=5)
    client = dev_app.test_client()
    authenticate_checkout_client(client, user, product)

    page = client.get("/checkout").data
    paid = client.post("/checkout", data={
        "checkout_quote": re.search(rb'name="checkout_quote" value="([^"]+)"', page).group(1).decode(),
        "idempotency_key": re.search(rb'name="idempotency_key" value="([^"]+)"', page).group(1).decode(),
        "coupon_code": "",
    })
    assert paid.status_code == 302
    order = Order.query.one()

    rows = db.session.execute(sa.text("SELECT * FROM purchases")).mappings().all()
    assert len(rows) == 1
    row = rows[0]
    assert row["user_id"] == user.id
    assert row["product_id"] == product.id
    assert row["quantity"] == 1
    assert Decimal(str(row["unit_price_snapshot"])) == Decimal("10.00")
    assert row["order_id"] == order.id
    assert row["purchased_at"] is not None


def test_purchases_is_a_view_and_downgrade_drops_it(dev_app):
    upgrade(directory=MIGRATIONS_DIR, revision="head")
    inspector = sa.inspect(db.engine)
    assert "purchases" in inspector.get_view_names()
    assert "purchases" not in inspector.get_table_names()

    downgrade(directory=MIGRATIONS_DIR, revision="c91095437c53")
    assert "purchases" not in sa.inspect(db.engine).get_view_names()


# --- team seed ---------------------------------------------------------------

def test_team_seed_creates_confirmed_customers_with_seed_credit(app):
    assert app.test_cli_runner().invoke(args=["seed-dev"]).exit_code == 0
    for spec in TEAM_ACCOUNTS:
        user = db.session.execute(select(User).where(User.email == spec["email"])).scalar_one()
        assert user.is_confirmed and user.role == "customer"
        assert user.credit_balance == Decimal("1000.00")
        assert user.check_password(TEAM_PASSWORD)
        ledger = db.session.execute(select(CreditLedger).where(CreditLedger.user_id == user.id)).scalars().all()
        assert [(row.reason, row.change) for row in ledger] == [("seed", Decimal("1000.00"))]


def test_team_seed_is_idempotent(app):
    runner = app.test_cli_runner()
    assert runner.invoke(args=["seed-dev"]).exit_code == 0
    hashes = dict(db.session.execute(select(User.email, User.password_hash)).all())

    second = runner.invoke(args=["seed-dev"])
    assert second.exit_code == 0, second.output

    assert db.session.scalar(select(func.count(User.id))) == 8
    assert db.session.scalar(select(func.count(CreditLedger.id))) == 7
    assert dict(db.session.execute(select(User.email, User.password_hash)).all()) == hashes
