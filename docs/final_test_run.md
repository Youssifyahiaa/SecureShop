# Final Test Run (integration freeze)

- **Date/time:** 21 December 2026, 16:05 to 16:35 Cairo time (UTC+02:00)
- **Run by:** Youssef (integration owner)
- **Commit tested:** `3416da9` on `chore/final-run-env-warning`. This is `main` at `a5d9b57`
  (after every PR listed below) plus the `migrations/env.py` fix. The only later change is this
  file.
- **Environment:** Windows 11, **Python 3.14.0**, Git 2.56.0, fresh clone into an empty temp folder,
  new venv. Installed: Flask 3.1.3, Flask-SQLAlchemy 3.1.1, Flask-Migrate 4.1.0, SQLAlchemy 2.1.9,
  Alembic 1.20.1, pytest 9.2.0.

## PRs merged in this freeze

All were reviewed for the following: no migration (none of them adds one); no secrets, `.env` or
`.db` files; no unrelated files; no removed security comments or weakened checks; tests that fail
without the change. Each was squash-merged with its branch deleted, and the full suite was run on
`main` after each merge.

| Order | PR | Author | Change | Suite on `main` after merge |
|---|---|---|---|---|
| 1 | #33 | Mark | Test: cart page escapes product name (XSS) | 500 passed |
| 2 | #32 | Mark | Tests: CSRF on cart update and remove | 502 passed |
| 3 | #31 | Mark | Tests: Product integrity (negative price/stock, duplicate SKU) | 507 passed |
| 4 | #29 | Mark | Newsletter navbar link; product name is the detail page `<h1>` | 509 passed |
| 5 | #30 | Ali | Promotions browser + Burp self-test evidence, matrix tags, findings | 509 passed |
| 6 | #27 | Sandy | Admin login redirect uses a relative `next`; reset clears `admin_request_timestamps` | 509 passed |
| 7 | #28 | Sandy | Phase 2 account/admin security evidence (docs) | 509 passed |
| 8 | this PR | Youssef | `migrations/env.py` uses `db.engine` (removes `get_engine()` deprecation warning); this report | 509 passed, 0 warnings |

#27 was 3 commits behind `main`. It was updated with GitHub's "Update branch" (no conflicts) and
the suite was re-run on the updated branch (509 passed) before merging.

## Commands (README, followed exactly)

```
git clone https://github.com/Youssifyahiaa/SecureShop.git
cd SecureShop
py -m venv .venv
pip install -r requirements.txt
Copy-Item .env.example .env          # SECRET_KEY replaced with secrets.token_hex(32)
flask --app app db upgrade
flask --app app seed-dev
flask --app app db heads
flask --app app db check
python -m pytest -q
flask --app app use-shared-db --yes
flask --app app run                  # run on --port 5055 for the smoke test
```

Every command exited with code 0.

| Command | Result |
|---|---|
| `pip install -r requirements.txt` | OK |
| `db upgrade` | Applied every migration up to `a7d3e5f1b2c4`. Prints informational `Table ... already exists; leaving it unchanged` lines from the idempotent create migration (the PR-04 fix). Not an error. |
| `seed-dev` | 2 demo + 6 team accounts created, 5 products, coupon `WELCOME10` |
| `db heads` | `a7d3e5f1b2c4 (head)` (one head) |
| `db check` | `No new upgrade operations detected.` (models match migrations) |
| `pytest -q` | **509 passed in 49.14s, 0 warnings** (before the env.py fix: 22 `get_engine()` deprecation warnings) |
| `use-shared-db --yes` | Copied `database/secureshop_shared.db` to `instance/secureshop.db`, migrated to head; `db current` = `a7d3e5f1b2c4 (head)` |

## Smoke test on the running app

Run against `flask --app app run` on the shared demo database, using a scripted HTTP client
(real requests with cookies and CSRF tokens). Database state was checked directly in
`instance/secureshop.db`.

| # | Step | Result | Observed |
|---|---|---|---|
| 1 | Register a new user | PASS | HTTP 200; one new file in `instance/dev_mail/` containing the confirm link |
| 2 | Confirm via the dev outbox link | PASS | "Your email has been confirmed"; `confirmed_at` set; login before confirming was refused |
| 3 | Log in as the new user | PASS | `POST /login` 302; `/account/` 200 |
| 4 | `youssef@example.com` logs in | PASS | 302 |
| 5 | Cart: Ceramic Coffee Mug + Hardcover Notebook, apply `WELCOME10` | PASS | Subtotal 238.99, Discount 23.90, Total 215.09 |
| 6 | Pay with store credit, confirmation | PASS | "Order #1 placed successfully" |
| 7 | Order history | PASS | `/account/` lists order #1, total 215.09 |
| 8 | Stock updated | PASS | Mug 25 → 24, Notebook 60 → 59 |
| 9 | `purchases` view updated | PASS | Order 1: (product 1, qty 1, 149.99), (product 3, qty 1, 89.00) |
| 10 | Credit and ledger | PASS | Credit 1000.00 → 784.91; one new ledger row `change -215.09, balance_after 784.91, reason checkout, order 1`; `WELCOME10` used_count 0 → 1 |
| 11a | Same idempotency key replayed (with coupon) | PASS | Refused; still 1 order; credit unchanged |
| 11b | Same idempotency key replayed (no coupon, identical cart) | PASS | Order #2 placed once; replay refused ("Checkout could not be completed"); one row with that key; credit charged once (784.91 → 695.91); stock decremented once |
| 12 | Add out-of-stock USB-C Charging Cable | PASS | "USB-C Charging Cable is out of stock."; not in cart; stock stays 0 |
| 13 | Customer `GET /admin/` | PASS | 403 |
| 14 | `admin@example.com` `/admin/` and `/admin/users` | PASS | 200, 200 |
| 15 | Log out, then protected pages | PASS | `/account/`, `/checkout`, `/admin/` each 302 to `/login?next=...` |
| 16 | 6 wrong passwords | PASS | 200 ×5, then **429** |
| 17 | `git status` after the whole run | PASS | Clean (databases, `.env` and `dev_mail` are all ignored) |

**17 of 17 smoke steps passed.**

## Known limitations

- **No rate limiting on search and cart routes** (`/products?q=`, `/admin/users?q=`, `/cart/*`).
  Only login, register, password reset, newsletter signup and coupon apply are limited.
- Rate-limit counters use `memory://`. They are per process and reset when the server restarts,
  so they would not hold across several workers.
- Email is not sent in development. Messages go to `instance/dev_mail/` while `MAIL_SERVER` is empty.
- SQLite and the Flask development server only; `SESSION_COOKIE_SECURE=false` is for local
  `http://127.0.0.1`. A deployment would need HTTPS, a production WSGI server and a server database.
- A replayed checkout with an already-used key is refused by the `uq_orders_idempotency_key`
  database constraint. The user sees a generic error rather than a link to the original order.
- Schema and data-model limitations are reviewed in [docs/erd.md](erd.md).
