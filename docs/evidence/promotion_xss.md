# Security Test A-SEC-02: Cross-Site Scripting in Promotions

## 1. Test Information

- Security topic: XSS / unsafe output (OWASP A05), template escaping
- Coverage matrix: **C06** Cross-site scripting (evidence ID A-SEC-02)
- Responsible member: Ali
- Features: Newsletter signup form, coupon messages, checkout page
- Entry points: `email` on `/newsletter/subscribe`, `coupon_code` on
  `/checkout/apply-coupon`, coupon codes stored in the database and shown at
  `/checkout`, the token in `/newsletter/confirm/<token>`
- Severity if vulnerable: High (script runs in a customer's session)
- Status: Naive demonstration reproduced; SecureShop defenses tested and passed

## 2. Attack Scenario

- **Reflected:** an attacker sends a link or form that puts
  `<script>alert(1)</script>` into the coupon box or newsletter email, hoping the
  page echoes it back as HTML.
- **Stored:** a coupon code containing HTML characters (for example created
  through the admin panel) is later displayed on every customer's checkout page.

## 3. Root Cause

Writing untrusted text into HTML without escaping, for example with Jinja's
`|safe` filter or `Markup()`, lets the browser treat it as markup and run it.

## 4. Naive Implementation

Demonstration file: `tests/test_naive_promotions_demo.py`
Test: `test_xss_naive_vs_secure`

A test-only route `/_demo/naive-coupon-message` renders:

```jinja
<p>Coupon {{ code|safe }} is not valid.</p>
```

Observed result: `<script>alert(1)</script>` appeared in the page unchanged.

Result: PASS: the XSS was reproduced against the naive code.

## 5. SecureShop Defense

- All promotion and checkout templates rely on Jinja auto-escaping. None of them
  uses `|safe`, `Markup()` or `{% autoescape false %}` (checked by a test).
- `app/checkout/routes.py`, `apply_coupon`: a rejected code is never echoed. The
  customer sees one fixed message, "This coupon cannot be applied.", and only
  valid codes are kept in the session.
- `app/templates/promotions/subscribe.html`: the submitted email is shown back
  inside an escaped `value` attribute.
- `/newsletter/confirm/<token>`: an invalid token gets a fixed message and is
  not echoed.

## 6. Defensive Security Tests

Test file: `tests/test_security_promotions.py`

| Test | What it proves |
|---|---|
| `test_newsletter_form_echoes_input_as_text` (3 probes) | `<b>`, `<script>` and `<img onerror>` come back as `&lt;...&gt;` text |
| `test_rejected_coupon_code_is_never_echoed` (3 probes, incl. URL-encoded) | A rejected coupon code never appears in the page |
| `test_stored_coupon_code_with_html_is_escaped_on_checkout_page` | A real coupon whose code contains `"><B>X</B><SCRIPT>` is applied, and the checkout page shows it escaped |
| `test_invalid_newsletter_confirmation_token_is_not_echoed` | A script in the confirmation URL is not reflected |
| `test_promotion_templates_do_not_disable_escaping` | No `|safe` or `autoescape false` in promotion or checkout templates |

Observed result: PASS.

## 7. Evidence

- Test output: `docs/evidence/promotion_security_tests.txt`
- Naive versus secure output: `docs/evidence/promotion_naive_comparison.txt`
- Browser self-test: `docs/self_test_ali.md` ST-06. The HTTP 400 response to
  `<b>test</b>@example.com` contains `value="&lt;b&gt;test&lt;/b&gt;@example.com"`
  (`ST-06a-xss-newsletter-source.png`), and `<script>alert(1)</script>` as a coupon
  produced no alert (`ST-06b-xss-coupon.png`).

## 8. Conclusion

Turning escaping off made the naive page run the injected script. SecureShop
escapes every promotion value it displays and never reflects rejected coupon
codes, so the same probes stay plain text.

The naive route is added to the test app only and does not exist in SecureShop.
