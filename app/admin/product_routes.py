"""Admin product management: create, edit, activate / deactivate.

Owner: Mark. Uses the shared Product model with its exact agreed fields, so no
migration is needed. Products are never deleted: order_items refer to them,
so an administrator deactivates a product instead (it then disappears from
the public catalogue).
"""
import re
from decimal import Decimal

from flask import (
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.admin import bp
from app.admin.audit import log_event
from app.admin.decorators import admin_required
from app.extensions import db
from app.models.product import Product

# Strict whitelists: anything else is rejected on the server.
SKU_RE = re.compile(r"[A-Za-z0-9._-]{1,64}")
PRICE_RE = re.compile(r"\d{1,8}(\.\d{1,2})?", re.ASCII)
STOCK_RE = re.compile(r"\d{1,7}", re.ASCII)
IMAGE_URL_RE = re.compile(r"(/static/|https://)[^\s<>\"'\\]+")
MAX_NAME = 200
MAX_DESCRIPTION = 2000
MAX_IMAGE_URL = 500
MAX_LIST = 200


def _blank_form():
    return {
        "sku": "",
        "name": "",
        "description": "",
        "price": "0.00",
        "stock": "0",
        "image_url": "",
        "active": True,
    }


def _form_from(product):
    return {
        "sku": product.sku,
        "name": product.name,
        "description": product.description or "",
        "price": f"{product.price:.2f}",
        "stock": str(product.stock),
        "image_url": product.image_url or "",
        "active": bool(product.active),
    }


def _read_form():
    """Raw text of every field, used to validate and to refill the form."""
    return {
        "sku": request.form.get("sku", "").strip(),
        "name": request.form.get("name", "").strip(),
        "description": request.form.get("description", "").strip(),
        "price": request.form.get("price", "").strip(),
        "stock": request.form.get("stock", "").strip(),
        "image_url": request.form.get("image_url", "").strip(),
        "active": request.form.get("active") == "1",
    }


def _validate(raw):
    """Return (clean values, errors). Clean values are None if invalid."""
    errors = []
    if not SKU_RE.fullmatch(raw["sku"]):
        errors.append(
            "SKU must be 1-64 characters: letters, digits, dot, dash or underscore."
        )
    if not 1 <= len(raw["name"]) <= MAX_NAME:
        errors.append(f"Name is required (up to {MAX_NAME} characters).")
    if len(raw["description"]) > MAX_DESCRIPTION:
        errors.append(f"Description can be up to {MAX_DESCRIPTION} characters.")
    if not PRICE_RE.fullmatch(raw["price"]):
        errors.append(
            "Price must be a number from 0 to 99999999.99 with at most 2 decimals."
        )
    if not STOCK_RE.fullmatch(raw["stock"]):
        errors.append("Stock must be a whole number from 0 to 9999999.")
    image = raw["image_url"]
    if image and (len(image) > MAX_IMAGE_URL or not IMAGE_URL_RE.fullmatch(image)):
        errors.append(
            f"Image URL must start with /static/ or https:// "
            f"(up to {MAX_IMAGE_URL} characters)."
        )
    if errors:
        return None, errors
    return {
        "sku": raw["sku"],
        "name": raw["name"],
        "description": raw["description"],
        "price": Decimal(raw["price"]).quantize(Decimal("0.01")),
        "stock": int(raw["stock"]),
        "image_url": image or None,
        "active": raw["active"],
    }, []


def _sku_taken(sku, exclude_id=None):
    statement = select(Product.id).where(Product.sku == sku)
    if exclude_id is not None:
        statement = statement.where(Product.id != exclude_id)
    return db.session.scalar(statement) is not None


def _audit(event_type, details):
    """Record the action. A failed audit write must not break the admin."""
    try:
        log_event(event_type, actor_id=current_user.id, details=details)
    except Exception:
        current_app.logger.exception("Failed to record product audit event.")


@bp.get("/products")
@admin_required
def products():
    items = db.session.execute(
        select(Product).order_by(Product.id).limit(MAX_LIST)
    ).scalars().all()
    return render_template("admin/products.html", products=items)


@bp.route("/products/new", methods=["GET", "POST"])
@admin_required
def product_new():
    if request.method == "GET":
        return render_template(
            "admin/product_form.html", form=_blank_form(), errors=[], product=None
        )

    raw = _read_form()
    values, errors = _validate(raw)
    if not errors and _sku_taken(values["sku"]):
        errors.append("This SKU is already used by another product.")

    if not errors:
        product = Product(**values)
        db.session.add(product)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            errors.append(
                "The database rejected these values "
                "(duplicate SKU, negative price or negative stock)."
            )
        else:
            _audit("product_created", {"product_id": product.id, "sku": product.sku})
            flash("Product created.")
            return redirect(url_for("admin.products"))

    return render_template(
        "admin/product_form.html", form=raw, errors=errors, product=None
    ), 400


@bp.route("/products/<int:product_id>/edit", methods=["GET", "POST"])
@admin_required
def product_edit(product_id):
    product = db.session.get(Product, product_id)
    if product is None:
        abort(404)

    if request.method == "GET":
        return render_template(
            "admin/product_form.html",
            form=_form_from(product),
            errors=[],
            product=product,
        )

    raw = _read_form()
    values, errors = _validate(raw)
    if not errors and _sku_taken(values["sku"], product.id):
        errors.append("This SKU is already used by another product.")

    if not errors:
        changed = [key for key, value in values.items() if getattr(product, key) != value]
        for key, value in values.items():
            setattr(product, key, value)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            errors.append(
                "The database rejected these values "
                "(duplicate SKU, negative price or negative stock)."
            )
        else:
            if changed:
                _audit(
                    "product_updated",
                    {"product_id": product_id, "changed_fields": changed},
                )
            flash("Product updated.")
            return redirect(url_for("admin.products"))

    return render_template(
        "admin/product_form.html", form=raw, errors=errors, product=product
    ), 400


@bp.post("/products/<int:product_id>/active")
@admin_required
def product_set_active(product_id):
    product = db.session.get(Product, product_id)
    if product is None:
        abort(404)

    # Explicit target state (not a blind toggle), so a double click is harmless.
    state = request.form.get("active", "")
    if state not in {"0", "1"}:
        abort(400)
    product.active = state == "1"

    try:
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise

    _audit(
        "product_activated" if product.active else "product_deactivated",
        {"product_id": product_id},
    )
    flash("Product activated." if product.active else "Product deactivated.")
    return redirect(url_for("admin.products"))