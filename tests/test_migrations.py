"""Migration chain tests.

The rest of the suite builds tables with db.create_all() on an in-memory
database, so it never runs the migrations. These tests run the real Alembic
chain ("upgrade head") on a fresh SQLite file, the way `flask --app app db
upgrade` does on a new clone. A migration that only works on someone's
existing database (for example one that re-creates a table an earlier
revision already made) fails here.
"""
import logging
from pathlib import Path

import pytest  # pyright: ignore[reportMissingImports]
import sqlalchemy as sa
from alembic.script import ScriptDirectory
from flask_migrate import upgrade

from app import create_app
from app.config import TEST_CONFIG
from app.extensions import db, migrate

MIGRATIONS_DIR = str(Path(__file__).resolve().parent.parent / "migrations")


@pytest.fixture
def preserve_logging():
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
    yield
    root.setLevel(saved_root[0])
    root.handlers[:] = saved_root[1]
    for name, (disabled, level, handlers, propagate) in saved.items():
        lg = logging.getLogger(name)
        lg.disabled, lg.propagate = disabled, propagate
        lg.setLevel(level)
        lg.handlers[:] = handlers


@pytest.fixture
def file_app(tmp_path):
    db_file = tmp_path / "fresh.db"
    assert not db_file.exists()
    app = create_app({**TEST_CONFIG, "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file.as_posix()}"})
    with app.app_context():
        yield app
        db.session.remove()
        db.engine.dispose()


def _script_directory(app):
    config = migrate.get_config(directory=MIGRATIONS_DIR)
    return ScriptDirectory.from_config(config)


def test_exactly_one_migration_head(file_app):
    heads = _script_directory(file_app).get_heads()
    assert len(heads) == 1, f"expected one migration head, found {heads}"


def test_upgrade_head_on_fresh_database_creates_every_model_table(file_app, preserve_logging):
    upgrade(directory=MIGRATIONS_DIR, revision="head")  # raises if any revision fails

    inspector = sa.inspect(db.engine)

    with db.engine.connect() as conn:
        version = conn.execute(sa.text("SELECT version_num FROM alembic_version")).scalar_one()
    assert version == _script_directory(file_app).get_current_head()

    missing_tables = []
    missing_columns = {}
    for table in db.metadata.sorted_tables:
        if not inspector.has_table(table.name):
            missing_tables.append(table.name)
            continue
        present = {col["name"] for col in inspector.get_columns(table.name)}
        absent = sorted({col.name for col in table.columns} - present)
        if absent:
            missing_columns[table.name] = absent

    assert not missing_tables, f"tables defined in models but not created by migrations: {missing_tables}"
    assert not missing_columns, f"columns defined in models but not created by migrations: {missing_columns}"
