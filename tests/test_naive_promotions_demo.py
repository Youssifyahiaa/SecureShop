"""Naive versus protected demonstrations for the promotion workflow.

Owner: Ali (Red Team, promotions)

Each test first shows the attack SUCCEEDING against a deliberately vulnerable
("naive") version, then shows the SAME attack FAILING against real SecureShop.

Safety: the naive code exists only inside this test file. Naive SQL runs on a
private in-memory sqlite3 database, and naive routes are added to the test app
at run time (under /_demo/...), so none of it is reachable in real SecureShop.

Evidence IDs: A-SEC-01 (SQL injection), A-SEC-02 (XSS),
A-SEC-03 (forged discount, double spending, coupon enumeration).
"""

import re
import sqlite3
from types import SimpleNamespace
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from flask import render_template_string, request
from sqlalchemy import func, select

from app.extensions import db
from app.models import Coupon, CouponRedemption, Order, Product, User
from app.promotions.service import CouponUnavailable, redeem_coupon, validate_coupon

PASSWORD = "correct horse battery staple"


# --- shared helpers -------------------------------------------------------------


def make_user(email="buyer@example.com", credit="100.00"):
    user = User(name="Buyer", email=email, credit_balance=Decimal(credit),
                confirmed_at=datetime.now(timezone.utc))
    user.set_password(PASSWORD)
    db.session.add(user)
    db.session.commit()
    return user


def make_coupon(code="SAVE10", max_uses=10, per_user_limit=None, **extra):
    coupon = Coupon(code=code, kind="percent", amount=Decimal("10.00"),
                    expires_at=datetime.now(timezone.utc) + timedelta(days=1),
                    active=True, max_uses=max_uses, per_user_limit=per_user_limit,
                    used_count=0, **extra)
    db.session.add(coupon)
    db.session.commit()
    return coupon


def login_with_cart(client, user, product, quantity=1):
    assert client.post("/login", data={"email": user.email, "password": PASSWORD}).status_code == 302
    with client.session_transaction() as browser_session:
        browser_session["cart"] = {str(product.id): quantity}


def payment_form(html):
    def field(name):
        match = re.search(rf'type="hidden" name="{name}" value="([^"]*)"', html) or \
            re.search(rf'name="{name}" value="([^"]*)"', html)
        assert match, name
        return match.group(1)
    return {name: field(name) for name in ("checkout_quote", "idempotency_key", "coupon_code")}


# --- A-SEC-01: SQL injection in coupon lookup ----------------------------------


def naive_lookup_coupon(connection, code):
    # INTENTIONALLY VULNERABLE: the submitted code is pasted into the SQL text.
    sql = f"SELECT code, amount FROM coupons WHERE code = '{code}' AND active = 1"
    return connection.execute(sql).fetchall()


@pytest.fixture
def naive_coupon_db():
    """Private throwaway database: never the SecureShop database."""
    connection = sqlite3.connect(":memory:")
    connection.execute("CREATE TABLE coupons (code TEXT, amount NUMERIC, active INTEGER)")
    connection.executemany(
        "INSERT INTO coupons VALUES (?, ?, ?)",
        [("STAFF50", 50, 1), ("SAVE10", 10, 1), ("OLD99", 99, 0)],
    )
    yield connection
    connection.close()


def test_sql_injection_naive_vs_secure(app, naive_coupon_db):
    payload = "' OR '1'='1"

    # Naive: the payload rewrites the WHERE clause and returns every active coupon.
    leaked = naive_lookup_coupon(naive_coupon_db, payload)
    assert {row[0] for row in leaked} == {"STAFF50", "SAVE10"}

    # Naive: comment injection skips the "active = 1" check and returns a disabled coupon.
    assert naive_lookup_coupon(naive_coupon_db, "OLD99'--") == [("OLD99", 99)]

    # SecureShop: the same strings are bound parameters, i.e. plain data.
    user = make_user()
    make_coupon("STAFF50")
    make_coupon("OLD99", max_uses=5).active = False
    db.session.commit()
    now = datetime.now(timezone.utc)
    for attack in (payload, "OLD99'--", "STAFF50' OR '1'='1"):
        result = validate_coupon(user.id, attack, Decimal("100.00"), now)
        assert result.valid is False
        assert result.discount == Decimal("0.00")


# --- A-SEC-02: XSS through the coupon message ----------------------------------


def register_naive_coupon_message(app):
    if "demo_naive_coupon_message" in app.view_functions:
        return

    def naive_coupon_message():
        code = request.args.get("code", "")
        # INTENTIONALLY VULNERABLE: |safe turns off HTML escaping.
        return render_template_string("<p>Coupon {{ code|safe }} is not valid.</p>", code=code)

    app.add_url_rule("/_demo/naive-coupon-message", endpoint="demo_naive_coupon_message",
                     view_func=naive_coupon_message)


def test_xss_naive_vs_secure(app, client):
    register_naive_coupon_message(app)
    probe = "<script>alert(1)</script>"

    # Naive: the script tag reaches the page unchanged and would run.
    naive = client.get("/_demo/naive-coupon-message", query_string={"code": probe})
    assert probe in naive.get_data(as_text=True)

    # SecureShop (reflected): a rejected code is never echoed.
    user = make_user()
    product = Product(sku="SKU-1", name="Mug", description="", price=Decimal("20.00"),
                      stock=10, active=True)
    db.session.add(product)
    db.session.commit()
    login_with_cart(client, user, product)
    reflected = client.post("/checkout/apply-coupon", data={"coupon_code": probe},
                            follow_redirects=True).get_data(as_text=True)
    assert probe not in reflected

    # SecureShop (stored): a newsletter form error shows the value escaped.
    stored = client.post("/newsletter/subscribe", data={"email": "<b>test</b>@example.com"})
    html = stored.get_data(as_text=True)
    assert "<b>test</b>" not in html
    assert "&lt;b&gt;test&lt;/b&gt;" in html


# --- A-SEC-03a: trusting a discount sent by the browser ------------------------


def register_naive_checkout(app):
    if "demo_naive_checkout" in app.view_functions:
        return

    def naive_checkout():
        subtotal = Decimal(request.form["subtotal"])
        # INTENTIONALLY VULNERABLE: discount comes straight from the form.
        discount = Decimal(request.form.get("discount", "0"))
        return f"Total charged: {subtotal - discount:.2f}"

    app.add_url_rule("/_demo/naive-checkout", endpoint="demo_naive_checkout",
                     view_func=naive_checkout, methods=["POST"])


def test_forged_discount_naive_vs_secure(app, client):
    register_naive_checkout(app)

    # Naive: the customer edits the hidden field and pays 0.01 for a 40.00 cart.
    naive = client.post("/_demo/naive-checkout", data={"subtotal": "40.00", "discount": "39.99"})
    assert naive.get_data(as_text=True) == "Total charged: 0.01"

    # SecureShop: the same forged fields are ignored; the server recalculates.
    user = make_user()
    product = Product(sku="SKU-1", name="Mug", description="", price=Decimal("20.00"),
                      stock=10, active=True)
    db.session.add(product)
    db.session.commit()
    make_coupon("SAVE10")
    login_with_cart(client, user, product, quantity=2)
    page = client.post("/checkout/apply-coupon", data={"coupon_code": "SAVE10"},
                       follow_redirects=True)
    form = payment_form(page.get_data(as_text=True))
    form.update(subtotal="40.00", discount="39.99", total="0.01")
    client.post("/checkout", data=form)

    order = db.session.scalar(select(Order))
    assert order.total == Decimal("36.00")  # 40.00 minus the real 10%
    assert order.discount == Decimal("4.00")


# --- A-SEC-03b: double spending a single-use coupon ----------------------------


def naive_redeem_step1_check(coupon):
    # INTENTIONALLY VULNERABLE: read the counter and decide...
    return coupon.max_uses is None or coupon.used_count < coupon.max_uses


def naive_redeem_step2_write(coupon):
    # ...then write later, without re-checking in the same statement.
    coupon.used_count = coupon.used_count + 1


def make_paid_order(user, key):
    order = Order(user_id=user.id, status="paid", subtotal=Decimal("20.00"),
                  discount=Decimal("2.00"), total=Decimal("18.00"), idempotency_key=key)
    db.session.add(order)
    db.session.flush()
    return order


def test_double_spend_naive_vs_secure(app):
    # Naive (plain object, no database): two checkouts for the LAST use of a
    # single-use coupon both pass the check before either one writes.
    naive_coupon = SimpleNamespace(max_uses=1, used_count=0)
    first_ok = naive_redeem_step1_check(naive_coupon)
    second_ok = naive_redeem_step1_check(naive_coupon)
    if first_ok:
        naive_redeem_step2_write(naive_coupon)
    if second_ok:
        naive_redeem_step2_write(naive_coupon)
    assert first_ok and second_ok
    assert naive_coupon.used_count == 2  # a single-use coupon was spent twice

    # SecureShop: redemption is one conditional UPDATE inside the order transaction.
    alice = make_user("alice@example.com")
    bob = make_user("bob@example.com")
    coupon = make_coupon("LAST1", max_uses=1)

    redeem_coupon(coupon.id, alice.id, make_paid_order(alice, "order-a").id)
    db.session.commit()

    order_b = make_paid_order(bob, "order-b")
    with pytest.raises(CouponUnavailable):
        redeem_coupon(coupon.id, bob.id, order_b.id)
    db.session.rollback()

    assert db.session.get(Coupon, coupon.id).used_count == 1
    assert db.session.scalar(select(func.count(CouponRedemption.id))) == 1
    assert db.session.scalar(select(func.count(Order.id))) == 1  # bob's order rolled back


# --- A-SEC-03c: coupon enumeration through detailed errors ---------------------


def naive_coupon_error(coupon, now):
    # INTENTIONALLY VULNERABLE: tells the attacker exactly why a code failed.
    if coupon is None:
        return "No coupon with this code exists."
    if coupon.expires_at.replace(tzinfo=timezone.utc) <= now:
        return "This coupon expired."
    if coupon.assigned_email:
        return f"This coupon belongs to {coupon.assigned_email}."
    return "OK"


def test_enumeration_naive_vs_secure(app):
    user = make_user()
    now = datetime.now(timezone.utc)
    personal = make_coupon("NL-PERSONAL", assigned_email="victim@example.com")
    expired = make_coupon("EXPIRED1")
    expired.expires_at = now - timedelta(days=1)
    db.session.commit()

    # Naive: different messages confirm which codes exist and even leak an email.
    messages = {
        naive_coupon_error(None, now),
        naive_coupon_error(expired, now),
        naive_coupon_error(personal, now),
    }
    assert len(messages) == 3
    assert any("victim@example.com" in m for m in messages)

    # SecureShop: every failure gives the same reason.
    reasons = {
        validate_coupon(user.id, code, Decimal("50.00"), now).reason
        for code in ("DOES-NOT-EXIST", "EXPIRED1", "NL-PERSONAL")
    }
    assert reasons == {"This coupon cannot be applied."}
