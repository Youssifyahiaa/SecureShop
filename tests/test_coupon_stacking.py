"""RT-S11: coupon replacement and stacking prevention.

Owner: Ali (promotions)

SecureShop allows one coupon per order. The checkout keeps a single coupon
slot in the session, the signed quote carries exactly one coupon code, and
coupon_redemptions.order_id is unique. These regression tests prove that
changing, repeating or duplicating the coupon never accumulates discounts:
one effective coupon, the server-calculated total, and at most one redemption
record per order.
"""

import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from werkzeug.datastructures import MultiDict
from sqlalchemy import func, select

from app.extensions import db
from app.models import Coupon, CouponRedemption, Order, Product, User

PASSWORD = "correct horse battery staple"
REJECTED = "This coupon cannot be applied."


def make_user(credit="100.00"):
    user = User(name="Buyer", email="buyer@example.com", credit_balance=Decimal(credit),
                confirmed_at=datetime.now(timezone.utc))
    user.set_password(PASSWORD)
    db.session.add(user)
    db.session.commit()
    return user


def make_product(price="40.00"):
    product = Product(sku="SKU-1", name="Mug", description="", price=Decimal(price),
                      stock=10, active=True)
    db.session.add(product)
    db.session.commit()
    return product


def make_coupon(code, kind="percent", amount="10.00", max_uses=10, per_user_limit=None):
    coupon = Coupon(code=code, kind=kind, amount=Decimal(amount),
                    expires_at=datetime.now(timezone.utc) + timedelta(days=1), active=True,
                    max_uses=max_uses, per_user_limit=per_user_limit, used_count=0)
    db.session.add(coupon)
    db.session.commit()
    return coupon


def login_with_cart(client, user, product):
    assert client.post("/login", data={"email": user.email, "password": PASSWORD}).status_code == 302
    with client.session_transaction() as browser_session:
        browser_session["cart"] = {str(product.id): 1}


def apply(client, data):
    return client.post("/checkout/apply-coupon", data=data, follow_redirects=True)


def payment_form(html):
    def field(name):
        match = re.search(rf'type="hidden" name="{name}" value="([^"]*)"', html) or \
            re.search(rf'name="{name}" value="([^"]*)"', html)
        assert match, name
        return match.group(1)
    return {name: field(name) for name in ("checkout_quote", "idempotency_key", "coupon_code")}


def discount_shown(html):
    return Decimal(re.search(r"Discount: ([0-9.]+)", html).group(1))


def total_shown(html):
    return Decimal(re.search(r"Total: ([0-9.]+)", html).group(1))


def count(model):
    return db.session.scalar(select(func.count()).select_from(model))


def test_second_coupon_replaces_the_first_and_does_not_stack(app, client):
    user = make_user()
    product = make_product(price="40.00")
    percent = make_coupon("SAVE10", amount="10.00")  # 4.00 off 40.00
    fixed = make_coupon("FIVEOFF", kind="fixed", amount="5.00")  # 5.00 off
    login_with_cart(client, user, product)

    first = apply(client, {"coupon_code": "SAVE10"}).get_data(as_text=True)
    assert discount_shown(first) == Decimal("4.00")

    second = apply(client, {"coupon_code": "FIVEOFF"}).get_data(as_text=True)
    assert discount_shown(second) == Decimal("5.00")  # replaced, not 9.00
    assert total_shown(second) == Decimal("35.00")
    with client.session_transaction() as browser_session:
        assert browser_session["checkout_coupon_code"] == "FIVEOFF"

    client.post("/checkout", data=payment_form(second))

    order = db.session.scalar(select(Order))
    assert (order.subtotal, order.discount, order.total) == (
        Decimal("40.00"), Decimal("5.00"), Decimal("35.00"))
    redemptions = db.session.scalars(select(CouponRedemption)).all()
    assert [(r.order_id, r.coupon_id) for r in redemptions] == [(order.id, fixed.id)]
    assert db.session.get(Coupon, percent.id).used_count == 0
    assert db.session.get(Coupon, fixed.id).used_count == 1


def test_applying_the_same_coupon_twice_does_not_double_the_discount(app, client):
    user = make_user()
    product = make_product(price="40.00")
    make_coupon("SAVE10", amount="10.00")
    login_with_cart(client, user, product)

    apply(client, {"coupon_code": "SAVE10"})
    page = apply(client, {"coupon_code": "SAVE10"}).get_data(as_text=True)
    assert discount_shown(page) == Decimal("4.00")

    client.post("/checkout", data=payment_form(page))

    order = db.session.scalar(select(Order))
    assert order.discount == Decimal("4.00")
    assert count(CouponRedemption) == 1


def test_invalid_second_code_removes_the_coupon_instead_of_keeping_both(app, client):
    user = make_user()
    product = make_product(price="40.00")
    make_coupon("SAVE10", amount="10.00")
    login_with_cart(client, user, product)

    apply(client, {"coupon_code": "SAVE10"})
    page = apply(client, {"coupon_code": "NOPE"}).get_data(as_text=True)

    assert REJECTED in page
    assert discount_shown(page) == Decimal("0.00")
    with client.session_transaction() as browser_session:
        assert "checkout_coupon_code" not in browser_session


def test_two_coupon_codes_in_one_apply_request_count_as_one(app, client):
    """HTTP parameter pollution: coupon_code=SAVE10&coupon_code=FIVEOFF."""
    user = make_user()
    product = make_product(price="40.00")
    make_coupon("SAVE10", amount="10.00")
    make_coupon("FIVEOFF", kind="fixed", amount="5.00")
    login_with_cart(client, user, product)

    page = apply(client, MultiDict([("coupon_code", "SAVE10"), ("coupon_code", "FIVEOFF")]))
    html = page.get_data(as_text=True)

    assert discount_shown(html) in (Decimal("4.00"), Decimal("5.00"))  # one coupon, not 9.00
    assert total_shown(html) >= Decimal("35.00")


def test_two_coupon_codes_in_the_payment_request_give_one_discount(app, client):
    """A second coupon_code smuggled into the final POST is ignored."""
    user = make_user()
    product = make_product(price="40.00")
    make_coupon("SAVE10", amount="10.00")
    fixed = make_coupon("FIVEOFF", kind="fixed", amount="5.00")
    login_with_cart(client, user, product)

    form = payment_form(apply(client, {"coupon_code": "SAVE10"}).get_data(as_text=True))
    polluted = MultiDict(list(form.items()) + [("coupon_code", "FIVEOFF")])
    client.post("/checkout", data=polluted)

    order = db.session.scalar(select(Order))
    assert order.discount == Decimal("4.00")
    assert order.total == Decimal("36.00")
    assert count(CouponRedemption) == 1
    assert db.session.get(Coupon, fixed.id).used_count == 0


def test_swapping_the_coupon_in_the_payment_request_is_refused(app, client):
    """Quote made with SAVE10, payment sent with FIVEOFF: no order at all.

    Two independent checks refuse this: the signed quote must name the same
    coupon code, and the recalculated total must equal the quoted total.
    """
    user = make_user()
    product = make_product(price="40.00")
    make_coupon("SAVE10", amount="10.00")
    make_coupon("FIVEOFF", kind="fixed", amount="5.00")
    login_with_cart(client, user, product)

    form = payment_form(apply(client, {"coupon_code": "SAVE10"}).get_data(as_text=True))
    form["coupon_code"] = "FIVEOFF"
    client.post("/checkout", data=form)

    assert count(Order) == 0
    assert count(CouponRedemption) == 0
    assert db.session.scalar(select(User.credit_balance)) == Decimal("100.00")
