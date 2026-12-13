# SecureShop architecture overview

This page describes what is on `main` today. Features still being merged are listed under
[In progress](#in-progress).

## Layers

```mermaid
flowchart LR
    B[Browser] -->|HTTP form posts + session cookie| R
    subgraph Server["Flask app (create_app)"]
        R["Routes / blueprints<br/>main, auth, catalog, cart, promotions, checkout"]
        C["Checks<br/>CSRF (Flask-WTF) · WTForms validation<br/>rate limits (Flask-Limiter)<br/>authentication (Flask-Login) · authorization"]
        S["Services<br/>app/services, promotions/service.py"]
        O["SQLAlchemy ORM models<br/>User, Order, OrderItem, CreditLedger,<br/>Product, Coupon, CouponRedemption, NewsletterSubscriber"]
        R --> C --> S --> O
    end
    O -->|parameterised SQL, FK + CHECK constraints| D[(SQLite<br/>instance/secureshop.db)]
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
| `account`, `admin` | registered, no routes yet | Sandy |
| `checkout` | `/checkout`, `/checkout/apply-coupon` | Askar |

Shared code: `app/extensions.py` (db, csrf, limiter, login_manager, migrate),
`app/services/` (session-cart sanitiser, server-side cart totals, checkout payment, coupon
gateway), and `app/errors.py` (generic error pages for 400/403/404/413/429/500).

## Example request: `POST /login`

1. **Browser → Flask.** The form posts `email`, `password` and the hidden `csrf_token`.
2. **Rate limit.** Flask-Limiter allows 5 login POSTs per minute per IP. Above that the user gets a generic 429 page.
3. **CSRF + validation.** `LoginForm` (Flask-WTF) rejects a missing or wrong CSRF token, lower-cases the email and enforces length limits.
4. **Lookup + verify.** The ORM loads the user by email with a parameterised query, and `User.check_password` verifies the Argon2id hash. An unknown email and a wrong password get the same message: *"Invalid email or password."*
5. **Confirmation check.** Unconfirmed accounts are refused. This happens only after the password was correct, so it does not reveal which emails are registered.
6. **Session.** `session.clear()` blocks session fixation. Only a sanitised guest cart is carried over. `login_user()` stores `"<id>:<session_version>"`, so a later password reset invalidates the session. Login baseline values (user-agent hash, IP, role, time) are recorded in the session.
7. **Redirect.** `?next=` is followed only if it is a relative path on this site (no open redirect).

## Checkout and coupon payment

`GET /checkout` computes prices and the coupon preview from database records. `POST /checkout/apply-coupon`
validates without redeeming and is limited to 10 attempts per minute per
authenticated user; failures use the same generic message. The payment form carries a signed,
short-lived quote bound to that user, cart, coupon code and idempotency key. A stale quote or changed
total requires a fresh review. On final POST, checkout validates again, conditionally debits credit,
creates the order, flushes it, redeems the validated coupon ID, conditionally decrements stock, adds
the credit-ledger entry and commits once. Failures roll back the transaction.

## Trust boundaries and controls

| Boundary | What crosses it | Controls in place |
|---|---|---|
| **Browser ↔ server** | Form data, URL parameters, session cookie | CSRF token on every POST. Server-side WTForms validation. Rate limits on register, login, reset, newsletter and coupon application. Session cookie is `HttpOnly`, `SameSite=Lax`, and `Secure` when `SESSION_COOKIE_SECURE=true`. Session lifetime 30 min. 1 MB request limit. Jinja2 auto-escaping. Generic error pages with no stack traces. Login and reset responses do not reveal whether an account exists. Prices, totals, roles and credit are never taken from the client. The session cart holds only product ids and quantities, and is sanitised on every read. |
| **Server ↔ database** | ORM queries and writes | SQLAlchemy builds parameterised queries. Passwords are stored only as Argon2id hashes. Money is `Numeric(10,2)` / `Decimal`. CHECK constraints (non-negative balances and totals, positive quantities), foreign keys (enabled on every SQLite connection) and unique constraints (email, idempotency key). Every store-credit change is a `CreditLedger` row. The schema changes only through Alembic migrations. The DB file lives in the Git-ignored `instance/` folder. |
| **Server → dev mail outbox** | Confirmation and reset emails | With no `MAIL_SERVER`, emails are written to `instance/dev_mail/*.txt` (Git-ignored) and never sent. The log shows only a masked recipient, never the body, link or token. Links are signed, time-limited tokens. A reset token is single-use, bound to a nonce that is replaced on every request. |

Secrets (`SECRET_KEY`, SMTP password) come only from `.env`, which is Git-ignored. The app refuses
to start without a key, or with the `.env.example` placeholder. The `seed-dev` command refuses to
run unless `SECURESHOP_ENV=development`.

## In progress

These are not on `main` yet and are not described above:

- **Account and admin** (Sandy): profile pages, admin product and credit management, role-based authorization for `/admin`, and enforcement of the login session baselines.
