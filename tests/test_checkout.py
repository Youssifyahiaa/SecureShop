"""Server-owned cart totals, coupon integration and atomic checkout."""
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import update

from app import create_app
from app.config import TEST_CONFIG
from app.extensions import db
from app.models import Coupon, CouponRedemption, CreditLedger, Order, OrderItem, Product, User
from app.services import checkout_service, coupon_gateway
from app.services.checkout_service import build_checkout_preview, calculate_cart


def make_user(email="buyer@example.com", credit="100.00"):
    user = User(name="Buyer", email=email, credit_balance=Decimal(credit))
    user.set_password("correct horse battery staple")
    db.session.add(user)
    db.session.commit()
    return user


def make_product(sku="SKU-1", name="Mug", price="10.00", stock=10, active=True):
    product = Product(sku=sku, name=name, description="", price=Decimal(price), stock=stock, active=active)
    db.session.add(product)
    db.session.commit()
    return product


def make_coupon(code="SAVE10", *, amount="10.00", kind="percent", max_uses=10):
    coupon = Coupon(
        code=code,
        kind=kind,
        amount=Decimal(amount),
        expires_at=datetime.now(timezone.utc) + timedelta(days=1),
        active=True,
        max_uses=max_uses,
        per_user_limit=1,
        used_count=0,
    )
    db.session.add(coupon)
    db.session.commit()
    return coupon


def authenticate_checkout_client(client, user, product):
    user.confirmed_at = datetime.now(timezone.utc)
    db.session.commit()
    response = client.post(
        "/login",
        data={"email": user.email, "password": "correct horse battery staple"},
    )
    assert response.status_code == 302
    with client.session_transaction() as browser_session:
        browser_session["cart"] = {str(product.id): 1}


def make_confirmed_user(email="buyer@example.com", credit="100.00"):
    user = make_user(email=email, credit=credit)
    user.confirmed_at = datetime.now(timezone.utc)
    db.session.commit()
    return user


def assert_money(value):
    assert isinstance(value, Decimal)
    assert value == value.quantize(Decimal("0.01"))
    assert value.as_tuple().exponent == -2


def test_price_changed_in_db_after_adding_to_cart_uses_new_price(app):
    user = make_user()
    product = make_product(price="10.00")
    cart = {str(product.id): 2}  # added to the cart while the price was 10.00

    product.price = Decimal("12.50")
    db.session.commit()

    result = calculate_cart(user, cart)
    assert result.errors == []
    assert result.lines[0].unit_price == Decimal("12.50")
    assert result.subtotal == Decimal("25.00")


def test_empty_cart_cannot_pay(app):
    user = make_user()
    preview = build_checkout_preview(user, {})
    assert preview.cart.is_empty
    assert preview.total == Decimal("0.00")
    assert preview.can_pay is False


def test_inactive_product_is_an_error(app):
    user = make_user()
    product = make_product(name="Old Mug", active=False)
    preview = build_checkout_preview(user, {str(product.id): 1})
    assert any("Old Mug" in e for e in preview.cart.errors)
    assert preview.can_pay is False


def test_stock_shortfall_is_an_error(app):
    user = make_user()
    product = make_product(name="Mug", stock=3)
    preview = build_checkout_preview(user, {str(product.id): 5})
    assert "Only 3 left of Mug" in preview.cart.errors
    assert preview.can_pay is False


def test_unknown_product_is_dropped_with_error(app):
    user = make_user()
    product = make_product()
    result = calculate_cart(user, {str(product.id): 1, "999999": 1})
    assert [line.product_id for line in result.lines] == [product.id]
    assert len(result.errors) == 1
    assert result.subtotal == Decimal("10.00")


def test_insufficient_credit_cannot_pay(app):
    user = make_user(credit="5.00")
    product = make_product(price="10.00")
    preview = build_checkout_preview(user, {str(product.id): 1})
    assert preview.cart.errors == []
    assert preview.total == Decimal("10.00")
    assert preview.credit_balance == Decimal("5.00")
    assert preview.can_pay is False


def test_sufficient_credit_can_pay(app):
    user = make_user(credit="10.00")
    product = make_product(price="10.00")
    preview = build_checkout_preview(user, {str(product.id): 1})
    assert preview.can_pay is True


def test_credit_balance_read_from_db_not_from_user_object(app):
    user = make_user(credit="5.00")
    cart = {str(make_product(price="10.00").id): 1}
    user.credit_balance = Decimal("1000.00")  # tampered in memory, never committed
    preview = build_checkout_preview(user, cart)
    assert preview.credit_balance == Decimal("5.00")
    assert preview.can_pay is False


def test_discount_never_exceeds_subtotal(app, monkeypatch):
    user = make_user(credit="0.00")
    product = make_product(price="10.00")

    def fake_validate(user_id, code, subtotal, now):
        return coupon_gateway.CouponResult(valid=True, discount=Decimal("500.00"), reason="")

    monkeypatch.setattr(coupon_gateway, "validate_coupon", fake_validate)
    preview = build_checkout_preview(user, {str(product.id): 1}, coupon_code="HUGE")
    assert preview.discount == Decimal("10.00")
    assert preview.total == Decimal("0.00")


def test_coupon_validator_receives_server_values(app, monkeypatch):
    user = make_user()
    product = make_product(price="7.25")
    seen = {}

    def fake_validate(user_id, code, subtotal, now):
        seen.update(user_id=user_id, code=code, subtotal=subtotal, now=now)
        return coupon_gateway.CouponResult(valid=True, discount=Decimal("1.005"), reason="ok")

    monkeypatch.setattr(coupon_gateway, "validate_coupon", fake_validate)
    preview = build_checkout_preview(user, {str(product.id): 2}, coupon_code=" SAVE ", now="NOW")
    assert seen == {"user_id": user.id, "code": "SAVE", "subtotal": Decimal("14.50"), "now": "NOW"}
    assert preview.discount == Decimal("1.01")  # ROUND_HALF_UP
    assert preview.total == Decimal("13.49")


def test_coupon_gateway_delegates_to_promotions_service_and_preserves_coupon_id(app, monkeypatch):
    from app.promotions import service as promotions_service

    seen = {}
    service_result = promotions_service.CouponResult(
        valid=True,
        discount=Decimal("2.50"),
        reason="Coupon applied.",
        coupon_id=42,
    )

    def fake_validate(user_id, code, subtotal, now):
        seen.update(user_id=user_id, code=code, subtotal=subtotal, now=now)
        return service_result

    monkeypatch.setattr(promotions_service, "validate_coupon", fake_validate)
    result = coupon_gateway.validate_coupon(7, " SAVE ", Decimal("10.00"), "NOW")

    assert seen == {"user_id": 7, "code": " SAVE ", "subtotal": Decimal("10.00"), "now": "NOW"}
    assert result == coupon_gateway.CouponResult(
        valid=True,
        discount=Decimal("2.50"),
        reason="Coupon applied.",
        coupon_id=42,
    )


def test_real_coupon_preview_and_payment_use_validated_coupon_id(app):
    user = make_confirmed_user(credit="50.00")
    product = make_product(price="20.00", stock=10)
    coupon = make_coupon()
    cart = {str(product.id): 2}
    now = datetime.now(timezone.utc)

    preview = build_checkout_preview(user, cart, coupon.code, now)
    order = checkout_service.pay_for_cart(user, cart, coupon.code, "coupon-order", now)

    assert preview.discount == Decimal("4.00")
    assert preview.coupon_valid is True
    assert preview.coupon_id == coupon.id
    assert order.subtotal == Decimal("40.00")
    assert order.discount == Decimal("4.00")
    assert order.total == Decimal("36.00")
    assert order.items[0].unit_price_snapshot == Decimal("20.00")
    assert db.session.get(User, user.id).credit_balance == Decimal("14.00")
    assert db.session.get(Product, product.id).stock == 8
    assert db.session.get(Coupon, coupon.id).used_count == 1
    redemption = CouponRedemption.query.one()
    assert (redemption.coupon_id, redemption.user_id, redemption.order_id) == (
        coupon.id,
        user.id,
        order.id,
    )
    ledger = CreditLedger.query.one()
    assert ledger.change == Decimal("-36.00")
    assert ledger.balance_after == Decimal("14.00")


def test_final_payment_rejects_coupon_that_became_invalid(app):
    user = make_confirmed_user()
    product = make_product()
    coupon = make_coupon()
    cart = {str(product.id): 1}
    now = datetime.now(timezone.utc)

    preview = build_checkout_preview(user, cart, coupon.code, now)
    assert preview.coupon_valid
    coupon.active = False
    db.session.commit()

    with pytest.raises(ValueError, match="This coupon cannot be applied"):
        checkout_service.pay_for_cart(user, cart, coupon.code, "invalidated-coupon", now)

    assert Order.query.count() == 0
    assert db.session.get(User, user.id).credit_balance == Decimal("100.00")
    assert db.session.get(Product, product.id).stock == 10
    assert db.session.get(Coupon, coupon.id).used_count == 0


def test_payment_rejects_changed_total_from_checkout_preview(app):
    user = make_user()
    product = make_product(price="10.00")
    cart = {str(product.id): 1}
    preview = build_checkout_preview(user, cart)

    product.price = Decimal("12.00")
    db.session.commit()

    with pytest.raises(ValueError, match="Checkout total changed"):
        checkout_service.pay_for_cart(
            user,
            cart,
            "",
            "changed-total",
            datetime.now(timezone.utc),
            expected_total=preview.total,
        )

    assert Order.query.count() == 0
    assert db.session.get(User, user.id).credit_balance == Decimal("100.00")


def test_checkout_rolls_back_order_credit_and_coupon_if_stock_changes(app, monkeypatch):
    user = make_confirmed_user()
    product = make_product()
    coupon = make_coupon()
    original_redeem = checkout_service.redeem_coupon

    def redeem_then_exhaust_stock(coupon_id, user_id, order_id):
        original_redeem(coupon_id, user_id, order_id)
        db.session.execute(
            update(Product)
            .where(Product.id == product.id)
            .values(stock=0)
        )

    monkeypatch.setattr(checkout_service, "redeem_coupon", redeem_then_exhaust_stock)

    with pytest.raises(ValueError, match="Stock changed"):
        checkout_service.pay_for_cart(
            user,
            {str(product.id): 1},
            coupon.code,
            "stock-race",
            datetime.now(timezone.utc),
        )

    assert Order.query.count() == 0
    assert CreditLedger.query.count() == 0
    assert CouponRedemption.query.count() == 0
    assert db.session.get(User, user.id).credit_balance == Decimal("100.00")
    assert db.session.get(Product, product.id).stock == 10
    assert db.session.get(Coupon, coupon.id).used_count == 0


def test_apply_coupon_route_shows_uniform_failure_without_echoing_code(app, client, caplog):
    user = make_user()
    product = make_product()
    authenticate_checkout_client(client, user, product)
    code = "UNKNOWN-SECRET-CODE"

    response = client.post("/checkout/apply-coupon", data={"coupon_code": code}, follow_redirects=True)

    assert response.status_code == 200
    assert response.get_data(as_text=True).count("This coupon cannot be applied.") == 1
    assert code not in response.get_data(as_text=True)
    assert code not in caplog.text
    with client.session_transaction() as browser_session:
        assert "checkout_coupon_code" not in browser_session


def test_apply_coupon_route_applies_real_discount(app, client):
    user = make_confirmed_user()
    product = make_product(price="20.00")
    coupon = make_coupon()
    authenticate_checkout_client(client, user, product)

    response = client.post(
        "/checkout/apply-coupon",
        data={"coupon_code": coupon.code},
        follow_redirects=True,
    )

    assert response.status_code == 200
    assert b"Discount: 2.00" in response.data
    assert b"Total: 18.00" in response.data
    with client.session_transaction() as browser_session:
        assert browser_session["checkout_coupon_code"] == coupon.code
    assert db.session.get(Coupon, coupon.id).used_count == 0
    assert CouponRedemption.query.count() == 0
    quote_token = re.search(rb'name="checkout_quote" value="([^"]+)"', response.data)
    idempotency_key = re.search(rb'name="idempotency_key" value="([^"]+)"', response.data)
    assert quote_token is not None and idempotency_key is not None

    paid = client.post(
        "/checkout",
        data={
            "checkout_quote": quote_token.group(1).decode(),
            "idempotency_key": idempotency_key.group(1).decode(),
            "coupon_code": coupon.code,
        },
    )

    assert paid.status_code == 302
    order = Order.query.one()
    assert order.discount == Decimal("2.00")
    assert order.total == Decimal("18.00")
    assert db.session.get(Coupon, coupon.id).used_count == 1
    assert CouponRedemption.query.one().order_id == order.id


def test_checkout_route_rejects_stale_signed_quote(app, client):
    user = make_user()
    product = make_product(price="10.00")
    authenticate_checkout_client(client, user, product)
    page = client.get("/checkout")
    quote_token = re.search(rb'name="checkout_quote" value="([^"]+)"', page.data)
    idempotency_key = re.search(rb'name="idempotency_key" value="([^"]+)"', page.data)
    assert quote_token is not None and idempotency_key is not None

    product.price = Decimal("12.00")
    db.session.commit()
    response = client.post(
        "/checkout",
        data={
            "checkout_quote": quote_token.group(1).decode(),
            "idempotency_key": idempotency_key.group(1).decode(),
            "coupon_code": "",
        },
    )

    assert response.status_code == 302
    assert Order.query.count() == 0
    assert db.session.get(User, user.id).credit_balance == Decimal("100.00")


def test_apply_coupon_route_requires_login_and_csrf(app, client):
    assert client.post("/checkout/apply-coupon", data={"coupon_code": "SAVE10"}).status_code == 302

    user = make_user()
    product = make_product()
    authenticate_checkout_client(client, user, product)
    app.config["WTF_CSRF_ENABLED"] = True

    assert client.post("/checkout/apply-coupon", data={"coupon_code": "SAVE10"}).status_code == 400
    page = client.get("/checkout")
    token = re.search(rb'name="csrf_token" value="([^"]+)"', page.data)
    assert token is not None
    response = client.post(
        "/checkout/apply-coupon",
        data={"csrf_token": token.group(1).decode(), "coupon_code": "NO-SUCH-COUPON"},
    )
    assert response.status_code == 302


def test_apply_coupon_rate_limit_is_per_user(app, client):
    rate_app = create_app({**TEST_CONFIG, "RATELIMIT_ENABLED": True})
    with rate_app.app_context():
        db.create_all()
        try:
            first_user = make_confirmed_user(email="first@example.com")
            first_product = make_product()
            first_client = rate_app.test_client()
            authenticate_checkout_client(first_client, first_user, first_product)

            responses = [
                first_client.post("/checkout/apply-coupon", data={"coupon_code": "NOPE"})
                for _ in range(11)
            ]
            assert [response.status_code for response in responses[:10]] == [302] * 10
            assert responses[10].status_code == 429

            second_user = make_confirmed_user(email="second@example.com")
            second_product = make_product(sku="SKU-2")
            second_client = rate_app.test_client()
            authenticate_checkout_client(second_client, second_user, second_product)
            assert second_client.post(
                "/checkout/apply-coupon",
                data={"coupon_code": "NOPE"},
            ).status_code == 302
        finally:
            db.session.remove()
            db.drop_all()


@pytest.mark.parametrize(
    "bad_entry",
    [
        {"abc": 1},
        {"-1": 1},
        {"1.5": 1},
        {"²": 1},
        {"1": 0},
        {"1": -3},
        {"1": 100},
        {"1": 1.5},
        {"1": "2"},
        {"1": True},
        {"1": {"price": "0.01"}},
    ],
)
def test_malicious_session_cart_entries_ignored(app, bad_entry):
    user = make_user()
    make_product()  # id 1
    result = calculate_cart(user, bad_entry)
    assert result.lines == []
    assert result.subtotal == Decimal("0.00")


@pytest.mark.parametrize("bad_cart", [None, [], "1:1", [("1", 1)], 42])
def test_non_dict_session_cart_is_empty(app, bad_cart):
    user = make_user()
    make_product()
    preview = build_checkout_preview(user, bad_cart)
    assert preview.cart.is_empty
    assert preview.can_pay is False


def test_client_supplied_price_fields_ignored(app):
    user = make_user()
    product = make_product(price="10.00")
    cart = {str(product.id): 1, "price": "0.01", "total": "0.00", "discount": "10.00", "user_id": 99}
    preview = build_checkout_preview(user, cart)
    assert preview.cart.subtotal == Decimal("10.00")
    assert preview.total == Decimal("10.00")
    assert preview.discount == Decimal("0.00")


def test_money_is_decimal_with_two_places(app):
    user = make_user(credit="50")
    a = make_product(sku="A", name="A", price="3.335", stock=10)  # stored as Numeric(10,2)
    b = make_product(sku="B", name="B", price="0.10", stock=10)
    preview = build_checkout_preview(user, {str(a.id): 3, str(b.id): 1})
    for line in preview.cart.lines:
        assert_money(line.unit_price)
        assert_money(line.line_total)
    for value in (preview.cart.subtotal, preview.discount, preview.total, preview.credit_balance):
        assert_money(value)
    assert preview.cart.subtotal == sum((line.line_total for line in preview.cart.lines), Decimal("0.00"))


def test_money_helper_rounds_half_up():
    assert checkout_service.money("2.345") == Decimal("2.35")
    assert checkout_service.money("2.344") == Decimal("2.34")


def test_order_items_relationship_and_constraints(app):
    from sqlalchemy.exc import IntegrityError

    user = make_user()
    product = make_product()
    order = Order(user_id=user.id, idempotency_key="k1", subtotal=Decimal("20.00"), total=Decimal("20.00"))
    order.items.append(OrderItem(product_id=product.id, quantity=2, unit_price_snapshot=Decimal("10.00")))
    db.session.add(order)
    db.session.commit()
    assert db.session.get(Order, order.id).items[0].unit_price_snapshot == Decimal("10.00")

    for bad in (
        OrderItem(order_id=order.id, product_id=product.id, quantity=0, unit_price_snapshot=Decimal("1.00")),
        OrderItem(order_id=order.id, product_id=product.id, quantity=1, unit_price_snapshot=Decimal("-1.00")),
        OrderItem(order_id=order.id, product_id=999, quantity=1, unit_price_snapshot=Decimal("1.00")),
    ):
        db.session.add(bad)
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()


# --- Coupon preview with real Coupon rows (no monkeypatching) -----------------
# Requested in the review of PR #16: checkout must show exactly the discount the
# promotions service computes from database values, and nothing for bad coupons.


def test_valid_real_coupon_lowers_preview_total(app):
    user = make_confirmed_user()
    product = make_product(price="10.00")
    coupon = make_coupon(code="SAVE10", amount="10.00")

    preview = build_checkout_preview(
        user, {str(product.id): 3}, coupon.code, datetime.now(timezone.utc)
    )

    assert preview.cart.subtotal == Decimal("30.00")
    assert preview.discount == Decimal("3.00")
    assert preview.total == Decimal("27.00")
    assert preview.coupon_id == coupon.id


def test_preview_without_now_still_applies_valid_coupon(app):
    user = make_confirmed_user()
    product = make_product(price="10.00")
    make_coupon(code="SAVE10", amount="10.00")

    # No time passed: the gateway must default to the current UTC time
    # instead of rejecting every coupon.
    preview = build_checkout_preview(user, {str(product.id): 2}, "SAVE10")

    assert preview.discount == Decimal("2.00")
    assert preview.total == Decimal("18.00")


def test_gateway_defaults_now_when_none_given(app):
    user = make_confirmed_user()
    coupon = make_coupon(code="SAVE10", amount="10.00")

    result = coupon_gateway.validate_coupon(user.id, "SAVE10", Decimal("50.00"))

    assert result.valid is True
    assert result.discount == Decimal("5.00")
    assert result.coupon_id == coupon.id


def test_fixed_coupon_bigger_than_subtotal_gives_zero_total(app):
    user = make_confirmed_user()
    product = make_product(price="10.00")
    make_coupon(code="BIG500", kind="fixed", amount="500.00")

    preview = build_checkout_preview(
        user, {str(product.id): 1}, "BIG500", datetime.now(timezone.utc)
    )

    assert preview.discount == Decimal("10.00")
    assert preview.total == Decimal("0.00")


def test_customer_can_type_coupon_in_lowercase_with_spaces(app):
    user = make_confirmed_user()
    product = make_product(price="10.00")
    coupon = make_coupon(code="SAVE10", amount="10.00")

    preview = build_checkout_preview(
        user, {str(product.id): 1}, "  save10 ", datetime.now(timezone.utc)
    )

    assert preview.discount == Decimal("1.00")
    assert preview.coupon_id == coupon.id


def _expire(coupon):
    coupon.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)


def _deactivate(coupon):
    coupon.active = False


def _assign_to_someone_else(coupon):
    coupon.assigned_email = "someone.else@example.com"


@pytest.mark.parametrize(
    "code, change",
    [
        ("NOSUCHCODE", None),
        ("SAVE10", _expire),
        ("SAVE10", _deactivate),
        ("SAVE10", _assign_to_someone_else),
    ],
    ids=["unknown", "expired", "inactive", "other-recipient"],
)
def test_bad_real_coupons_give_no_discount(app, code, change):
    user = make_confirmed_user()
    product = make_product(price="10.00")
    coupon = make_coupon(code="SAVE10", amount="10.00")
    if change is not None:
        change(coupon)
        db.session.commit()

    preview = build_checkout_preview(
        user, {str(product.id): 2}, code, datetime.now(timezone.utc)
    )

    assert preview.discount == Decimal("0.00")
    assert preview.total == Decimal("20.00")
    assert preview.coupon_id is None
    assert preview.coupon_reason == "This coupon cannot be applied."
