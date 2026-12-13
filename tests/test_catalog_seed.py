"""Catalog seed: idempotent (running it twice adds nothing the second time)."""
from sqlalchemy import func, select

from app.catalog.seed import SEED_PRODUCTS, seed_products
from app.extensions import db
from app.models.product import Product


def test_seed_products_is_idempotent(app):
    first = seed_products()
    second = seed_products()

    assert first == len(SEED_PRODUCTS)
    assert second == 0
    count = db.session.execute(select(func.count()).select_from(Product)).scalar_one()
    assert count == len(SEED_PRODUCTS)