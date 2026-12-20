"""The cart page must HTML-escape product names (stored XSS)."""
from decimal import Decimal

from app.extensions import db
from app.models import Product


def test_cart_page_escapes_product_name(app, client):
    p = Product(sku="XSS-1", name="<script>alert(1)</script>", description="", price=Decimal("5.00"), stock=5)
    db.session.add(p)
    db.session.commit()
    client.post(f"/cart/add/{p.id}", data={"quantity": "1"})
    page = client.get("/cart").get_data(as_text=True)
    assert "<script>alert(1)</script>" not in page
    assert "&lt;script&gt;" in page