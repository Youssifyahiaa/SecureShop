# Final Test Run (submission)

- **Date/time:** 22 December 2026, 02:34 to 02:43 Cairo time (UTC+02:00)
- **Run by:** Youssef (integration owner)
- **Commit tested:** `a9abae5` (`a9abae536efeb1862e07ffa60e614bb421a9407e`), `main` after PR #40.
  The only later change is the docs PR that adds this report (no code, test or migration change).
- **Environment:** Windows 11, **Python 3.14.0**, Git 2.56.0, fresh clone into an empty temp folder,
  new venv. Installed from `requirements.txt`: Flask 3.1.3, Flask-SQLAlchemy 3.1.1,
  Flask-Migrate 4.1.0, Flask-WTF 1.3.0, Flask-Limiter 4.1.1, SQLAlchemy 2.1.9, Alembic 1.20.1,
  argon2-cffi 25.1.0, pytest 9.2.0.

The previous freeze run (21 December, the one that produced the Red Team target `0a3a28a`) is kept
in Git history: `git show 0a3a28a:docs/final_test_run.md`.

## The three commits

| Commit | Role |
|---|---|
| `0a3a28a` | **Red Team assessment target** (frozen; findings in `docs/evidence/sandy_formal_assessment.md`) |
| `bf756b4` | **Remediation verification target** (PR #38 merged; independently verified by Sandy, see [remediation_log.md](remediation_log.md)) |
| merge commit of this docs PR on `main` | **Submission.** Code identical to `a9abae5`, which is the commit tested below. Check with `git diff a9abae5 <submission> -- app tests migrations requirements.txt` (empty). |

## PRs merged since `0a3a28a`

Every PR was squash-merged with its branch deleted. None adds a migration, and none changes seed data.

| PR | Author | Change | Tests |
|---|---|---|---|
| #37 | Ali | RT-S11: coupon replacement and stacking regression tests | |
| #36 | Sandy | Phase 2 security coverage and formal assessment evidence (docs) | |
| #38 | Youssef | Blue Team: security headers, no-store, idle timeout, dev mail guard (RT-S02/03/12/20/21) | 546 passed on `main` |
| #39 | Sandy | Independent remediation verification and assessment closure (docs) | |
| #41 | Mark | Cart table stacks on small screens, Remove stays visible (CSS + `cart.html`) | |
| #40 | Mark | Admin product management: create, edit, activate/deactivate (+45 tests) | 591 passed on the updated branch and on `main` |
| this PR | Youssef | Final run report, remediation log, README, architecture overview (docs only) | |

#40 was behind `main`. It was updated with GitHub's "Update branch" (no conflicts), and the full suite
passed on the updated branch (591) before it was merged as-is. The suite passed again on `main`
straight after the merge (591).

**Not merged:** #35 (Ali, promotions Red Team retest on `0a3a28a`). Its Burp evidence still contains
session cookies, CSRF tokens and checkout quote tokens. It is not part of the submission until it
is redacted.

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
flask --app app run                  # on --port 5055 for the smoke test
```

Every command exited with code 0.

| Command | Result |
|---|---|
| `pip install -r requirements.txt` | OK |
| `db upgrade` | Applied every migration up to `a7d3e5f1b2c4`. It prints informational `Table ... already exists; leaving it unchanged` lines from the idempotent create migration. These are not errors. |
| `seed-dev` | 2 demo + 6 team accounts, 5 products, coupon `WELCOME10` |
| `db heads` | `a7d3e5f1b2c4 (head)` (**one head**) |
| `db check` | `No new upgrade operations detected.` (models match migrations) |
| `pytest -q` | **591 passed, 0 warnings** (110.6 s in the fresh clone) |
| `use-shared-db --yes` | Copied `database/secureshop_shared.db` to `instance/secureshop.db` and migrated it to head |

`database/secureshop_shared.db` was **not rebuilt**: no PR merged since `0a3a28a` changed `seed-dev`
or the schema. `git status` in the clone was clean after the whole run.

## Smoke test on the running app

Run against `flask --app app run` on the shared demo database (reset with `use-shared-db --yes`
just before), driven by **headless Chrome (Playwright)**. Database state was checked directly in
`instance/secureshop.db`, and the headers were also checked with `curl -I`.

| # | Step | Result | Observed |
|---|---|---|---|
| 1 | Register a new user | PASS | One new file in `instance/dev_mail/` with the confirm link |
| 2 | Confirm via the dev outbox link | PASS | `confirmed_at` set |
| 3 | Log in as the new user | PASS | Redirected to `/`, logout button shown |
| 4 | `youssef@example.com`: Ceramic Coffee Mug ×1 + Hardcover Notebook ×2, apply `WELCOME10` | PASS | Coupon accepted on `/checkout` |
| 5 | Pay with store credit, confirmation | PASS | "Order #1 placed successfully" |
| 6 | Order total | PASS | (149.99 + 2 × 89.00) − 10% = **295.19** |
| 7 | Order history | PASS | `/account/` lists order #1 |
| 8 | Stock | PASS | Mug 25 → 24, Notebook 60 → 58 |
| 9 | `purchases` view | PASS | Order 1: (product 1, qty 1), (product 3, qty 2) |
| 10 | Credit and ledger | PASS | Credit 1000.00 → 704.81. Ledger has 2 rows: `seed +1000` and `checkout −295.19, balance_after 704.81, order 1`. They sum to the balance. One `coupon_redemptions` row for order 1. |
| 11 | Idempotency replay: same key + quote posted again (empty cart, then the same cart re-added) | PASS | Still 1 order; credit unchanged (704.81) |
| 12 | Add out-of-stock USB-C Charging Cable (stock 0) | PASS | Refused; not in cart |
| 13 | Customer `GET /admin/` and `/admin/products` | PASS | 403, 403 |
| 14 | `admin@example.com`: `/admin/` and `/admin/products` | PASS | 200, 200; product list shown |
| 15 | Admin creates a product (`/admin/products/new`) | PASS | Row created, active; `/products/6` 200 |
| 16 | Admin edits it (name, price 10.00 → 12.50) | PASS | Database updated |
| 17 | Admin deactivates it | PASS | `active = 0` |
| 18 | Deactivated product in the catalog | PASS | `/products/6` **404**; not in `/products` |
| 19 | Deactivated product added to cart (direct POST) | PASS | Not added |
| 20 | Cart at 375 px width | PASS | Rows stack; Remove button visible inside the viewport; no horizontal scroll (`scrollWidth` 375) |
| 21 | `curl -I /login` | PASS | `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, CSP, `Cache-Control: no-store`, `Pragma: no-cache` |
| 22 | `curl -I /account/` logged in | PASS | 200 with the same headers, including `Cache-Control: no-store` and `Pragma: no-cache` |
| 23 | CSP errors in the browser console | PASS | None on any page visited |
| 24 | Log out, then protected pages | PASS | `/account/`, `/account/profile`, `/checkout`, `/admin/`, `/admin/products` each 302 to `/login?next=...` |
| 25 | 6 wrong passwords | PASS | 200 ×5, then **429** |
| 26 | `git status` after the whole run | PASS | Clean |

**26 of 26 smoke steps passed.**

Logged out, `curl -I /account/` returns a 302 to `/login` with all the security headers but without
`no-store`. This is intended: RT-S02 applies `no-store` to responses for a logged-in user and to the
auth pages, and this redirect carries no account data.

## Known limitations

- **No rate limiting on search and cart routes** (`/products?q=`, `/admin/users?q=`, `/cart/*`).
  Only login, register, password reset, newsletter signup and coupon apply are limited.
- **The CSP allows inline styles** (`style-src 'self' 'unsafe-inline'`) because 5 templates use
  them: `admin/dashboard.html`, `admin/audit_logs.html`, `admin/users.html`, `auth/login.html`,
  `promotions/confirm.html`. Scripts remain `'self'` only.
- **No HSTS.** The demo runs on plain `http://127.0.0.1`. Behind HTTPS, add
  `Strict-Transport-Security` and set `SESSION_COOKIE_SECURE=true`.
- **RT-S21 accepted risk:** requirements are pinned with `==` but not hash-locked (see
  [remediation_log.md](remediation_log.md)).
- **Generic error on idempotency replay.** A replayed checkout is refused (stale quote, or the
  `uq_orders_idempotency_key` constraint), and the user sees a generic message rather than a link
  to the original order.
- **PR #40 `image_url` validation is loose.** It accepts `https://` and unnormalized `/static/`
  paths. It is an admin-only field, it is not rendered as an image in any template (it only appears
  in the admin form's own input), and the CSP `img-src 'self' data:` blocks external images. Fix
  planned: a strict `/static/` pattern and tests (Mark).
- **Nothing links to `/admin/products` yet.** The admin product pages work but are reached by URL.
- **Admin coupon management is not implemented** (PR-09, Askar).
- **Ali's frozen-target Burp evidence is pending redaction** (PR #35, not in the submission).
- Rate-limit counters use `memory://`. They are per process and reset on restart.
- Email is not sent in development. Messages go to `instance/dev_mail/` while `MAIL_SERVER` is empty.
- SQLite and the Flask development server only. A deployment would need HTTPS, a production WSGI
  server and a server database.
- Schema and data-model limitations are reviewed in [docs/erd.md](erd.md).
