"""Developer CLI commands.

    flask --app app seed-dev     # demo accounts, products and coupons (development only)

The command refuses to run unless SECURESHOP_ENV=development (or the app is in
TESTING mode), so it can never plant known passwords in a real deployment.
"""
from datetime import datetime, timezone
from decimal import Decimal
from importlib import import_module

import click
from flask import current_app
from flask.cli import with_appcontext
from sqlalchemy import select

from app.auth.forms import COMMON_PASSWORDS, MAX_PASSWORD_LENGTH, MIN_PASSWORD_LENGTH
from app.extensions import db
from app.models import CreditLedger, User
from app.promotions.seed import seed_demo_coupons

# Demo-only credentials. Published in the README on purpose: never reuse them anywhere.
DEMO_CUSTOMER = {
    "email": "customer@secureshop.local",
    "name": "Demo Customer",
    "password": "Customer-Demo-Pass-2026!",
    "role": "customer",
    "credit": Decimal("100.00"),
}
DEMO_ADMIN = {
    "email": "admin@secureshop.local",
    "name": "Demo Admin",
    "password": "Admin-Demo-Pass-2026!",
    "role": "admin",
    "credit": Decimal("0.00"),
}
DEMO_ACCOUNTS = (DEMO_CUSTOMER, DEMO_ADMIN)


def _seeding_allowed(app):
    return bool(app.config.get("TESTING")) or app.config.get("SECURESHOP_ENV") == "development"


def _check_policy(password):
    """Demo passwords must satisfy the same policy as real registrations."""
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        raise click.ClickException("Demo password violates the length policy.")
    if password.lower() in COMMON_PASSWORDS:
        raise click.ClickException("Demo password is on the common-password list.")


def _ensure_account(spec):
    """Create a confirmed account if its email is not taken. Return True if created."""
    existing = db.session.execute(select(User.id).where(User.email == spec["email"])).scalar_one_or_none()
    if existing is not None:
        return False
    _check_policy(spec["password"])
    user = User(
        name=spec["name"],
        email=spec["email"],
        role=spec["role"],
        credit_balance=spec["credit"],
        confirmed_at=datetime.now(timezone.utc),
    )
    user.set_password(spec["password"])  # Argon2id
    db.session.add(user)
    if spec["credit"] > 0:
        # Every credit change goes through the ledger, including the seed balance.
        db.session.add(
            CreditLedger(user=user, change=spec["credit"], balance_after=spec["credit"], reason="seed")
        )
    return True


def _seed_products():
    """Call the catalog's own seeder if it exists (owned by the catalog team)."""
    try:
        module = import_module("app.catalog.seed")
    except ImportError:
        return None
    seeder = getattr(module, "seed_products", None)
    return seeder() if callable(seeder) else None


@click.command("seed-dev")
@with_appcontext
def seed_dev_command():
    """Create demo accounts and demo products (development only, idempotent)."""
    app = current_app._get_current_object()
    if not _seeding_allowed(app):
        raise click.ClickException(
            "seed-dev only runs in development. Set SECURESHOP_ENV=development in .env "
            "(never in production) and try again."
        )

    created = {spec["email"]: _ensure_account(spec) for spec in DEMO_ACCOUNTS}
    db.session.commit()
    products_added = _seed_products()
    coupons_added = seed_demo_coupons()

    click.echo("SecureShop demo data")
    for spec in DEMO_ACCOUNTS:
        state = "created" if created[spec["email"]] else "already exists, left unchanged"
        click.echo(f"  {spec['role']:<9} {spec['email']:<27} password: {spec['password']}  ({state})")
    if products_added is None:
        click.echo("  products: catalog seeder not available, skipped")
    else:
        click.echo(f"  products: {products_added} added")
    click.echo(f"  coupons: {coupons_added} added (demo code WELCOME10: 10% off, max 10 uses)")
    click.echo(
        "WARNING: these are DEMO-ONLY accounts with published passwords. Never reuse these "
        "passwords and never run seed-dev against a production database."
    )


def register_cli(app):
    app.cli.add_command(seed_dev_command)
