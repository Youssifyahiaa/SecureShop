import contextlib
import logging

import pytest  # pyright: ignore[reportMissingImports]

from app import create_app
from app.config import TEST_CONFIG
from app.extensions import db


@pytest.fixture
def app():
    app = create_app(dict(TEST_CONFIG))
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


@contextlib.contextmanager
def preserved_logging():
    """migrations/env.py calls logging.config.fileConfig(), which disables
    every logger that already exists and replaces the root handlers. Restore
    the previous state so later tests (caplog) are unaffected."""
    root = logging.getLogger()
    saved_root = (root.level, list(root.handlers))
    saved = {
        name: (lg.disabled, lg.level, list(lg.handlers), lg.propagate)
        for name, lg in logging.Logger.manager.loggerDict.items()
        if isinstance(lg, logging.Logger)
    }
    try:
        yield
    finally:
        root.setLevel(saved_root[0])
        root.handlers[:] = saved_root[1]
        for name, (disabled, level, handlers, propagate) in saved.items():
            lg = logging.getLogger(name)
            lg.disabled, lg.propagate = disabled, propagate
            lg.setLevel(level)
            lg.handlers[:] = handlers


@pytest.fixture
def preserve_logging():
    with preserved_logging():
        yield
