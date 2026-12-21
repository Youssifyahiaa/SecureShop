"""SecureShop application factory.

Run (development only):   flask --app app run --debug
Tests:                    python -m pytest -q
"""
import logging
import os

from flask import Flask

from .config import PLACEHOLDER_SECRET_KEY, Config

# The seven feature blueprints. Each package app/<name>/__init__.py exposes `bp`.
# Owners: auth = Youssef, catalog/cart = Mark, promotions = Ali,
#         account/admin = Sandy, checkout = Askar. Edit your own package only.
FEATURE_BLUEPRINTS = ("auth", "catalog", "cart", "promotions", "checkout", "account", "admin")


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)

    # 1) Load configuration (environment first, then test overrides).
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)
    if not app.config.get("SECRET_KEY"):
        raise RuntimeError("SECRET_KEY is not set. Copy .env.example to .env and set a random value.")
    if app.config["SECRET_KEY"] == PLACEHOLDER_SECRET_KEY:
        raise RuntimeError("SECRET_KEY is still the .env.example placeholder. Replace it with a random value.")

    app.logger.setLevel(logging.INFO)  # so the "[DEV MAIL] saved for ..." lines reach the server log

    os.makedirs(app.instance_path, exist_ok=True)

    # 2) Initialise extensions (imported here to avoid circular imports).
    from .extensions import csrf, db, limiter, login_manager, migrate

    from . import models  # noqa: F401  (registers tables for migrations)

    db.init_app(app)
    migrate.init_app(app, db)
    csrf.init_app(app)
    login_manager.init_app(app)
    limiter.init_app(app)

    # 3) Register blueprints: the home page plus the seven features.
    from importlib import import_module

    from .main import bp as main_bp

    app.register_blueprint(main_bp)
    for name in FEATURE_BLUEPRINTS:
        module = import_module(f"{__name__}.{name}")
        app.register_blueprint(module.bp)

    # 4) Safe error pages (no tracebacks or internal details shown to users).
    from .errors import register_error_handlers

    register_error_handlers(app)

    # 5) Security headers and no-store caching on every response (RT-S02, RT-S03).
    from .security_headers import register_security_headers

    register_security_headers(app)

    # 6) Developer CLI commands (flask --app app seed-dev).
    from .cli import register_cli

    register_cli(app)

    return app
