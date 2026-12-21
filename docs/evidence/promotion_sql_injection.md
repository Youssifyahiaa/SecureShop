# Security Test A-SEC-01: Injection and Malformed Input in Promotions

## 1. Test Information

- Security topic: Injection (OWASP A05), untrusted input, SQL and command injection
- Coverage matrix: **C05** SQL injection and other injection (evidence ID A-SEC-01)
- Responsible member: Ali
- Features: Coupons at checkout (F4/F5), Newsletter signup (F4)
- Entry points: `POST /checkout/apply-coupon` (`coupon_code`),
  `POST /newsletter/subscribe` (`email`), `validate_coupon()`
- Severity if vulnerable: High (read or change any coupon, use disabled coupons)
- Status: Naive demonstration reproduced; SecureShop defenses tested and passed

## 2. Attack Scenario

A customer types SQL into the coupon box, for example `' OR '1'='1` or
`OLD99'--`, hoping the server pastes it into a query. If it did, the query would
return every coupon (including staff-only ones) or skip the "active" check and
accept a disabled coupon. The same idea is tried on the newsletter email field,
plus oversized, empty, NUL-byte, look-alike Unicode and CRLF header-injection input.

## 3. Root Cause

Building SQL text by joining strings lets user input change the structure of the
query instead of being compared as a value.

## 4. Naive Implementation

Demonstration file: `tests/test_naive_promotions_demo.py`
Test: `test_sql_injection_naive_vs_secure`

The naive lookup runs on a private in-memory sqlite3 database (never the
SecureShop database):

```python
sql = f"SELECT code, amount FROM coupons WHERE code = '{code}' AND active = 1"
```

Observed result:

- `' OR '1'='1` returned every active coupon, including `STAFF50`.
- `OLD99'--` commented out `AND active = 1` and returned the disabled coupon.

Result: PASS: the injection was reproduced against the naive code.

## 5. SecureShop Defense

- `app/promotions/service.py`, `validate_coupon()`: the code is trimmed,
  uppercased and limited to 64 characters, then looked up with the ORM:
  `select(Coupon).where(Coupon.code == normalized_code)`. SQLAlchemy sends it as
  a bound parameter, so it is only ever compared as data. Exact match is used,
  never `LIKE`, so `%` and `_` are not wildcards.
- `app/promotions/forms.py`, `NewsletterForm`: `DataRequired`, `Length(max=255)`
  and `Email()` validation run before any database access.
- `app/checkout/routes.py`, `apply_coupon`: login required, CSRF protected,
  limited to 10 attempts per minute per user, and one uniform failure message.
- No promotion or checkout file uses `os.system`, `subprocess`, `eval`, `exec`,
  `pickle` or SQL built from f-strings (checked by a test, below).

## 6. Defensive Security Tests

Test file: `tests/test_security_promotions.py`

| Test | What it proves |
|---|---|
| `test_coupon_injection_strings_are_treated_as_data` (8 payloads) | Through the real route: uniform error, no discount, coupon table unchanged |
| `test_validate_coupon_never_matches_injection_strings` | The service never matches an injection string |
| `test_malformed_coupon_codes_fail_safely` (8 inputs) | 65 and 10,000 characters, NUL bytes, full-width and RTL characters, blank: no error page, nothing applied |
| `test_newsletter_rejects_injection_and_malformed_email` (8 inputs) | HTTP 400, no email sent, no subscriber or coupon created (includes CRLF header injection) |
| `test_promotion_code_has_no_dangerous_sinks` | Source check of 8 files for shell, eval, pickle, string-built SQL, `Markup` and `|safe` |

Observed result: PASS (see the test output file below).

## 7. Evidence

- Test output: `docs/evidence/promotion_security_tests.txt`
- Naive versus secure output: `docs/evidence/promotion_naive_comparison.txt`
- Browser and Burp self-test: `docs/self_test_ali.md` ST-07 (injection strings) and
  ST-11 (5,000-character code), screenshots in `docs/evidence/screenshots/`

## 8. Conclusion

The naive string-built query was exploitable. SecureShop's coupon and newsletter
lookups use bound ORM parameters and validate length and format first, so the same
payloads are treated as plain data and return no unauthorized records. No shell
or evaluation path is reachable from the promotion inputs.

The naive code is test-only and adds no vulnerable route to SecureShop.
