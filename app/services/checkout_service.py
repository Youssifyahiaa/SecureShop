"""Server-owned cart totals and atomic checkout payment."""
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select, update

from app.extensions import db
from app.models.product import Product
from app.models.user import User
from app.models.order import CreditLedger, Order, OrderItem
from app.promotions.service import CouponUnavailable, redeem_coupon
from app.services import coupon_gateway
from app.services.cart_session import sanitize_cart

CENT = Decimal("0.01")
ZERO = Decimal("0.00")


def money(value):
    """Convert to Decimal with exactly two decimal places (ROUND_HALF_UP)."""
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class CartLine:
    product_id: int
    name: str
    unit_price: Decimal
    quantity: int
    line_total: Decimal


@dataclass
class CartResult:
    lines: list = field(default_factory=list)
    subtotal: Decimal = ZERO
    errors: list = field(default_factory=list)

    @property
    def is_empty(self):
        return not self.lines


@dataclass
class CheckoutPreview:
    cart: CartResult
    discount: Decimal
    total: Decimal
    credit_balance: Decimal
    coupon_reason: str
    can_pay: bool
    coupon_valid: bool
    coupon_id: int | None


def calculate_cart(user, session_cart):
    """Price the session cart from the database. `user` is accepted for future per-user rules."""
    result = CartResult()
    subtotal = ZERO
    for key, quantity in sanitize_cart(session_cart).items():
        product = db.session.get(Product, int(key))
        if product is None:
            result.errors.append("An item in your cart is no longer available and was removed.")
            continue
        if not product.active:
            result.errors.append(f"{product.name} is no longer available.")
        elif quantity > product.stock:
            result.errors.append(f"Only {product.stock} left of {product.name}")
        unit_price = money(product.price)
        line_total = money(unit_price * quantity)
        result.lines.append(CartLine(product.id, product.name, unit_price, quantity, line_total))
        subtotal += line_total
    result.subtotal = money(subtotal)
    return result


def build_checkout_preview(user, session_cart, coupon_code=None, now=None):
    """Server-computed totals for the checkout page; nothing here is taken from the client.

    Read-only: runs with autoflush off so an unsaved in-memory change (e.g. to the user's
    credit_balance) is never written by the queries here and never affects the result.
    """
    with db.session.no_autoflush:
        return _build_preview(user, session_cart, coupon_code, now)


def _build_preview(user, session_cart, coupon_code, now):
    cart = calculate_cart(user, session_cart)

    discount = ZERO
    coupon_reason = ""
    coupon_valid = False
    coupon_id = None
    code = coupon_code.strip() if isinstance(coupon_code, str) else ""
    if code:
        outcome = coupon_gateway.validate_coupon(user.id, code, cart.subtotal, now)
        coupon_reason = outcome.reason or ""
        if outcome.valid:
            discount = min(max(money(outcome.discount), ZERO), cart.subtotal)
            coupon_valid = True
            coupon_id = outcome.coupon_id

    total = max(money(cart.subtotal - discount), ZERO)

    # Stored balance straight from the users table, never the in-memory attribute.
    stored = db.session.execute(select(User.credit_balance).where(User.id == user.id)).scalar_one_or_none()
    credit_balance = money(stored if stored is not None else ZERO)

    can_pay = (not cart.is_empty) and not cart.errors and total <= credit_balance
    return CheckoutPreview(
        cart,
        discount,
        total,
        credit_balance,
        coupon_reason,
        can_pay,
        coupon_valid,
        coupon_id,
    )


def pay_for_cart(user, session_cart, coupon_code, idempotency_key, now=None, expected_total=None):
    """Revalidate and atomically charge store credit, stock and coupon use."""
    from datetime import datetime, timezone

    now = now or datetime.now(timezone.utc)
    try:
        preview = build_checkout_preview(user, session_cart, coupon_code, now)
        code = coupon_code.strip() if isinstance(coupon_code, str) else ""
        if code and (not preview.coupon_valid or preview.coupon_id is None):
            raise ValueError("This coupon cannot be applied.")
        if expected_total is not None and preview.total != money(expected_total):
            raise ValueError("Checkout total changed. Please review checkout and try again.")
        if not preview.can_pay:
            raise ValueError("Your cart or balance changed. Review checkout and try again.")

        discount = preview.discount
        total = preview.total

        # Debit conditionally so concurrent checkouts cannot overspend.
        debit = db.session.execute(
            update(User).where(User.id == user.id, User.credit_balance >= total)
            .values(credit_balance=User.credit_balance - total)
        )
        if debit.rowcount != 1:
            raise ValueError("Your credit balance is insufficient.")

        order = Order(user_id=user.id, status="paid", subtotal=preview.cart.subtotal,
                      discount=discount, total=total, idempotency_key=idempotency_key)
        order.items.extend(OrderItem(product_id=line.product_id, quantity=line.quantity,
                                     unit_price_snapshot=line.unit_price) for line in preview.cart.lines)
        db.session.add(order)
        db.session.flush()

        if code:
            redeem_coupon(preview.coupon_id, user.id, order.id)

        for line in preview.cart.lines:
            changed = db.session.execute(
                update(Product).where(Product.id == line.product_id, Product.active.is_(True),
                                      Product.stock >= line.quantity)
                .values(stock=Product.stock - line.quantity)
            )
            if changed.rowcount != 1:
                raise ValueError("Stock changed while checking out. Review your cart and try again.")

        db.session.expire(user, ["credit_balance"])
        balance = db.session.scalar(select(User.credit_balance).where(User.id == user.id))
        db.session.add(CreditLedger(user_id=user.id, order_id=order.id, change=-total,
                                    balance_after=money(balance), reason="checkout"))
        db.session.commit()
        return order
    except Exception:
        db.session.rollback()
        raise
