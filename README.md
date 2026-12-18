# SecureShop

SecureShop is a small Flask web shop built for the Software Security course. Its job is to show
secure design in practice: Argon2id password hashing, email confirmation, CSRF protection, rate
limits, server-side prices and an append-only store-credit ledger. See
[docs/architecture_overview.md](docs/architecture_overview.md) for how the pieces fit together.

| Member | Owns |
|---|---|
| Youssef | Backend foundation (app factory, config, extensions, CLI), auth, database/schema, README |
| Mark | Catalog and cart (`app/catalog`, `app/cart`, `app/models/product.py`) |
| Ali | Promotions: coupons and newsletter (`app/promotions`, `app/models/promotion.py`) |
| Sandy | Account and admin (`app/account`, `app/admin`) |
| Askar | Checkout (`app/checkout`) |

This README was tested from a fresh clone on Windows 11 with **Python 3.14.0** and **Git 2.56**.
Commands are given for Windows PowerShell first, then macOS/Linux. Run them one per line from the
project root.

## 1. Prerequisites

- Python 3.14 (`py --version` on Windows, `python3 --version` on macOS/Linux)
- Git (`git --version`)

## 2. Clone

```
git clone https://github.com/Youssifyahiaa/SecureShop.git
cd SecureShop
```

## 3. Create and activate a virtual environment

Windows (PowerShell):

```
py -m venv .venv
.venv\Scripts\Activate.ps1
```

If PowerShell says *"running scripts is disabled on this system"*, allow local scripts once for
your user account, then activate again:

```
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
.venv\Scripts\Activate.ps1
```

macOS/Linux:

```
python3 -m venv .venv
source .venv/bin/activate
```

Your prompt now starts with `(.venv)`. Every command below assumes the venv is active.

## 4. Install dependencies

```
pip install -r requirements.txt
```

## 5. Create your `.env`

Windows:

```
Copy-Item .env.example .env
py -c "import secrets; print(secrets.token_hex(32))"
```

macOS/Linux:

```
cp .env.example .env
python3 -c "import secrets; print(secrets.token_hex(32))"
```

Open `.env` and paste the printed value after `SECRET_KEY=`. The app refuses to start without a
key, and it also refuses the placeholder value from `.env.example`. `.env` is ignored by Git:
never commit it.

Every variable the app reads:

| Variable | Default in `.env.example` | Purpose |
|---|---|---|
| `SECRET_KEY` | placeholder (must replace) | Signs sessions, CSRF tokens and email links. Required. |
| `SECURESHOP_ENV` | `development` | `development` unlocks `seed-dev`. Never set it in production. |
| `DATABASE_URL` | `sqlite:///secureshop.db` | Database. A relative SQLite path is created in `instance/`. |
| `SESSION_COOKIE_SECURE` | `false` | `true` = cookies only over HTTPS. Keep `false` on `http://127.0.0.1`. |
| `SESSION_MINUTES` | `30` | Login session lifetime in minutes. |
| `RATELIMIT_STORAGE_URI` | `memory://` | Where rate-limit counters are stored. |
| `CONFIRM_TOKEN_MAX_AGE` | `86400` | Email-confirmation link lifetime (seconds). |
| `RESET_TOKEN_MAX_AGE` | `1800` | Password-reset link lifetime (seconds). |
| `MAIL_SERVER` | *(empty)* | SMTP host. Empty = development outbox (see section 11). |
| `MAIL_PORT` | `587` | SMTP port. |
| `MAIL_USE_TLS` | `true` | Use STARTTLS with the SMTP server. |
| `MAIL_USERNAME` | *(empty)* | SMTP login. |
| `MAIL_PASSWORD` | *(empty)* | SMTP password. Never commit a real one. |
| `MAIL_DEFAULT_SENDER` | `no-reply@secureshop.local` | From: address on emails. |

## 6. Create the database

```
flask --app app db upgrade
```

This creates `instance/secureshop.db` and applies every migration in `migrations/versions/`.
Run it again after every `git pull` that brings in a new migration.

## 7. Load demo data (development only)

`SECURESHOP_ENV=development` is already set in the `.env` you copied. Then:

```
flask --app app seed-dev
```

This creates the two test accounts (section 10) and the demo products. It is safe to run more
than once: it only adds what is missing. Without `SECURESHOP_ENV=development` it refuses and exits
with an error.

## 8. Run

```
flask --app app run --debug
```

Open http://127.0.0.1:5000. Stop the server with Ctrl+C. `--debug` is for your own machine only.

## 9. Test

```
python -m pytest -q
```

Tests build their own in-memory SQLite database, create the tables before each test and drop them
after it. They never read or change `instance/secureshop.db`, and you do not need to run
`db upgrade` or `seed-dev` first.

## 10. Test accounts

After `flask --app app seed-dev`:

| Role | Email | Password | Store credit |
|---|---|---|---|
| Customer | `customer@example.com` | `Customer-Demo-Pass-2026!` | 100.00 (one `seed` ledger entry) |
| Admin | `admin@example.com` | `Admin-Demo-Pass-2026!` | 0.00 |

Both accounts are already confirmed, so you can log in at http://127.0.0.1:5000/login straight
away.

> **Warning:** these are demo-only accounts and their passwords are public in this file. Never
> reuse these passwords anywhere, and never run `seed-dev` against a production database.

## 11. Development email

While `MAIL_SERVER` is empty, no email is ever sent. Confirmation and password-reset emails are
saved as one `.txt` file per message in `instance/dev_mail/`. Open the newest file to get the link.
The server log only records that a message was saved, with a masked address. It never records the
body, link or token. In tests, messages are kept in memory instead.

## 12. Project structure

| Path | What it is | Owner |
|---|---|---|
| `app/__init__.py`, `app/config.py`, `app/extensions.py`, `app/cli.py` | App factory, settings, shared extensions, `seed-dev` | Youssef |
| `app/auth/` | Register, confirm, login, logout, password reset | Youssef |
| `app/main/`, `app/errors.py`, `app/templates/base.html` | Home page, safe error pages, shared layout | Youssef |
| `app/models/user.py`, `app/models/order.py` | Users, orders, order items, credit ledger | Youssef |
| `app/services/` | Shared cart and checkout-preview logic, coupon gateway | Youssef |
| `app/catalog/`, `app/cart/`, `app/models/product.py` | Product list and detail, session cart, demo products | Mark |
| `app/promotions/`, `app/models/promotion.py` | Coupons, newsletter double opt-in | Ali |
| `app/account/`, `app/admin/` | Account and admin pages (in progress) | Sandy |
| `app/checkout/` | Checkout and payment (in progress) | Askar |
| `migrations/` | Alembic migrations (one file per schema change) | Whoever changes the schema |
| `tests/` | pytest suite (`conftest.py` holds the shared fixtures) | Everyone |
| `docs/` | Architecture overview and feature contracts | Everyone |

Each feature package exposes a blueprint called `bp`, and `create_app()` registers it
automatically. Shared objects:

```python
from app import create_app
from app.extensions import db, login_manager, csrf, limiter, migrate
```

## 13. Branches, pull requests and migrations

- Never commit to `main` directly. Start every task from an up-to-date `main`:

  ```
  git switch main
  git pull
  git switch -c feature/<your-name>-<topic>
  ```

- Only edit files in the folders you own. If you need something changed in someone else's
  package, ask them.
- Before opening a PR, rebase on the latest `main` and run the tests:

  ```
  git fetch origin
  git rebase origin/main
  python -m pytest -q
  ```

- Open a pull request into `main`. Every test must pass before it is merged.
- **Migrations:**
  - There must always be exactly one migration head. `flask --app app db heads` must print one line.
  - Create a migration only after rebasing, so it builds on the current head:
    `flask --app app db migrate -m "short description"`. Review the generated file before you commit it.
  - Never edit or delete someone else's migration, or any migration already merged into `main`.
    To change the schema further, add a new migration.

## 14. Troubleshooting

**`RuntimeError: SECRET_KEY is not set`.** There is no `.env` in the project root, or it has no
`SECRET_KEY` line. Do step 5. Run `flask` from the project root, where `.env` is.

**`SECRET_KEY is still the .env.example placeholder`.** Generate a key (step 5) and paste it into `.env`.

**`no such table: ...`.** The database has not been migrated. Run `flask --app app db upgrade`.

**Your local database is in a bad state** (`db upgrade` fails with `table ... already exists`,
a table or column is missing, or the app errors on pages that work for everyone else). Your
`instance/secureshop.db` only holds local demo data, so rebuild it from the migrations. Stop the
server first, then run:

Windows (PowerShell):

```
Remove-Item instance\secureshop.db
flask --app app db upgrade
flask --app app seed-dev
```

macOS/Linux:

```
rm instance/secureshop.db
flask --app app db upgrade
flask --app app seed-dev
```

This deletes every account, order and coupon you created locally and recreates the two demo
accounts (section 10).

**`Multiple head revisions are present`.** Two branches each added a migration on top of the same
parent. Run `flask --app app db heads` to see both. If one of them is your unmerged migration,
change its `down_revision` to the other head's revision ID, then run `flask --app app db upgrade`
again. Never edit a migration that is already on `main` or belongs to someone else.

**Demo login fails, or the newsletter form rejects the demo email.** The demo accounts used to
be `customer@secureshop.local` and `admin@secureshop.local`. Email validation rejects `.local`
(a reserved domain), so they are now `customer@example.com` and `admin@example.com` (section 10).
If your local database still has the old accounts, either delete `instance/secureshop.db` and run
`flask --app app db upgrade` and `flask --app app seed-dev` again (see above), or just run
`flask --app app seed-dev`: it creates the new accounts, and the old ones are harmless.

**`seed-dev only runs in development`.** Add `SECURESHOP_ENV=development` to your `.env`.

**PowerShell: `Activate.ps1 cannot be loaded because running scripts is disabled`.** Run
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, then `.venv\Scripts\Activate.ps1` again.

**`flask` is not recognized.** The venv is not active. Activate it (step 3).

**"Too many requests" on login.** Login allows 5 attempts per minute. Wait one minute.

## Security and Database Documentation

### Phase 1 Security Documentation
- [Security Design Summary](docs/phase1_security_design_summary.md)
- [Security Requirements](docs/security_requirements.md)
- [Security Coverage Matrix](docs/security_coverage_matrix.md)
- [Threat Model](docs/threat_model.md)
- [Asset Inventory](docs/asset_inventory.md)
- [Attack Surface Inventory](docs/attack_surface_inventory.md)
- [Data Flow Diagram](docs/data_flow_diagram.md)

### Database Documentation
- [ERD and schema review (all 9 tables, checked against a migrated database)](docs/erd.md)
- [Database Entity Relationship Diagram, Phase 1 (4 tables)](docs/database_erd.md)
- [Database Schema, Phase 1](docs/database_schema.md)

### Auth Regression Evidence
- [Integrated auth regression](docs/auth_regression.md)

### Security Evidence
- [Security Evidence Directory](docs/evidence/)
