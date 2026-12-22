# SecureShop architecture overview

This page describes what is on `main` today. Every table, column and constraint is in
[erd.md](erd.md). Evidence that the merged auth flows still work is in
[auth_regression.md](auth_regression.md).

## Layers

```mermaid
flowchart LR
    B[Browser] -->|HTTP form posts + session cookie| R
    subgraph Server["Flask app (create_app)"]
        R["Routes / blueprints<br/>main, auth, catalog, cart, promotions,<br/>checkout, account, admin"]
        C["Checks<br/>CSRF (Flask-WTF) · WTForms validation<br/>rate limits (Flask-Limiter)<br/>authentication (Flask-Login) · admin_required + session risk"]
        S["Services<br/>app/services, promotions/service.py,<br/>admin/audit.py"]
        O["SQLAlchemy ORM models (see erd.md)<br/>User, Order, OrderItem, CreditLedger, Product,<br/>Coupon, CouponRedemption, NewsletterSubscriber, AuditLog"]
        R --> C --> S --> O
    end
    O -->|parameterised SQL, FK + CHECK constraints| D[(SQLite<br/>instance/secureshop.db<br/>+ purchases view)]
    X[("database/secureshop_shared.db<br/>tracked demo DB, read-only for the app")] -.->|"flask use-shared-db copies, then migrates"| D
    S -.->|no MAIL_SERVER| M[/"Dev outbox<br/>instance/dev_mail/*.txt"/]
```

## Blueprints and owners

| Blueprint | Routes on `main` | Owner |
|---|---|---|
| `main` | `/` | Youssef |
| `auth` | `/register`, `/confirm/<token>`, `/login`, `/logout`, `/reset-password`, `/reset-password/<token>` | Youssef |
| `catalog` | `/products`, `/products/<id>` | Mark |
| `cart` | `/cart`, `/cart/add/<id>`, `/cart/update/<id>`, `/cart/remove/<id>` | Mark |
| `promotions` | `/newsletter/subscribe`, `/newsletter/confirm/<token>` | Ali |
| `checkout` | `/checkout` (GET, POST), `/checkout/apply-coupon` (POST) | Askar |
| `account` | `/account/`, `/account/profile` (GET, POST) | Sandy |
| `admin` | `/admin/`, `/admin/users`, `/admin/audit-logs`, `/admin/users/<id>/role` (POST) | Sandy |
| `admin` (product management, `app/admin/product_routes.py`) | `/admin/products`, `/admin/products/new` (GET, POST), `/admin/products/<id>/edit` (GET, POST), `/admin/products/<id>/active` (POST) | Mark |

Shared code: `app/extensions.py` (db, csrf, limiter, login_manager, migrate),
`app/services/` (session-cart sanitiser, server-side cart totals, checkout payment, coupon
gateway), `app/admin/audit.py` (audit-log writer), and `app/errors.py` (generic error pages for 400/403/404/413/429/500).

## Example request: `POST /login`

1. **Browser → Flask.** The form posts `email`, `password` and the hidden `csrf_token`.
2. **Rate limit.** Flask-Limiter allows 5 login POSTs per minute per IP. Above that the user gets a generic 429 page.
3. **CSRF + validation.** `LoginForm` (Flask-WTF) rejects a missing or wrong CSRF token, lower-cases the email and enforces length limits.
4. **Lookup + verify.** The ORM loads the user by email with a parameterised query, and `User.check_password` verifies the Argon2id hash. An unknown email and a wrong password get the same message: *"Invalid email or password."*
5. **Confirmation check.** Unconfirmed accounts are refused. This happens only after the password was correct, so it does not reveal which emails are registered.
6. **Session.** `session.clear()` blocks session fixation. Only a sanitised guest cart is carried over. `login_user()` stores `"<id>:<session_version>"`, so a later password reset invalidates the session. Login baseline values (user-agent hash, IP, role, time) and an empty `admin_request_timestamps` list are recorded in the session for the admin session-risk check.
7. **Redirect.** `?next=` is followed only if it is a relative path on this site (no open redirect).

## Checkout and coupon payment

`GET /checkout` computes prices and the coupon preview from database records. `POST /checkout/apply-coupon`
validates without redeeming and is limited to 10 attempts per minute per
authenticated user; failures use the same generic message. The payment form carries a signed,
short-lived quote bound to that user, cart, coupon code and idempotency key. A stale quote or changed
total requires a fresh review. On final POST, checkout validates again, conditionally debits credit,
creates the order, flushes it, redeems the validated coupon ID, conditionally decrements stock, adds
the credit-ledger entry and commits once. Failures roll back the transaction.

## Databases: local and shared demo

The app only ever opens `instance/secureshop.db` (Git-ignored). `database/secureshop_shared.db` is
a committed demo database that gives the whole team identical starting data:

- `flask --app app build-shared-db` (DB owner only, `SECURESHOP_ENV=development`) deletes the
  file and rebuilds it from scratch with a separate app instance bound to it: every Alembic
  migration, then the `seed-dev` data (demo customer and admin, six team customers with 1000.00
  seed credit each, demo products, `WELCOME10`). It never copies the local database, so audit
  logs, orders and other local activity cannot be committed.
- `flask --app app use-shared-db --yes` copies it over the local database and runs
  `upgrade head`, so a copy built before newer migrations is brought up to date.

Purchases made while running the app go to the local copy, so the tracked file stays unchanged
and `git pull` does not conflict on it.

The `purchases` SQL view (`order_items JOIN orders`) exposes each purchase as
`user_id`, `product_id`, `quantity`, `unit_price_snapshot`, `order_id`, `purchased_at`. It stores no
data and is not mapped by any model; see [erd.md](erd.md#purchases-view-migration-a7d3e5f1b2c4).

## Account and admin

All `/account` routes need a logged-in user (`@login_required`) and read or change only
`current_user`'s own data. The dashboard lists only that user's orders. The profile form changes
only `name`. Each successful change writes a `profile_updated` audit event.

All `/admin` routes use `@admin_required` (`app/admin/decorators.py`):

1. Anonymous users are sent to `/login`. Logged-in non-admins get 403.
2. The decorator appends the request time to `session["admin_request_timestamps"]` (last 30 kept).
3. `assess_session_risk` scores the session against the login baseline: freshness, permanence,
   user-agent hash and IP changes, role change since login, and request bursts in the last 60 s.
4. `decide_admin_risk` maps the score to an action. Under 30: allow. 30 to 99: audit the decision
   and return 403. 100: audit, log the user out, clear the session and return 403. A failed audit
   write never turns a denial into an allow.

`POST /admin/users/<id>/role` accepts only `customer` or `admin`. It does nothing if the role is
unchanged, and refuses to let an admin remove their own admin role. It commits the change and then
writes a `role_changed` audit event (old and new role, actor) through `log_event`. `log_event`
uses its own transaction, redacts sensitive keys and caps `details` at 2048 bytes.
`/admin/audit-logs` displays those events.

### Admin product management (owner: Mark)

`/admin/products` lists every product, active or not. `/admin/products/new` and
`/admin/products/<id>/edit` create and edit a product, and `POST /admin/products/<id>/active`
activates or deactivates it. Every route uses the same `@admin_required` decorator, and every form
carries a CSRF token. The server validates each field against a whitelist: SKU (letters, digits,
`._-`, 1 to 64 characters, unique), name (required, up to 200), description (up to 2000), price
(0 to 99999999.99, at most 2 decimals), stock (whole number, 0 to 9999999) and `image_url`. Each
create, edit and activate/deactivate writes an audit event through `log_event`. A deactivated
product is hidden from `/products`, its detail page returns 404, and the cart refuses it. There is no navigation link to these pages yet; they are reached by URL.

Known limitation: `image_url` validation is loose (it accepts `https://` and unnormalized
`/static/` paths). The field is admin-only and is not rendered as an image in any template, and
the CSP `img-src 'self' data:` would block an external image. A strict `/static/` pattern and
tests are planned (Mark).

## Trust boundaries and controls

| Boundary | What crosses it | Controls in place |
|---|---|---|
| **Browser ↔ server** | Form data, URL parameters, session cookie | CSRF token on every POST. Server-side WTForms validation. Rate limits on register, login, reset, newsletter and coupon application. Session cookie is `HttpOnly`, `SameSite=Lax`, and `Secure` when `SESSION_COOKIE_SECURE=true`. Session lifetime 30 min. 1 MB request limit. Jinja2 auto-escaping. Generic error pages with no stack traces. Login and reset responses do not reveal whether an account exists. Prices, totals, roles and credit are never taken from the client. The session cart holds only product ids and quantities, and is sanitised on every read. |
| **Server ↔ database** | ORM queries and writes | SQLAlchemy builds parameterised queries. Passwords are stored only as Argon2id hashes. Money is `Numeric(10,2)` / `Decimal`. CHECK constraints (non-negative balances and totals, positive quantities), foreign keys (enabled on every SQLite connection) and unique constraints (user email, product SKU, coupon code, newsletter email, order idempotency key, one coupon redemption per order). Security-relevant admin and account actions are written to `audit_logs`. Every store-credit change is a `CreditLedger` row. The schema changes only through Alembic migrations. The DB file lives in the Git-ignored `instance/` folder. The only tracked DB, `database/secureshop_shared.db`, holds demo data only and is built from migrations + seed, never copied from a used database. |
| **Server → dev mail outbox** | Confirmation and reset emails | With no `MAIL_SERVER`, emails are written to `instance/dev_mail/*.txt` (Git-ignored) and never sent. The log shows only a masked recipient, never the body, link or token. Links are signed, time-limited tokens. A reset token is single-use, bound to a nonce that is replaced on every request. |

Secrets (`SECRET_KEY`, SMTP password) come only from `.env`, which is Git-ignored. The app refuses
to start without a key, or with the `.env.example` placeholder. The `seed-dev`, `build-shared-db` and
`use-shared-db` commands refuse to run unless `SECURESHOP_ENV=development`.
