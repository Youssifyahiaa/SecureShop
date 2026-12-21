# Promotions: Red Team Findings (self-test)

- Tester: Ali (Red Team, promotions)
- Scope: newsletter signup and confirmation, coupon validation and redemption,
  coupon handling in checkout, migrations and seed data for promotions
- Environment: local test instance and automated tests only
- Status legend: **Confirmed** = behaviour demonstrated; **Fixed** = fix merged
  and retested; **Fix in review** = fix in an open PR; **Reported** = sent to owner

| ID | Title | Severity | Owner | Status |
|---|---|---|---|---|
| PR-01 | Coupon codes not stored in one form; lowercase codes can never be redeemed | Medium | Ali | Fixed (PR #19), retested |
| PR-02 | Fixed coupon worth 0.00 accepted and uses up a redemption | Low | Ali | Fixed (PR #19), retested |
| PR-03 | Coupon gateway rejects every valid coupon when no time is passed | Low | Askar / Ali | Fixed (PR #19), retested |
| PR-04 | Fresh database cannot be migrated (`table coupons already exists`) | High (availability) | Youssef | Fixed (PR #20), retested |
| PR-05 | Newsletter confirmation emails limited per IP only | Low | Ali | Fixed (PR #24), retested |
| PR-06 | Newsletter page missing from the site navigation | Info (usability) | Mark | Fixed (PR #29), retested |
| PR-07 | Coupon expiry entered in a non-UTC time zone is stored without its offset | Low | Ali | Fixed (PR #19), retested |
| PR-08 | Demo accounts use a `.local` address the newsletter form rejects | Medium (demo/usability) | Youssef | Fixed (PR #25), retested |
| PR-09 | Admin coupon management not implemented on the target | Info (missing feature) | Askar | Open, untested (FT-19) |

---

## PR-01: Coupon codes are not stored in one canonical form

- **Where:** `app/models/promotion.py` (`Coupon.code`) together with
  `validate_coupon()` in `app/promotions/service.py`
- **Steps:** create a coupon with code `welcome10` (as an admin form could), then
  apply `welcome10` at checkout.
- **Expected:** the coupon applies.
- **Actual:** "This coupon cannot be applied." `validate_coupon()` uppercases
  the input and searches for `WELCOME10`, which does not exist. The database also
  accepted `welcome10` and `WELCOME10` as two separate coupons.
- **Impact:** admin-created coupons can silently never work; two coupons
  differing only in letter case can confuse limits and auditing.
- **Severity reasoning:** Medium. Integrity and availability of a feature;
  easy to trigger; no direct financial gain for an attacker.
- **Fix:** `@validates` normalizes `code` (trim + uppercase) and
  `assigned_email` (trim + lowercase); CHECK constraints
  `ck_coupons_code_normalized` and `ck_coupons_assigned_email_normalized`;
  migration `c91095437c53` converts existing rows.
- **Retest:** `test_coupon_code_stored_trimmed_and_uppercase`,
  `test_codes_differing_only_by_case_are_duplicates`,
  `test_admin_style_lowercase_coupon_is_redeemable`,
  `test_database_rejects_non_canonical_code_written_directly` (all fail on the
  old code and pass with the fix).

## PR-02: Zero-value fixed coupon accepted

- **Where:** CHECK `ck_coupons_amount` allowed `kind = 'fixed' AND amount >= 0`
- **Steps:** create a fixed coupon with amount 0.00 and apply it.
- **Actual:** reported as "Coupon applied." with a 0.00 discount, and a
  successful order would consume one of its uses.
- **Severity reasoning:** Low. Confusing to customers; wastes limited uses.
- **Fix:** CHECK now requires `amount > 0` for fixed coupons (model + migration).
- **Retest:** `test_fixed_coupon_must_be_worth_more_than_zero` (0, 0.00, -1.00).

## PR-03: Valid coupons rejected when no time is passed

- **Where:** `app/services/coupon_gateway.py` → `validate_coupon()`
- **Steps:** call `build_checkout_preview(user, cart, "SAVE10")` without `now`.
- **Actual:** every valid coupon returned "This coupon cannot be applied.",
  because the service only accepts a timezone-aware time. The live checkout
  routes always pass the time, so customers were not affected.
- **Severity reasoning:** Low. Fail-closed (no discount given), but any future
  caller would silently break coupons. Found in Youssef's review of PR #16.
- **Fix:** the gateway defaults `now` to the current UTC time.
- **Retest:** `test_preview_without_now_still_applies_valid_coupon`,
  `test_gateway_defaults_now_when_none_given`.

## PR-04: Fresh database cannot be migrated

- **Where:** `migrations/versions/45f42c07a68f_restore_missing_application_tables.py`
- **Steps:** delete `secureshop.db`, run `flask --app app db upgrade`.
- **Actual:**
  ```
  Running upgrade 4ca663e1d523 -> 45f42c07a68f, restore missing application tables
  sqlite3.OperationalError: table coupons already exists
  ```
  The migration creates `coupons`, `products`, `newsletter_subscribers`,
  `coupon_redemptions` and `order_items` again, after earlier migrations
  already created them. Automated tests do not catch this because they build
  tables with `db.create_all()` instead of running migrations.
- **Impact:** the README setup from a clean clone fails, so the demo cannot be
  set up from scratch; later migrations cannot be applied on top.
- **Severity reasoning:** High for availability and the project's "runs from
  the README" requirement; no confidentiality impact.
- **Suggested fix:** make the migration create a table only if it does not
  exist yet, or turn it into a no-op if no real database depends on it.
- **Status:** reported to Youssef (owner of migrations) on 18 Dec 2026.
  **Fixed** in PR #20: the migration now creates only missing tables, and
  `tests/test_migrations.py` runs the whole chain on an empty database.
- **Retest (18 Dec 2026):** deleted `instance/secureshop.db`, ran
  `flask --app app db upgrade`: every revision ran through to `c91095437c53`;
  `flask --app app seed-dev` then created the demo accounts, 5 products and WELCOME10.

## PR-05: Newsletter confirmation emails limited per IP only

- **Where:** `POST /newsletter/subscribe` (`@limiter.limit("3 per minute")`,
  keyed by client address)
- **Scenario:** an attacker who changes IP address could request many
  confirmation emails to one victim address (inbox flooding).
- **Existing mitigations:** nothing is created until the victim confirms; the
  victim receives at most one coupon; 3 requests per minute per address;
  `X-Forwarded-For` is not trusted.
- **Severity reasoning:** Low. Nuisance only; no account or financial impact.
- **Fix:** `app/promotions/routes.py` now also allows at most one confirmation
  email per address every 10 minutes, whatever the source IP. The limiter key is
  a SHA-256 hash of the normalized address, so no email is kept in limiter
  storage, and every request gets the same generic message.
- **Retest:** `tests/test_newsletter_email_throttle.py`: 10 requests from 10
  different IPs deliver exactly one email; case variants count as one address;
  other addresses and the IP limit (429 on the 4th request) are unaffected.
  Three of these tests fail without the fix.
- **Status:** fixed in PR #24. Browser re-test: ST-04 and ST-14 in
  `docs/self_test_ali.md`.

## PR-06: Newsletter missing from navigation

- **Where:** `app/templates/base.html`
- **Impact:** usability (F8): customers cannot find the newsletter signup that
  issues coupons.
- **Status:** fixed by Mark in PR #29. Retest on the frozen target `0a3a28a`: FT-06 in
  `docs/self_test_ali.md` (Newsletter link in the top menu opens the subscribe page).

## PR-07: Coupon expiry stored without its time-zone offset

- **Where:** `Coupon.expires_at` (`app/models/promotion.py`) on SQLite
- **Steps:** create a coupon whose `expires_at` is a timezone-aware time in
  Cairo time (UTC+2), one hour from now. Read it back and validate the coupon
  90 minutes later.
- **Expected:** stored as the UTC instant; coupon rejected after one hour.
- **Actual:** SQLite drops the offset, so the Cairo wall-clock time is stored
  as if it were UTC. Read back as `05:17` instead of `03:17` UTC, and
  `validate_coupon()` still accepted the coupon 90 minutes later.
- **Impact:** any expiry entered in a non-UTC zone (for example from the planned
  admin coupon form) lasts longer or shorter than intended, by the zone offset.
- **Severity reasoning:** Low. Limited, time-bounded extra use of a discount;
  needs an admin to enter a non-UTC time. Raised by Youssef's schema review
  note that coupons use timezone-aware datetimes while other tables use naive UTC.
- **Fix:** `@validates("expires_at")` converts aware values to UTC and treats
  naive values as UTC before saving.
- **Retest:** `test_coupon_expiry_in_other_time_zone_is_stored_as_utc`,
  `test_naive_coupon_expiry_is_treated_as_utc`.

## PR-08: Demo accounts cannot use the newsletter

- **Where:** demo accounts created by `seed-dev` (`app/cli.py`) together with the
  `Email()` validator on the newsletter and registration forms
- **Found:** browser self-test ST-01, 18 Dec 2026
- **Steps:** on `/newsletter/subscribe`, enter the demo customer's address
  `customer@secureshop.local`.
- **Expected:** confirmation email sent.
- **Actual:** "Invalid email address." The email-validator library rejects
  `.local` as a special-use domain name, so the demo customer could never
  receive a newsletter coupon. Login was unaffected (the login form does not
  use `Email()`).
- **Impact:** the full newsletter → personal coupon → checkout flow (F4) could
  not be shown with the demo account; the self-test had to use another address
  and the public `WELCOME10` coupon instead.
- **Severity reasoning:** Medium for the demo and usability; no security impact.
- **Fix:** demo accounts changed to `customer@example.com` and
  `admin@example.com` (PR #25, Youssef).
- **Retest:** ST-15 in `docs/self_test_ali.md`: the demo customer subscribed,
  received a personal `NL-` coupon and used it at checkout.

## PR-09: Admin coupon management not implemented

- **Where:** `/admin/` dashboard, "Coupon Management" card; `app/admin/routes.py`
- **Observed on the frozen target `0a3a28a`:** the card shows "Integration pending" and
  there are no admin routes to create, edit, activate or deactivate coupons (FT-19).
- **Impact:** coupons can only be created by code or seed data. The planned admin
  controls (authorization, CSRF, `max_uses` not below `used_count`, code normalization)
  could not be tested.
- **Severity reasoning:** Info. Not a vulnerability; a missing feature. The database
  constraints and model normalization added in #19 already protect against invalid
  coupon data, whatever creates it.
- **Status:** open; reported to Askar (owner). Untested.

---

## Frozen target retest (`0a3a28a`, 21 Dec 2026)

All promotion attacks were repeated on the Red Team target commit and stayed blocked:
forged discount fields, replayed payment, late coupon, tampered quote, coupon guessing
(429), newsletter flood (429), two payments sent in parallel (exactly one order),
failed payment not consuming the coupon, and a reused confirmation link (no second
coupon). Details, screenshots and raw Burp captures: `docs/self_test_ali.md` Part C,
`docs/evidence/screenshots/FT-*.png`, `docs/evidence/burp/FT-*.xml`.

---

## Tested and not vulnerable

The attacks in `docs/evidence/promotion_sql_injection.md`,
`docs/evidence/promotion_xss.md` and `docs/evidence/promotion_coupon_abuse.md`
were tried against the real routes and blocked (tested, not vulnerable).
