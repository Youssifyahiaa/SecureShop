# SecureShop — Promotion Service Contract

- **Owner:** Ali (coupon/newsletter model, service and security tests)
- **Consumers:** Askar (checkout, order confirmation/history, admin coupon management)
- **Status:** **Final**, matches the frozen Red Team target `0a3a28a`
- **Last updated:** 21 Dec 2026 (first draft 18 Nov 2026)

This is the agreed interface between the Promotions module and the rest of
SecureShop. Checkout and admin code must use these functions and must never
duplicate discount or eligibility logic.

## 1. Ownership

| Area | Owner | Files |
|---|---|---|
| Coupon, NewsletterSubscriber, CouponRedemption models and migrations | Ali | `app/models/promotion.py`, `migrations/versions/92ecec16cbbf_*`, `c91095437c53_*` |
| Validation and redemption service | Ali | `app/promotions/service.py` |
| Newsletter signup and confirmation | Ali | `app/promotions/routes.py`, `forms.py`, `tokens.py`, templates |
| Demo coupon seed (`WELCOME10`) | Ali | `app/promotions/seed.py` (called by `flask seed-dev`) |
| Checkout gateway, apply-coupon route, payment transaction | Askar | `app/services/coupon_gateway.py`, `app/services/checkout_service.py`, `app/checkout/routes.py` |
| Admin coupon management screens/routes | Askar | not implemented on `0a3a28a` (finding PR-09) |
| Migration order, schema review | Youssef | |
| Coverage matrix and reports | Sandy (matrix), Seif Ashraf (Red Team report) | |

## 2. Data model

### `coupons`

| Field | Type | Rule |
|---|---|---|
| `id` | int PK | |
| `code` | str(64), unique | Stored trimmed and **uppercase** (`@validates` + CHECK `ck_coupons_code_normalized`), not blank |
| `assigned_email` | str(255), nullable | `NULL` = public coupon. Otherwise the only recipient; stored trimmed and **lowercase** (CHECK `ck_coupons_assigned_email_normalized`) |
| `kind` | `'percent'` or `'fixed'` | CHECK `ck_coupons_kind` |
| `amount` | Numeric(10,2) | percent: > 0 and ≤ 100; fixed: **> 0** (CHECK `ck_coupons_amount`) |
| `expires_at` | DateTime (tz) | Always stored as **UTC**: aware values converted, naive values treated as UTC (`@validates`) |
| `active` | bool | Inactive coupons are never accepted |
| `max_uses` | int, nullable | `NULL` = unlimited; otherwise > 0 |
| `per_user_limit` | int, nullable | `NULL` = unlimited; otherwise > 0 |
| `used_count` | int | ≥ 0 and ≤ `max_uses` (CHECK `ck_coupons_usage_cap`). Changed **only** by `redeem_coupon()` |

### `newsletter_subscribers`

One row per normalized email (unique). Linked to exactly one welcome coupon
(`coupon_id` unique). Tracks `coupon_email_status`
(`pending`/`smtp_accepted`/`dev_saved`/`failed`) and `coupon_email_attempts`.

### `coupon_redemptions`

`coupon_id` → `coupons.id`, `user_id` → `users.id`, `order_id` → `orders.id`.
`order_id` is **unique**: one coupon per order. Rows are written only by
`redeem_coupon()` inside the checkout transaction.

### Conventions

- Money: `Decimal`, two places, `ROUND_HALF_UP`.
- Time: UTC everywhere in promotions. Callers pass a timezone-aware UTC `now`.
- No minimum/maximum order amount rules are defined for coupons in this project.

## 3. Service interface (`app/promotions/service.py`)

### `validate_coupon(user_id, code, subtotal, now) -> CouponResult`

Read-only: never writes or commits.

| Argument | Source | Notes |
|---|---|---|
| `user_id` | authenticated `current_user.id` | Never from the request |
| `code` | customer input | Trimmed, uppercased; > 64 characters or non-string is rejected |
| `subtotal` | server cart calculation | Must be a finite, non-negative `Decimal` |
| `now` | server clock | Must be timezone-aware |

Returns a frozen dataclass:

```python
CouponResult(valid: bool, discount: Decimal, reason: str, coupon_id: int | None)
```

Checks, in order: format → exists → active → expiry (`now < expires_at`) →
recipient (confirmed account whose email equals `assigned_email`) → global
`max_uses` → per-user limit (existing redemptions) → discount calculation
(capped at the subtotal, rounded to 0.01).

**Every failure returns the same result**: `valid=False`, `discount=0.00`,
`coupon_id=None`, `reason="This coupon cannot be applied."`. This is
deliberate: different messages would let an attacker find out which codes
exist, are expired, or belong to someone (enumeration). Success returns
`reason="Coupon applied."`.

### `redeem_coupon(coupon_id, user_id, order_id) -> None`

Called **inside** the checkout transaction, after the order has been flushed.
Never commits or rolls back; the caller owns the transaction.

1. Coupon and order exist; the order belongs to `user_id`; recipient check passes;
   not expired; no redemption already recorded for this order.
2. **Conditional UPDATE**:
   `UPDATE coupons SET used_count = used_count + 1 WHERE id = ? AND active AND expires_at > now AND (max_uses IS NULL OR used_count < max_uses)`.
   Exactly one row must change. Two checkouts racing for the last use cannot both succeed.
3. Per-user limit checked again after that write lock.
4. One `CouponRedemption` row inserted and flushed.

Any failure raises `CouponUnavailable("This coupon cannot be redeemed.")`.

### Gateway used by checkout (`app/services/coupon_gateway.py`)

`validate_coupon(user_id, code, subtotal, now=None)`: thin wrapper over the
service. It defaults `now` to the current UTC time and returns the same four
fields. Checkout imports only this gateway and `redeem_coupon`.

## 4. Checkout integration (as implemented by Askar)

**Preview / apply coupon:** `POST /checkout/apply-coupon`. Login and CSRF
required, rate limited to **10 per minute per user**. A rejected code is never
echoed or logged; only a valid code is kept in the session.

**Payment:** `POST /checkout` carries a signed quote (user, cart, coupon code,
idempotency key, total; valid for 10 minutes). The server rejects any mismatch,
then in **one transaction** (`pay_for_cart`):

1. Rebuild the preview from the database and revalidate the coupon.
2. Debit store credit with a conditional UPDATE (`credit_balance >= total`).
3. Insert the order (unique `idempotency_key`) and its items; flush.
4. `redeem_coupon(preview.coupon_id, user.id, order.id)`.
5. Decrement stock with a conditional UPDATE per line.
6. Write the credit ledger row.
7. Commit once.

Any exception rolls back everything, so a failed payment never uses up a coupon.
`Order.discount` is always the server value from step 1; form fields such as
`discount`, `total` or `price` are ignored.

## 5. Newsletter interface

| Route | Behaviour |
|---|---|
| `GET/POST /newsletter/subscribe` | CSRF; email validated and normalized. **Rate limits:** 3 POSTs per minute per IP, and at most **1 confirmation email per address every 10 minutes** (address hashed before reaching limiter storage). Nothing is created yet. The same reply is given whether or not the address is subscribed. |
| `GET /newsletter/confirm/<token>` | Signed token (separate salt), valid **24 hours**. Shows a confirm button; `no-store`, `no-referrer`. |
| `POST /newsletter/confirm/<token>` | CSRF. Creates the subscriber and a personal welcome coupon atomically: `NL-` + 32 random hex characters (`secrets`), 10%, single use, 7 days, `assigned_email` set. Emails the code (retried up to 3 times if delivery failed). Reusing the link never creates a second coupon. |

## 6. Admin coupon management: specification for Askar

Not implemented on `0a3a28a` (finding PR-09). When built, it must:

- Require an authenticated **admin** (existing admin decorator) and CSRF on every
  change; record create/edit/activate/deactivate in the audit log.
- Let admins set: `code` (only while `used_count == 0`), `kind`, `amount`,
  `expires_at`, `active`, `max_uses`, `per_user_limit`, `assigned_email`.
- **Never** edit `used_count` or `coupon_redemptions` (only `redeem_coupon()` changes them).
- Validate before saving, with a form error instead of a 500:
  percent 0 < amount ≤ 100; fixed amount > 0; code unique (case-insensitive) and
  ≤ 64 characters; `max_uses` ≥ current `used_count`; limits > 0 or empty.
- Pass any expiry; the model stores it as UTC. Show it back in a stated zone.
- Rely on the model for normalization (`code` uppercase, `assigned_email` lowercase).

## 7. Status

| Item | Status | Evidence |
|---|---|---|
| Models, constraints, migrations (`92ecec16cbbf`, `c91095437c53`) | Done | #13, #19 |
| `validate_coupon` / `redeem_coupon` / `CouponUnavailable` | Done | #13, #19 |
| Newsletter double opt-in, per-address email limit | Done | #13, #24 |
| Checkout integration through the gateway | Done (Askar) | checkout on main |
| Demo coupon `WELCOME10` in `seed-dev` | Done | #19 |
| Admin coupon management | **Not implemented** (Askar) | PR-09 |
| Automated tests | Done | `tests/test_promotions.py`, `test_security_promotions.py` (69), `test_naive_promotions_demo.py` (5), `test_newsletter_email_throttle.py` (6) |
| Browser/Burp self-test and frozen-target retest | Done: 15/15 and 10/10 | `docs/self_test_ali.md` |
| Findings | PR-01 to PR-08 fixed; PR-09 open | `docs/findings/promotions_red_team_findings.md` |
