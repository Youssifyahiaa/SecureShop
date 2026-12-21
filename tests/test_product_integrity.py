"""Product model integrity: the database itself must reject bad prices, bad stock and duplicate SKUs."""
from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import Product


def make_product(sku="INT-1", price="10.00", stock=5):
    return Product(sku=sku, name="Item", description="", price=Decimal(price), stock=stock)


def assert_rejected(product):
    db.session.add(product)
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_valid_product_is_accepted(app):
    db.session.add(make_product())
    db.session.commit()
    assert Product.query.count() == 1


def test_negative_price_rejected(app):
    assert_rejected(make_product(price="-0.01"))
    assert Product.query.count() == 0


def test_negative_stock_rejected(app):
    assert_rejected(make_product(stock=-1))
    assert Product.query.count() == 0


def test_zero_price_and_zero_stock_allowed(app):
    db.session.add(make_product(price="0.00", stock=0))
    db.session.commit()
    assert Product.query.count() == 1


def test_duplicate_sku_rejected(app):
    db.session.add(make_product(sku="DUP-1"))
    db.session.commit()
    assert_rejected(make_product(sku="DUP-1"))
    assert Product.query.count() == 1