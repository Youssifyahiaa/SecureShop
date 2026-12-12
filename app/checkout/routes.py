import secrets
from datetime import datetime, timezone

from flask import flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required

from app.services.checkout_service import build_checkout_preview, pay_for_cart
from app.services.cart_session import sanitize_cart
from . import bp


@bp.route("/checkout", methods=["GET", "POST"])
@login_required
def checkout():
    cart = sanitize_cart(session.get("cart"))
    if request.method == "POST":
        code = request.form.get("coupon_code", "").strip()
        key = request.form.get("idempotency_key", "")
        if not key or len(key) > 64:
            flash("Please review checkout and try again.")
            return redirect(url_for("checkout.checkout"))
        try:
            order = pay_for_cart(current_user, cart, code, key, datetime.now(timezone.utc))
        except ValueError as exc:
            flash(str(exc))
            return redirect(url_for("checkout.checkout", coupon=code))
        except Exception:
            flash("Checkout could not be completed. Please review your cart and try again.")
            return redirect(url_for("checkout.checkout"))
        session["cart"] = {}
        flash(f"Order #{order.id} placed successfully.")
        return redirect(url_for("checkout.checkout"))

    code = request.args.get("coupon", "")
    preview = build_checkout_preview(current_user, cart, code, datetime.now(timezone.utc))
    return render_template("checkout/checkout.html", preview=preview, coupon_code=code,
                           idempotency_key=secrets.token_urlsafe(32))
