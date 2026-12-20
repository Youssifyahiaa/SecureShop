"""CSRF must block cart update and remove (not only add) when no token is sent."""
import pytest

from app import create_app
from app.config import TEST_CONFIG
from app.extensions import db
from app.models import Product


@pytest.mark.parametrize("action", ["update", "remove"])
def test_csrf_blocks_cart_update_and_remove_without_token(action):
    config = dict(TEST_CONFIG, WTF_CSRF_ENABLED=True)
    csrf_app = create_app(config)
    with csrf_app.app_context():
        db.create_all()
        from decimal import Decimal

        p = Product(sku="CSRF-1", name="Mug", description="", price=Decimal("10.00"), stock=10)
        db.session.add(p)
        db.session.commit()
        client = csrf_app.test_client()
        with client.session_transaction() as sess:
            sess["cart"] = {str(p.id): 2}
        resp = client.post(f"/cart/{action}/{p.id}", data={"quantity": "5"})
        assert resp.status_code == 400
        with client.session_transaction() as sess:
            assert sess.get("cart") == {str(p.id): 2}
        db.session.remove()