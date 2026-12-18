"""Developer CLI commands.

    flask --app app seed-dev          # demo accounts, products and coupons (development only)
    flask --app app build-shared-db   # rebuild database/secureshop_shared.db from scratch (DB owner only)
    flask --app app use-shared-db     # copy the shared demo DB to your local database and migrate it

Every command refuses to run unless SECURESHOP_ENV=development (seed-dev also runs in
TESTING mode), so none of them can plant known passwords or overwrite a database in a
real deployment.
"""
import os
import shutil
from datetime import datetime, timezone
from decimal import Decimal
from importlib import import_module
from pathlib import Path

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
    "email": "customer@example.com",
    "name": "Demo Customer",
    "password": "Customer-Demo-Pass-2026!",
    "role": "customer",
    "credit": Decimal("100.00"),
}
DEMO_ADMIN = {
    "email": "admin@example.com",
    "name": "Demo Admin",
    "password": "Admin-Demo-Pass-2026!",
    "role": "admin",
    "credit": Decimal("0.00"),
}

# One confirmed customer per team member, so shared-DB purchases read as "Mark bought X".
TEAM_PASSWORD = "Team-Demo-Pass-2026!"
TEAM_ACCOUNTS = tuple(
    {
        "email": f"{first.lower()}@example.com",
        "name": first,
        "password": TEAM_PASSWORD,
        "role": "customer",
        "credit": Decimal("1000.00"),
    }
    for first in ("Youssef", "Mark", "Askar", "Sandy", "Ali", "Saif")
)

DEMO_ACCOUNTS = (DEMO_CUSTOMER, DEMO_ADMIN, *TEAM_ACCOUNTS)

# The shared demo DB is tracked in Git; the app itself always runs on its own local DB.
SHARED_DB_RELATIVE = Path("database") / "secureshop_shared.db"


def _project_root(app):
    return Path(app.root_path).parent


def _migrations_dir(app):
    return str(_project_root(app) / "migrations")


def _shared_db_path(app):
    # SHARED_DB_PATH is only overridden by the tests, so they never touch the tracked file.
    override = app.config.get("SHARED_DB_PATH")
    return Path(override) if override else _project_root(app) / SHARED_DB_RELATIVE


def _seeding_allowed(app):
    return bool(app.config.get("TESTING")) or app.config.get("SECURESHOP_ENV") == "development"


def _require_development(app, command):
    if app.config.get("SECURESHOP_ENV") != "development":
        raise click.ClickException(
            f"{command} only runs in development. Set SECURESHOP_ENV=development in .env "
            "(never in production) and try again."
        )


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


def seed_demo_data():
    """Idempotently add demo accounts, products and coupons to the current app's database."""
    created = {spec["email"]: _ensure_account(spec) for spec in DEMO_ACCOUNTS}
    db.session.commit()
    products_added = _seed_products()
    coupons_added = seed_demo_coupons()
    return created, products_added, coupons_added


def _echo_seed_summary(created, products_added, coupons_added):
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
    _echo_seed_summary(*seed_demo_data())


def _sqlite_file(uri):
    """Return the file path of a sqlite:/// URI, or None for anything else (or :memory:)."""
    prefix = "sqlite:///"
    if not uri.startswith(prefix):
        return None
    path = uri[len(prefix):].split("?", 1)[0]
    return None if path in ("", ":memory:") else path


def _remove_sqlite_files(path):
    for candidate in (path, *(Path(f"{path}{suffix}") for suffix in ("-journal", "-wal", "-shm"))):
        Path(candidate).unlink(missing_ok=True)


@click.command("build-shared-db")
@with_appcontext
def build_shared_db_command():
    """Rebuild database/secureshop_shared.db from scratch: migrations + demo seed only.

    Never copies the local database, so audit logs, request counters, orders and any
    other test activity can never end up in the committed file.
    """
    from flask_migrate import upgrade

    from app import create_app

    app = current_app._get_current_object()
    _require_development(app, "build-shared-db")

    target = _shared_db_path(app)
    target.parent.mkdir(parents=True, exist_ok=True)
    building = target.with_name(target.name + ".building")
    _remove_sqlite_files(building)

    # A separate app instance bound to the new file, so the local database is never opened.
    shared_app = create_app({
        "SECRET_KEY": app.config["SECRET_KEY"],
        "SECURESHOP_ENV": "development",
        "SQLALCHEMY_DATABASE_URI": f"sqlite:///{building.resolve().as_posix()}",
    })
    with shared_app.app_context():
        try:
            upgrade(directory=_migrations_dir(shared_app), revision="head")
            summary = seed_demo_data()
        finally:
            db.session.remove()
            db.engine.dispose()

    os.replace(building, target)
    _remove_sqlite_files(building)  # stray journal files, if any

    created, products_added, coupons_added = summary
    click.echo(f"Built {target} from migrations + demo seed (no local data copied).")
    click.echo(f"  accounts: {sum(created.values())}  products: {products_added}  coupons: {coupons_added}")
    click.echo("Commit it only if you are the DB owner, and only straight after this command.")


@click.command("use-shared-db")
@click.option("--yes", is_flag=True, help="Overwrite the local database if it already exists.")
@with_appcontext
def use_shared_db_command(yes):
    """Replace your local database with a copy of database/secureshop_shared.db, then migrate it."""
    from flask_migrate import upgrade

    app = current_app._get_current_object()
    _require_development(app, "use-shared-db")

    source = _shared_db_path(app)
    if not source.is_file():
        raise click.ClickException(f"{source} not found. Run git pull first.")

    local = _sqlite_file(app.config["SQLALCHEMY_DATABASE_URI"])
    if local is None:
        raise click.ClickException("use-shared-db only works when the app uses a SQLite file database.")
    # Same resolution Flask-SQLAlchemy uses: relative SQLite paths live in instance/.
    target = Path(local) if os.path.isabs(local) else Path(app.instance_path) / local
    if target.resolve() == source.resolve():
        raise click.ClickException("The local database must not be the tracked shared file.")
    if target.exists() and not yes:
        raise click.ClickException(
            f"{target} already exists and would be overwritten (local orders and test data are lost). "
            "Re-run with --yes to replace it."
        )

    db.session.remove()
    db.engine.dispose()  # release the file before replacing it (needed on Windows)
    target.parent.mkdir(parents=True, exist_ok=True)
    _remove_sqlite_files(target)
    shutil.copyfile(source, target)
    click.echo(f"Copied {source} -> {target}")

    # Bring the copy up to date if the shared file is older than the migrations you pulled.
    upgrade(directory=_migrations_dir(app), revision="head")
    click.echo("Local database migrated to head. Start the app with: flask --app app run")


def register_cli(app):
    app.cli.add_command(seed_dev_command)
    app.cli.add_command(build_shared_db_command)
    app.cli.add_command(use_shared_db_command)
