"""Admin product management: access control, validation, catalogue effect, audit, CSRF."""
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from flask import abort
from flask_login import login_user

from app import create_app
from app.config import TEST_CONFIG
from app.extensions import db
from app.models.audit_log import AuditLog
from app.models.product import Product
from app.models.user import User


def make_user(email, role="customer"):
    user = User(
        name=role.title(),
        email=email,
        password_hash="test-only-secret-hash",
        role=role,
        confirmed_at=datetime.now(timezone.utc),
    )
    db.session.add(user)
    db.session.commit()
    return user


def make_product(sku="P-1", name="Mug", price="10.00", stock=5, active=True):
    product = Product(
        sku=sku, name=name, description="", price=Decimal(price), stock=stock, active=active
    )
    db.session.add(product)
    db.session.commit()
    return product


def add_login_route(app):
    def test_login(user_id):
        user = db.session.get(User, user_id)
        if user is None:
            abort(404)
        login_user(user)
        return "", 204

    if "test_admin_products_login" not in app.view_functions:
        app.add_url_rule(
            "/_test/admin-products-login/<int:user_id>",
            endpoint="test_admin_products_login",
            view_func=test_login,
            methods=["POST"],
        )


def login_as(client, user):
    assert client.post(f"/_test/admin-products-login/{user.id}").status_code == 204


def as_admin(app, client):
    add_login_route(app)
    login_as(client, make_user("admin-products@test.com", role="admin"))


def valid_form(**overrides):
    data = {
        "sku": "NEW-1",
        "name": "New Product",
        "description": "A product",
        "price": "12.50",
        "stock": "7",
        "image_url": "",
        "active": "1",
    }
    data.update(overrides)
    return data


ADMIN_URLS = [
    ("get", "/admin/products"),
    ("get", "/admin/products/new"),
    ("post", "/admin/products/new"),
    ("get", "/admin/products/1/edit"),
    ("post", "/admin/products/1/edit"),
    ("post", "/admin/products/1/active"),
]


@pytest.mark.parametrize("method,url", ADMIN_URLS)
def test_visitor_is_redirected_to_login(app, client, method, url):
    response = getattr(client, method)(url)
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


@pytest.mark.parametrize("method,url", ADMIN_URLS)
def test_customer_gets_403(app, client, method, url):
    add_login_route(app)
    make_product()
    login_as(client, make_user("customer-products@test.com"))
    assert getattr(client, method)(url, data=valid_form()).status_code == 403


def test_admin_sees_list_including_inactive(app, client):
    as_admin(app, client)
    make_product(sku="A-1", name="Visible Item")
    make_product(sku="B-1", name="Hidden Item", active=False)
    response = client.get("/admin/products")
    assert response.status_code == 200
    assert b"Visible Item" in response.data
    assert b"Hidden Item" in response.data


def test_admin_can_open_new_and_edit_forms(app, client):
    as_admin(app, client)
    product = make_product()
    assert client.get("/admin/products/new").status_code == 200
    assert client.get(f"/admin/products/{product.id}/edit").status_code == 200


def test_edit_unknown_product_is_404(app, client):
    as_admin(app, client)
    assert client.get("/admin/products/9999/edit").status_code == 404
    assert client.post("/admin/products/9999/active", data={"active": "0"}).status_code == 404

def test_admin_creates_product_and_it_is_public(app, client):
    as_admin(app, client)
    response = client.post("/admin/products/new", data=valid_form())
    assert response.status_code == 302
    product = Product.query.filter_by(sku="NEW-1").one()
    assert product.price == Decimal("12.50")
    assert product.stock == 7
    assert product.active is True
    assert b"New Product" in client.get("/products").data


BAD_VALUES = [
    {"price": "-1"},
    {"price": "100000000"},
    {"price": "1.234"},
    {"price": "abc"},
    {"price": "\u0661\u0662"},
    {"stock": "-1"},
    {"stock": "1.5"},
    {"stock": "99999999"},
    {"sku": "bad sku!"},
    {"sku": ""},
    {"name": ""},
    {"name": "x" * 201},
    {"image_url": "javascript:alert(1)"},
    {"image_url": "http://example.com/a.png"},
]


@pytest.mark.parametrize("bad", BAD_VALUES)
def test_invalid_values_are_rejected_and_nothing_is_saved(app, client, bad):
    as_admin(app, client)
    response = client.post("/admin/products/new", data=valid_form(**bad))
    assert response.status_code == 400
    assert Product.query.count() == 0


def test_duplicate_sku_is_rejected_on_create(app, client):
    as_admin(app, client)
    make_product(sku="DUP-1")
    response = client.post("/admin/products/new", data=valid_form(sku="DUP-1"))
    assert response.status_code == 400
    assert Product.query.count() == 1


def test_duplicate_sku_is_rejected_on_edit(app, client):
    as_admin(app, client)
    make_product(sku="ONE-1")
    other = make_product(sku="TWO-1")
    response = client.post(f"/admin/products/{other.id}/edit", data=valid_form(sku="ONE-1"))
    assert response.status_code == 400
    assert db.session.get(Product, other.id).sku == "TWO-1"


def test_admin_edits_product(app, client):
    as_admin(app, client)
    product = make_product(sku="ED-1", price="10.00")
    response = client.post(
        f"/admin/products/{product.id}/edit",
        data=valid_form(sku="ED-1", name="Renamed", price="99.99", stock="3"),
    )
    assert response.status_code == 302
    db.session.expire_all()
    changed = db.session.get(Product, product.id)
    assert changed.name == "Renamed"
    assert changed.price == Decimal("99.99")
    assert changed.stock == 3

def test_deactivate_hides_product_and_activate_restores_it(app, client):
    as_admin(app, client)
    product = make_product(sku="VIS-1", name="Toggle Item")
    assert b"Toggle Item" in client.get("/products").data
    assert client.post(f"/admin/products/{product.id}/active", data={"active": "0"}).status_code == 302
    assert b"Toggle Item" not in client.get("/products").data
    assert client.get(f"/products/{product.id}").status_code == 404
    assert client.post(f"/admin/products/{product.id}/active", data={"active": "1"}).status_code == 302
    assert b"Toggle Item" in client.get("/products").data
    assert client.get(f"/products/{product.id}").status_code == 200


@pytest.mark.parametrize("value", ["", "2", "true", "-1"])
def test_invalid_active_value_is_400(app, client, value):
    as_admin(app, client)
    product = make_product()
    assert client.post(f"/admin/products/{product.id}/active", data={"active": value}).status_code == 400
    assert db.session.get(Product, product.id).active is True


def test_active_route_rejects_get(app, client):
    as_admin(app, client)
    product = make_product()
    assert client.get(f"/admin/products/{product.id}/active").status_code == 405
    assert db.session.get(Product, product.id).active is True


def test_no_delete_route_exists(app, client):
    as_admin(app, client)
    product = make_product()
    assert client.delete(f"/admin/products/{product.id}").status_code in (404, 405)
    assert client.post(f"/admin/products/{product.id}/delete").status_code == 404
    assert db.session.get(Product, product.id) is not None


def test_actions_are_written_to_the_audit_log(app, client):
    as_admin(app, client)
    client.post("/admin/products/new", data=valid_form(sku="AUD-1"))
    product = Product.query.filter_by(sku="AUD-1").one()
    client.post(f"/admin/products/{product.id}/edit", data=valid_form(sku="AUD-1", name="Changed"))
    client.post(f"/admin/products/{product.id}/active", data={"active": "0"})
    events = {row.event_type for row in AuditLog.query.all()}
    assert {"product_created", "product_updated", "product_deactivated"} <= events


def test_script_in_product_name_is_escaped_on_admin_list(app, client):
    as_admin(app, client)
    make_product(sku="XSS-1", name="<script>alert(1)</script>")
    body = client.get("/admin/products").data
    assert b"<script>alert(1)</script>" not in body
    assert b"&lt;script&gt;" in body

@pytest.mark.parametrize(
    "url,data",
    [
        ("/admin/products/new", valid_form(sku="CSRF-NEW")),
        ("/admin/products/{id}/edit", valid_form(sku="CSRF-1", name="Hacked")),
        ("/admin/products/{id}/active", {"active": "0"}),
    ],
)
def test_csrf_blocks_admin_product_posts(url, data):
    csrf_app = create_app(dict(TEST_CONFIG, WTF_CSRF_ENABLED=True))
    with csrf_app.app_context():
        db.create_all()
        add_login_route(csrf_app)
        product = make_product(sku="CSRF-1", name="Original")
        admin = make_user("csrf-admin@test.com", role="admin")
        client = csrf_app.test_client()
        # the test-only login route is exempt from CSRF so we can sign in
        from app.extensions import csrf as csrf_ext  # noqa: PLC0415
        csrf_ext.exempt(csrf_app.view_functions["test_admin_products_login"])
        login_as(client, admin)
        before = db.session.get(Product, product.id)
        before_state = (before.name, before.active)
        response = client.post(url.format(id=product.id), data=data)
        assert response.status_code == 400
        db.session.expire_all()
        after = db.session.get(Product, product.id)
        assert (after.name, after.active) == before_state
        assert Product.query.filter_by(sku="CSRF-NEW").count() == 0
        db.session.remove()