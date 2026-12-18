"""Adversarial security tests for the promotion workflow (newsletter + coupons).

Owner: Ali (Red Team, promotions)

Every test here attacks the REAL SecureShop routes or services the way the Red
Team would, and asserts that the attack fails. The matching naive (deliberately
vulnerable) demonstrations live in tests/test_naive_promotions_demo.py.

Evidence IDs used in docs/evidence/promotion_*.md:
    A-SEC-01  Injection and malformed input   (coupon code, newsletter email)
    A-SEC-02  XSS / unsafe output             (newsletter form, coupon code, checkout page)
    A-SEC-03  Coupon forgery, replay, double spending, enumeration, error leakage
"""

import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.extensions import db
from app.models import Coupon, CouponRedemption, CreditLedger, Order, Product, User
from app.models.promotion import NewsletterSubscriber
from app.promotions.service import generate_welcome_coupon_code, validate_coupon
from app.promotions.tokens import make_newsletter_confirm_token

PASSWORD = "correct horse battery staple"
UNIFORM_COUPON_ERROR = "This coupon cannot be applied."


# --- helpers ------------------------------------------------------------------


def make_user(email="buyer@example.com", credit="100.00", confirmed=True):
    user = User(name="Buyer", email=email, credit_balance=Decimal(credit))
    user.set_password(PASSWORD)
    if confirmed:
        user.confirmed_at = datetime.now(timezone.utc)
    db.session.add(user)
    db.session.commit()
    return user


def make_product(sku="SKU-1", price="20.00", stock=10):
    product = Product(
        sku=sku, name="Mug", description="", price=Decimal(price), stock=stock, active=True
    )
    db.session.add(product)
    db.session.commit()
    return product


def make_coupon(
    code="SAVE10",
    *,
    kind="percent",
    amount="10.00",
    max_uses=10,
    per_user_limit=1,
    assigned_email=None,
    expires_in=timedelta(days=1),
    active=True,
):
    coupon = Coupon(
        code=code,
        kind=kind,
        amount=Decimal(amount),
        expires_at=datetime.now(timezone.utc) + expires_in,
        active=active,
        max_uses=max_uses,
        per_user_limit=per_user_limit,
        assigned_email=assigned_email,
        used_count=0,
    )
    db.session.add(coupon)
    db.session.commit()
    return coupon


def login_with_cart(client, user, product, quantity=1):
    response = client.post("/login", data={"email": user.email, "password": PASSWORD})
    assert response.status_code == 302
    with client.session_transaction() as browser_session:
        browser_session["cart"] = {str(product.id): quantity}


def apply_coupon(client, code):
    return client.post(
        "/checkout/apply-coupon", data={"coupon_code": code}, follow_redirects=True
    )


def payment_form(page):
    """Return the hidden fields of the 'Pay with store credit' form."""
    html = page.get_data(as_text=True)
    quote = re.search(r'name="checkout_quote" value="([^"]+)"', html)
    key = re.search(r'name="idempotency_key" value="([^"]+)"', html)
    code = re.search(r'type="hidden" name="coupon_code" value="([^"]*)"', html)
    assert quote and key and code, "checkout page did not render the payment form"
    return {
        "checkout_quote": quote.group(1),
        "idempotency_key": key.group(1),
        "coupon_code": code.group(1),
    }


def count(model):
    return db.session.scalar(select(func.count()).select_from(model))


def credit_of(user):
    return db.session.scalar(select(User.credit_balance).where(User.id == user.id))


@pytest.fixture
def outbox(monkeypatch):
    """Capture newsletter emails instead of writing the development outbox."""
    sent = []

    def fake_send_email(to, subject, body):
        sent.append({"to": to, "subject": subject, "body": body})
        return False

    monkeypatch.setattr("app.promotions.routes.send_email", fake_send_email)
    return sent


# --- A-SEC-01: injection and malformed input -----------------------------------

INJECTION_CODES = [
    "' OR '1'='1",
    "SAVE10'--",
    'SAVE10" OR 1=1 --',
    "'; DROP TABLE coupons; --",
    "SAVE10' UNION SELECT code FROM coupons --",
    "%",
    "SAVE%",
    "_AVE10",
]


@pytest.mark.parametrize("payload", INJECTION_CODES)
def test_coupon_injection_strings_are_treated_as_data(app, client, payload):
    user = make_user()
    product = make_product()
    make_coupon("SAVE10")
    login_with_cart(client, user, product)

    response = apply_coupon(client, payload)

    assert response.status_code == 200
    assert UNIFORM_COUPON_ERROR in response.get_data(as_text=True)
    assert b"Discount: 0.00" in response.data
    with client.session_transaction() as browser_session:
        assert "checkout_coupon_code" not in browser_session
    # The table still exists and nothing was matched, changed or deleted.
    assert count(Coupon) == 1
    assert db.session.scalar(select(Coupon.used_count)) == 0


@pytest.mark.parametrize("payload", INJECTION_CODES)
def test_validate_coupon_never_matches_injection_strings(app, payload):
    user = make_user()
    make_coupon("SAVE10")

    result = validate_coupon(user.id, payload, Decimal("100.00"), datetime.now(timezone.utc))

    assert result.valid is False
    assert result.discount == Decimal("0.00")
    assert result.coupon_id is None


@pytest.mark.parametrize(
    "payload",
    [
        "A" * 65,
        "A" * 10_000,
        "\x00SAVE10",
        "SAVE10\x00",
        "ＳＡＶＥ１０",  # full-width look-alike characters
        "\u202eSAVE10",  # right-to-left override
        "",
        "   ",
    ],
    ids=["65-chars", "10k-chars", "nul-prefix", "nul-suffix", "fullwidth",
         "rtl-override", "empty", "spaces"],
)
def test_malformed_coupon_codes_fail_safely(app, client, payload):
    user = make_user()
    product = make_product()
    make_coupon("SAVE10")
    login_with_cart(client, user, product)

    response = apply_coupon(client, payload)

    assert response.status_code == 200  # no 500, no stack trace
    assert "Traceback" not in response.get_data(as_text=True)
    with client.session_transaction() as browser_session:
        assert "checkout_coupon_code" not in browser_session
    assert db.session.scalar(select(Coupon.used_count)) == 0


@pytest.mark.parametrize(
    "email",
    [
        "a@example.com' OR '1'='1",
        "x@example.com; DROP TABLE newsletter_subscribers; --",
        "' OR 1=1 --",
        "a" * 250 + "@example.com",  # longer than 255 characters
        "x" * 10_000,
        "",
        "not-an-email",
        "victim@example.com\r\nBcc: everyone@example.com",  # header injection
    ],
    ids=["sqli-1", "sqli-drop", "sqli-bare", "too-long", "10k", "empty",
         "not-email", "crlf-header"],
)
def test_newsletter_rejects_injection_and_malformed_email(app, client, outbox, email):
    response = client.post("/newsletter/subscribe", data={"email": email})

    assert response.status_code == 400
    assert outbox == []
    assert count(NewsletterSubscriber) == 0
    assert count(Coupon) == 0


def test_newsletter_missing_email_field_is_rejected(app, client, outbox):
    response = client.post("/newsletter/subscribe", data={})

    assert response.status_code == 400
    assert outbox == []


PROMOTION_SOURCE_FILES = [
    "app/promotions/routes.py",
    "app/promotions/service.py",
    "app/promotions/forms.py",
    "app/promotions/tokens.py",
    "app/models/promotion.py",
    "app/services/coupon_gateway.py",
    "app/services/checkout_service.py",
    "app/checkout/routes.py",
]
DANGEROUS_PATTERNS = {
    "shell execution": r"\bos\.system\(|\bsubprocess\b|\bos\.popen\(",
    "code evaluation": r"\beval\(|\bexec\(",
    "unsafe deserialization": r"\bpickle\b|\bmarshal\b|yaml\.load\(",
    "SQL built from strings": r"text\(\s*f[\"']|execute\(\s*f[\"']|\.format\([^)]*\)\s*\)\s*$",
    "raw HTML output": r"Markup\(|\|\s*safe\b",
}


@pytest.mark.parametrize("label, pattern", DANGEROUS_PATTERNS.items(), ids=DANGEROUS_PATTERNS)
def test_promotion_code_has_no_dangerous_sinks(label, pattern):
    """Small source check (SAST-style) over every file in the coupon data path."""
    root = Path(__file__).resolve().parents[1]
    hits = []
    for name in PROMOTION_SOURCE_FILES:
        for number, line in enumerate((root / name).read_text(encoding="utf-8").splitlines(), 1):
            if re.search(pattern, line):
                hits.append(f"{name}:{number}: {line.strip()}")
    assert hits == [], f"{label} found:\n" + "\n".join(hits)


def test_promotion_templates_do_not_disable_escaping():
    root = Path(__file__).resolve().parents[1] / "app" / "templates"
    templates = list((root / "promotions").glob("*.html")) + [root / "checkout" / "checkout.html"]
    for template in templates:
        text = template.read_text(encoding="utf-8")
        assert "|safe" not in text.replace(" ", ""), template.name
        assert "autoescape false" not in text, template.name


# --- A-SEC-02: XSS / unsafe output -------------------------------------------------


@pytest.mark.parametrize(
    "probe",
    [
        "<b>test</b>@example.com",
        '"><script>alert(1)</script>@example.com',
        "<img src=x onerror=alert(1)>",
    ],
)
def test_newsletter_form_echoes_input_as_text(app, client, outbox, probe):
    response = client.post("/newsletter/subscribe", data={"email": probe})
    html = response.get_data(as_text=True)

    assert response.status_code == 400
    assert "<script>alert(1)</script>" not in html
    assert "<b>test</b>" not in html
    assert "<img src=x" not in html
    assert "&lt;" in html  # the probe is shown back, but escaped


@pytest.mark.parametrize(
    "probe",
    ["<script>alert(1)</script>", "<b>test</b>", "%3Cscript%3Ealert(1)%3C/script%3E"],
)
def test_rejected_coupon_code_is_never_echoed(app, client, probe):
    user = make_user()
    product = make_product()
    login_with_cart(client, user, product)

    html = apply_coupon(client, probe).get_data(as_text=True)

    assert probe not in html
    assert "<script>alert(1)</script>" not in html
    assert UNIFORM_COUPON_ERROR in html


def test_stored_coupon_code_with_html_is_escaped_on_checkout_page(app, client):
    """An admin-created code containing HTML characters must stay inert."""
    hostile = '"><B>X</B><SCRIPT>ALERT(1)</SCRIPT>'
    user = make_user()
    product = make_product()
    make_coupon(hostile)
    login_with_cart(client, user, product)

    html = apply_coupon(client, hostile).get_data(as_text=True)

    assert "Discount: 2.00" in html  # the coupon really was applied
    assert "<SCRIPT>ALERT(1)</SCRIPT>" not in html
    assert '"><B>X</B>' not in html
    assert "&lt;SCRIPT&gt;" in html or "&#34;&gt;&lt;B&gt;" in html


def test_invalid_newsletter_confirmation_token_is_not_echoed(app, client):
    token = "<script>alert(1)</script>"

    response = client.get(f"/newsletter/confirm/{token}")

    assert response.status_code in (400, 404)
    assert "<script>alert(1)</script>" not in response.get_data(as_text=True)


# --- A-SEC-03: forgery, replay, double spending, enumeration, error leakage -----


def test_forged_discount_and_total_fields_are_ignored(app, client):
    user = make_user(credit="100.00")
    product = make_product(price="20.00")
    coupon = make_coupon("SAVE10")
    login_with_cart(client, user, product, quantity=2)

    page = apply_coupon(client, "SAVE10")
    form = payment_form(page)
    form.update(discount="999.00", total="0.01", subtotal="0.00", price="0.01",
                user_id="999", coupon_id="999")
    response = client.post("/checkout", data=form)

    assert response.status_code == 302
    order = db.session.scalar(select(Order))
    assert order.subtotal == Decimal("40.00")
    assert order.discount == Decimal("4.00")
    assert order.total == Decimal("36.00")
    assert credit_of(user) == Decimal("64.00")
    assert db.session.get(Coupon, coupon.id).used_count == 1


def test_coupon_cannot_be_added_on_final_post_without_a_matching_quote(app, client):
    user = make_user()
    product = make_product(price="20.00")
    make_coupon("SAVE10")
    login_with_cart(client, user, product)

    form = payment_form(client.get("/checkout"))  # quote made WITHOUT a coupon
    form["coupon_code"] = "SAVE10"  # attacker adds a coupon to the final POST
    client.post("/checkout", data=form)

    assert count(Order) == 0
    assert count(CouponRedemption) == 0
    assert credit_of(user) == Decimal("100.00")


def test_tampered_checkout_quote_is_rejected(app, client):
    user = make_user()
    product = make_product(price="20.00")
    login_with_cart(client, user, product)

    form = payment_form(client.get("/checkout"))
    form["checkout_quote"] = form["checkout_quote"][:-4] + "AAAA"
    client.post("/checkout", data=form)

    assert count(Order) == 0
    assert credit_of(user) == Decimal("100.00")


def test_replayed_final_payment_request_charges_once(app, client):
    """Replay the exact payment request with the browser's old session cookie."""
    user = make_user(credit="100.00")
    product = make_product(price="20.00")
    coupon = make_coupon("SAVE10", per_user_limit=None)  # only idempotency can stop it
    login_with_cart(client, user, product)

    form = payment_form(apply_coupon(client, "SAVE10"))
    old_cookie = client.get_cookie("session").value

    first = client.post("/checkout", data=form)
    client.set_cookie("session", old_cookie)  # restore cart + quote state
    second = client.post("/checkout", data=form, follow_redirects=True)

    assert first.status_code == 302
    assert second.status_code == 200
    assert count(Order) == 1
    assert count(CouponRedemption) == 1
    assert count(CreditLedger) == 1
    assert db.session.get(Coupon, coupon.id).used_count == 1
    assert credit_of(user) == Decimal("82.00")
    assert "Traceback" not in second.get_data(as_text=True)


def test_single_use_coupon_cannot_be_spent_on_a_second_order(app, client):
    user = make_user(credit="100.00")
    product = make_product(price="20.00")
    coupon = make_coupon("ONCE", max_uses=1, per_user_limit=1)
    login_with_cart(client, user, product)

    client.post("/checkout", data=payment_form(apply_coupon(client, "ONCE")))
    assert count(Order) == 1

    # Second order: refill the cart and try the same coupon again.
    with client.session_transaction() as browser_session:
        browser_session["cart"] = {str(product.id): 1}
    response = apply_coupon(client, "ONCE")

    assert UNIFORM_COUPON_ERROR in response.get_data(as_text=True)
    assert count(CouponRedemption) == 1
    assert db.session.get(Coupon, coupon.id).used_count == 1


def test_stale_coupon_in_quote_is_rejected_after_it_is_used_up(app, client):
    """Unexpected order: quote taken, coupon exhausted elsewhere, then pay."""
    user = make_user(credit="100.00")
    product = make_product(price="20.00")
    coupon = make_coupon("LAST", max_uses=1, per_user_limit=None)
    login_with_cart(client, user, product)
    form = payment_form(apply_coupon(client, "LAST"))

    coupon.used_count = 1  # another customer spent the last use meanwhile
    db.session.commit()
    client.post("/checkout", data=form)

    assert count(Order) == 0
    assert count(CouponRedemption) == 0
    assert credit_of(user) == Decimal("100.00")
    assert db.session.get(Product, product.id).stock == 10


def test_coupon_applied_then_cart_emptied_cannot_pay(app, client):
    user = make_user()
    product = make_product()
    make_coupon("SAVE10")
    login_with_cart(client, user, product)
    form = payment_form(apply_coupon(client, "SAVE10"))

    with client.session_transaction() as browser_session:
        browser_session["cart"] = {}
    client.post("/checkout", data=form)

    assert count(Order) == 0
    assert db.session.scalar(select(Coupon.used_count)) == 0


def test_failed_payment_does_not_consume_coupon(app, client):
    user = make_user(credit="5.00")  # not enough for 18.00
    product = make_product(price="20.00")
    coupon = make_coupon("SAVE10")
    login_with_cart(client, user, product)

    client.post("/checkout", data=payment_form(apply_coupon(client, "SAVE10")))

    assert count(Order) == 0
    assert count(CouponRedemption) == 0
    assert db.session.get(Coupon, coupon.id).used_count == 0
    assert credit_of(user) == Decimal("5.00")


def test_forwarded_personal_coupon_is_rejected_for_another_account(app, client):
    owner_email = "bob@example.com"
    make_user(email=owner_email)
    attacker = make_user(email="mallory@example.com")
    product = make_product()
    coupon = make_coupon(generate_welcome_coupon_code(), assigned_email=owner_email)
    login_with_cart(client, attacker, product)

    response = apply_coupon(client, coupon.code)

    assert UNIFORM_COUPON_ERROR in response.get_data(as_text=True)
    assert b"Discount: 0.00" in response.data


def test_personal_coupon_requires_confirmed_owner_account(app):
    """Registering the victim's email without confirming it must not unlock the coupon."""
    squatter = make_user(email="bob@example.com", confirmed=False)
    coupon = make_coupon(generate_welcome_coupon_code(), assigned_email="bob@example.com")

    result = validate_coupon(squatter.id, coupon.code, Decimal("50.00"), datetime.now(timezone.utc))

    assert result.valid is False


def _expired(c):
    c.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)


def _inactive(c):
    c.active = False


def _exhausted(c):
    c.max_uses = 1
    c.used_count = 1


def _personal(c):
    c.assigned_email = "someone.else@example.com"


@pytest.mark.parametrize(
    "code, change",
    [("NOPE123", None), ("SAVE10", _expired), ("SAVE10", _inactive),
     ("SAVE10", _exhausted), ("SAVE10", _personal)],
    ids=["unknown", "expired", "inactive", "exhausted", "other-recipient"],
)
def test_coupon_failures_are_indistinguishable(app, client, code, change):
    """No reason-specific message lets an attacker enumerate real codes."""
    user = make_user()
    product = make_product()
    coupon = make_coupon("SAVE10")
    if change:
        change(coupon)
        db.session.commit()
    login_with_cart(client, user, product)

    html = apply_coupon(client, code).get_data(as_text=True).lower()

    assert html.count(UNIFORM_COUPON_ERROR.lower()) == 1
    for leak in ("expired", "inactive", "already used", "used up", "not yours",
                 "another user", "does not exist", "unknown coupon", "limit"):
        assert leak not in html


def test_unexpected_checkout_error_does_not_leak_details(app, client, monkeypatch):
    user = make_user()
    product = make_product()
    make_coupon("SAVE10")
    login_with_cart(client, user, product)
    form = payment_form(apply_coupon(client, "SAVE10"))

    def boom(*args, **kwargs):
        raise RuntimeError("sqlite3 internal detail /srv/secureshop.db")

    monkeypatch.setattr("app.services.checkout_service.redeem_coupon", boom)
    html = client.post("/checkout", data=form, follow_redirects=True).get_data(as_text=True)

    assert "sqlite3 internal detail" not in html
    assert "Traceback" not in html
    assert "Checkout could not be completed" in html
    assert count(Order) == 0
    assert credit_of(user) == Decimal("100.00")


def test_coupon_actions_require_login(app, client):
    assert client.post("/checkout/apply-coupon", data={"coupon_code": "SAVE10"}).status_code == 302
    assert client.post("/checkout", data={}).status_code == 302
    assert count(Order) == 0


# --- newsletter abuse ---------------------------------------------------------------


def test_repeated_signup_and_reused_confirmation_link_issue_one_coupon(app, client, outbox):
    email = "reader@example.com"
    for _ in range(3):
        assert client.post("/newsletter/subscribe", data={"email": email}).status_code == 302
    assert count(NewsletterSubscriber) == 0  # nothing is created before confirmation

    token = make_newsletter_confirm_token(email)
    for _ in range(3):
        client.post(f"/newsletter/confirm/{token}", data={})

    assert count(NewsletterSubscriber) == 1
    assert count(Coupon) == 1
    coupon_emails = [m for m in outbox if "Coupon" in m["subject"]]
    assert len(coupon_emails) == 1


def test_case_variants_of_an_email_get_one_coupon(app, client, outbox):
    for variant in ("Reader@Example.com", "reader@example.com", "  READER@EXAMPLE.COM "):
        client.post(f"/newsletter/confirm/{make_newsletter_confirm_token(variant)}", data={})

    assert count(NewsletterSubscriber) == 1
    assert count(Coupon) == 1


def test_newsletter_does_not_reveal_whether_email_is_subscribed(app, client, outbox):
    email = "reader@example.com"
    client.post(
        f"/newsletter/confirm/{make_newsletter_confirm_token(email)}",
        data={},
        follow_redirects=True,  # show (and clear) the confirmation message
    )
    assert count(NewsletterSubscriber) == 1

    known = client.post("/newsletter/subscribe", data={"email": email}, follow_redirects=True)
    unknown = client.post(
        "/newsletter/subscribe", data={"email": "new@example.com"}, follow_redirects=True
    )

    def flashes(response):
        return re.findall(r'class="flash-message[^"]*">\s*(.*?)\s*</div>',
                          response.get_data(as_text=True), re.S)

    assert flashes(known) == flashes(unknown)
    assert known.status_code == unknown.status_code == 200


def test_confirmation_token_cannot_be_retargeted_to_another_email(app, client, outbox):
    token = make_newsletter_confirm_token("attacker@example.com")
    payload, _, signature = token.rpartition(".")
    forged = payload.replace("a", "b", 1) + "." + signature

    response = client.post(f"/newsletter/confirm/{forged}", data={})

    assert response.status_code == 400
    assert count(NewsletterSubscriber) == 0


def test_newsletter_coupon_codes_are_unguessable():
    codes = {generate_welcome_coupon_code() for _ in range(2000)}

    assert len(codes) == 2000  # no repeats
    for code in list(codes)[:50]:
        assert re.fullmatch(r"NL-[0-9A-F]{32}", code)  # 128 random bits
