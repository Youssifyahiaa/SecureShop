# Promotions: Red Team Findings (self-test)

- Tester: Ali (Red Team, promotions)
- Scope: newsletter signup and confirmation, coupon validation and redemption,
  coupon handling in checkout, migrations and seed data for promotions
- Environment: local test instance and automated tests only
- Status legend: **Confirmed** = behaviour demonstrated; **Fixed** = fix merged
  and retested; **Fix in review** = fix in an open PR; **Reported** = sent to owner

| ID | Title | Severity | Owner | Status |
|---|---|---|---|---|
| PR-01 | Coupon codes not stored in one form; lowercase codes can never be redeemed | Medium | Ali | Fix in review (PR: canonical coupon codes) |
| PR-02 | Fixed coupon worth 0.00 accepted and uses up a redemption | Low | Ali | Fix in review (same PR) |
| PR-03 | Coupon gateway rejects every valid coupon when no time is passed | Low | Askar / Ali | Fix in review (same PR) |
| PR-04 | Fresh database cannot be migrated (`table coupons already exists`) | High (availability) | Youssef | Reported |
| PR-05 | Newsletter confirmation emails limited per IP only | Low | Ali | Open (accepted risk, see below) |
| PR-06 | Newsletter page missing from the site navigation | Info (usability) | Mark | Reported |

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

## PR-05: Newsletter confirmation emails limited per IP only

- **Where:** `POST /newsletter/subscribe` (`@limiter.limit("3 per minute")`,
  keyed by client address)
- **Scenario:** an attacker who changes IP address could request many
  confirmation emails to one victim address (inbox flooding).
- **Existing mitigations:** nothing is created until the victim confirms; the
  victim receives at most one coupon; 3 requests per minute per address;
  `X-Forwarded-For` is not trusted.
- **Severity reasoning:** Low. Nuisance only; no account or financial impact.
- **Possible improvement:** also limit confirmation emails per target address
  (for example one per hour per normalized email).
- **Status:** open; documented as accepted risk unless time allows the change.

## PR-06: Newsletter missing from navigation

- **Where:** `app/templates/base.html`
- **Impact:** usability (F8): customers cannot find the newsletter signup that
  issues coupons.
- **Status:** reported to Mark (navigation owner).

---

## Tested and not vulnerable

The attacks in `docs/evidence/promotion_sql_injection.md`,
`docs/evidence/promotion_xss.md` and `docs/evidence/promotion_coupon_abuse.md`
were tried against the real routes and blocked (tested, not vulnerable).
