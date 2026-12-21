"""flask --app app seed-dev: development-only, idempotent demo accounts."""
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app import create_app
from app.cli import DEMO_ACCOUNTS, DEMO_ADMIN, DEMO_CUSTOMER
from app.config import TEST_CONFIG
from app.extensions import db
from app.models import CreditLedger, User


def _users():
    return db.session.execute(select(User).order_by(User.email)).scalars().all()


def _by_email(email):
    return db.session.execute(select(User).where(User.email == email)).scalar_one()


@pytest.fixture
def production_like_app():
    """TESTING off and SECURESHOP_ENV unset: what a real deployment looks like."""
    app = create_app({**TEST_CONFIG, "TESTING": False, "SECURESHOP_ENV": ""})
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


def test_refuses_without_secureshop_env(production_like_app):
    result = production_like_app.test_cli_runner().invoke(args=["seed-dev"])
    assert result.exit_code != 0
    assert "SECURESHOP_ENV=development" in result.output
    assert db.session.scalar(select(func.count(User.id))) == 0
    assert db.session.scalar(select(func.count(CreditLedger.id))) == 0


def test_runs_when_secureshop_env_is_development():
    app = create_app({**TEST_CONFIG, "TESTING": False, "SECURESHOP_ENV": "development"})
    with app.app_context():
        db.create_all()
        try:
            result = app.test_cli_runner().invoke(args=["seed-dev"])
            assert result.exit_code == 0, result.output
            assert len(_users()) == len(DEMO_ACCOUNTS) == 8
        finally:
            db.session.remove()
            db.drop_all()


def test_creates_confirmed_accounts_with_roles(app):
    result = app.test_cli_runner().invoke(args=["seed-dev"])
    assert result.exit_code == 0, result.output

    customer = _by_email(DEMO_CUSTOMER["email"])
    admin = _by_email(DEMO_ADMIN["email"])
    assert customer.is_confirmed and admin.is_confirmed
    assert customer.role == "customer" and not customer.is_admin
    assert admin.role == "admin" and admin.is_admin
    assert admin.credit_balance == Decimal("0.00")
    assert "DEMO-ONLY" in result.output and "production" in result.output


def test_customer_credit_is_backed_by_one_seed_ledger_row(app):
    app.test_cli_runner().invoke(args=["seed-dev"])
    customer = _by_email(DEMO_CUSTOMER["email"])
    admin = _by_email(DEMO_ADMIN["email"])

    assert customer.credit_balance == Decimal("100.00")
    rows = db.session.execute(select(CreditLedger).where(CreditLedger.user_id == customer.id)).scalars().all()
    assert len(rows) == 1
    assert rows[0].reason == "seed"
    assert rows[0].change == Decimal("100.00")
    assert rows[0].balance_after == Decimal("100.00")
    assert rows[0].order_id is None
    assert db.session.scalar(select(func.count(CreditLedger.id)).where(CreditLedger.user_id == admin.id)) == 0


def test_passwords_stored_only_as_argon2id_hashes(app):
    app.test_cli_runner().invoke(args=["seed-dev"])
    for spec in (DEMO_CUSTOMER, DEMO_ADMIN):
        user = _by_email(spec["email"])
        assert user.password_hash.startswith("$argon2id$")
        assert spec["password"] not in user.password_hash
        assert user.check_password(spec["password"])
        assert not user.check_password(spec["password"] + "x")


def test_demo_customer_can_log_in(app, client):
    app.test_cli_runner().invoke(args=["seed-dev"])
    response = client.post(
        "/login",
        data={"email": DEMO_CUSTOMER["email"], "password": DEMO_CUSTOMER["password"]},
    )
    assert response.status_code == 302


def test_running_twice_creates_no_duplicates(app):
    runner = app.test_cli_runner()
    assert runner.invoke(args=["seed-dev"]).exit_code == 0
    first_hashes = {u.email: u.password_hash for u in _users()}

    second = runner.invoke(args=["seed-dev"])
    assert second.exit_code == 0, second.output
    assert "already exists" in second.output

    users = _users()
    assert len(users) == 8  # demo customer, demo admin and six team accounts
    assert {u.email: u.password_hash for u in users} == first_hashes
    assert db.session.scalar(select(func.count(CreditLedger.id))) == 7  # everyone but the admin
    assert _by_email(DEMO_CUSTOMER["email"]).credit_balance == Decimal("100.00")


def test_demo_products_seeded_once(app):
    from app.models import Product

    runner = app.test_cli_runner()
    runner.invoke(args=["seed-dev"])
    count = db.session.scalar(select(func.count(Product.id)))
    assert count > 0
    runner.invoke(args=["seed-dev"])
    assert db.session.scalar(select(func.count(Product.id))) == count


def test_placeholder_secret_key_is_refused():
    with pytest.raises(RuntimeError, match="placeholder"):
        create_app({**TEST_CONFIG, "SECRET_KEY": "replace-with-a-long-random-value"})


def test_demo_coupon_seeded_once(app):
    from app.models import Coupon

    runner = app.test_cli_runner()
    first = runner.invoke(args=["seed-dev"])
    assert "coupons: 1 added" in first.output
    second = runner.invoke(args=["seed-dev"])
    assert "coupons: 0 added" in second.output

    codes = db.session.execute(select(Coupon.code)).scalars().all()
    assert codes == ["WELCOME10"]


def test_seed_dev_refuses_coupons_outside_development(production_like_app):
    from app.models import Coupon

    result = production_like_app.test_cli_runner().invoke(args=["seed-dev"])
    assert result.exit_code != 0
    assert db.session.scalar(select(func.count(Coupon.id))) == 0


@pytest.mark.parametrize("account", [DEMO_CUSTOMER, DEMO_ADMIN], ids=["customer", "admin"])
def test_demo_emails_pass_the_forms_email_validator(app, account):
    """The seeded demo emails must pass the same Email() validator the forms use.

    email-validator rejects reserved domains such as .local, which once made the
    demo customer unable to use the newsletter form.
    """
    from app.promotions.forms import NewsletterForm

    with app.test_request_context():
        form = NewsletterForm(meta={"csrf": False}, data={"email": account["email"]})
        assert form.validate(), form.errors


def test_old_local_demo_domain_is_rejected_by_the_validator(app):
    """Guards the reason for the change: .local addresses fail validation."""
    from app.promotions.forms import NewsletterForm

    with app.test_request_context():
        form = NewsletterForm(meta={"csrf": False}, data={"email": "customer@secureshop.local"})
        assert not form.validate()
        assert "email" in form.errors
