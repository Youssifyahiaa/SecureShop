"""Response hardening applied to every response (RT-S03, RT-S02).

Registered once in create_app(). Owner: Youssef.

RT-S03  Browser security headers on every response, static files included.
RT-S02  Cache-Control: no-store on every response to a logged-in user and on the
        login / register / confirm / password-reset pages, so a shared browser,
        proxy or the back button cannot show account data after logout.
        Static files are left with Flask's normal caching.

Content-Security-Policy notes
-----------------------------
The templates contain no inline <script>, no on*= event handlers and no external
URLs (no CDN, no remote images: products have no image_url in the seed data), so
scripts, images, forms, frames and plugins are locked to this origin.

style-src needs 'unsafe-inline' because some templates still use inline styles:
    admin/dashboard.html  (<style> block)
    admin/audit_logs.html, admin/users.html, auth/login.html,
    promotions/confirm.html  (style="..." attributes)
Inline CSS cannot run code, so the exception covers styles only, never scripts.
Moving those styles into static/css/style.css would allow style-src 'self'.

HSTS is not sent: the demo runs on plain http://127.0.0.1. In production, behind
HTTPS, add  Strict-Transport-Security: max-age=31536000; includeSubDomains.
"""
from flask import request
from flask_login import current_user

CONTENT_SECURITY_POLICY = "; ".join(
    (
        "default-src 'self'",
        "script-src 'self'",
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data:",
        "form-action 'self'",
        "frame-ancestors 'none'",
        "base-uri 'self'",
        "object-src 'none'",
    )
)

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Content-Security-Policy": CONTENT_SECURITY_POLICY,
}

# Pages that show or accept credentials / one-time links, even for anonymous visitors.
NO_STORE_ENDPOINTS = frozenset(
    {
        "auth.login",
        "auth.register",
        "auth.confirm_email",
        "auth.reset_request",
        "auth.reset_password",
    }
)


def _is_static(endpoint):
    return endpoint is not None and (endpoint == "static" or endpoint.endswith(".static"))


def _needs_no_store():
    if _is_static(request.endpoint):
        return False
    if request.endpoint in NO_STORE_ENDPOINTS:
        return True
    return bool(current_user.is_authenticated)


def apply_security_headers(response):
    # setdefault: a route that already sends a stricter value (e.g. the reset page's
    # Referrer-Policy: no-referrer) keeps it.
    for name, value in SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)
    if _needs_no_store():
        response.headers["Cache-Control"] = "no-store"
        response.headers["Pragma"] = "no-cache"
    return response


def register_security_headers(app):
    app.after_request(apply_security_headers)
