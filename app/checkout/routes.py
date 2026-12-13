import secrets
from datetime import datetime, timezone
from decimal import Decimal

from flask import current_app, flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required
from itsdangerous import BadSignature, URLSafeTimedSerializer

from app.extensions import limiter
from app.services.checkout_service import build_checkout_preview, pay_for_cart
from app.services.cart_session import sanitize_cart
from . import bp


def _quote_serializer():
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt="checkout-quote")


@bp.post("/checkout/apply-coupon")
@login_required
@limiter.limit("10 per minute", key_func=lambda: f"user:{current_user.id}")
def apply_coupon():
    code = request.form.get("coupon_code", "").strip()
    cart = sanitize_cart(session.get("cart"))
    preview = build_checkout_preview(
        current_user,
        cart,
        code,
        datetime.now(timezone.utc),
    )
    if (
        code
        and not preview.cart.is_empty
        and not preview.cart.errors
        and preview.coupon_valid
        and preview.coupon_id is not None
    ):
        session["checkout_coupon_code"] = code
    else:
        session.pop("checkout_coupon_code", None)
        flash("This coupon cannot be applied.")
    return redirect(url_for("checkout.checkout"))


@bp.route("/checkout", methods=["GET", "POST"])
@login_required
def checkout():
    cart = sanitize_cart(session.get("cart"))
    if request.method == "POST":
        code = request.form.get("coupon_code", "").strip()
        key = request.form.get("idempotency_key", "")
        token = request.form.get("checkout_quote", "")
        try:
            quote = _quote_serializer().loads(token, max_age=600)
            expected_total = Decimal(quote["total"])
            quote_is_current = (
                quote["user_id"] == current_user.id
                and quote["cart"] == [[key, quantity] for key, quantity in sorted(cart.items())]
                and quote["coupon_code"] == code
                and quote["idempotency_key"] == key
                and expected_total.is_finite()
            )
        except (BadSignature, KeyError, TypeError, ValueError):
            quote_is_current = False
            expected_total = None
        if not key or len(key) > 64 or not quote_is_current:
            flash("Please review checkout and try again.")
            return redirect(url_for("checkout.checkout"))
        try:
            order = pay_for_cart(
                current_user,
                cart,
                code,
                key,
                datetime.now(timezone.utc),
                expected_total=expected_total,
            )
        except ValueError as exc:
            flash(str(exc))
            return redirect(url_for("checkout.checkout"))
        except Exception:
            flash("Checkout could not be completed. Please review your cart and try again.")
            return redirect(url_for("checkout.checkout"))
        session["cart"] = {}
        session.pop("checkout_coupon_code", None)
        flash(f"Order #{order.id} placed successfully.")
        return redirect(url_for("checkout.checkout"))

    code = session.get("checkout_coupon_code", "")
    preview = build_checkout_preview(current_user, cart, code, datetime.now(timezone.utc))
    idempotency_key = secrets.token_urlsafe(32)
    quote_token = _quote_serializer().dumps(
        {
            "user_id": current_user.id,
            "cart": sorted(cart.items()),
            "coupon_code": code,
            "idempotency_key": idempotency_key,
            "total": str(preview.total),
        }
    )
    return render_template("checkout/checkout.html", preview=preview, coupon_code=code,
                           idempotency_key=idempotency_key, quote_token=quote_token)
