# Security Test A-SEC-03: Coupon Forgery, Replay and Double Spending

## 1. Test Information

- Security topics: Business-logic abuse and insecure design (OWASP A06),
  software and data integrity (OWASP A08), replay, race conditions,
  information disclosure through error messages, exceptional conditions (OWASP A10)
- Coverage matrix: **C04** insecure design, **C07** access control (another user's
  coupon), **C17** request limits, per row SR-12 Business logic integrity (evidence ID A-SEC-03)
- Responsible member: Ali (promotions); checkout route owned by Askar
- Features: Coupons and newsletter (F4), Checkout and orders (F5)
- Entry points: `POST /checkout/apply-coupon`, `POST /checkout` (hidden fields
  `checkout_quote`, `idempotency_key`, `coupon_code`), `POST /newsletter/subscribe`,
  `POST /newsletter/confirm/<token>`
- Severity if vulnerable: High (paying less than the real price, unlimited
  discounts, using another customer's coupon)
- Status: Naive demonstrations reproduced; SecureShop defenses tested and passed

## 2. Attack Scenarios

1. **Forged discount:** edit hidden form fields (`discount=39.99`,
   `total=0.01`, `price`, `user_id`, `coupon_id`) before paying.
2. **Coupon slipped into the final request:** add a coupon code to the payment
   POST without applying it first.
3. **Tampered quote:** change the signed checkout quote.
4. **Replay:** resend the exact payment request with the old session cookie.
5. **Double spending:** use a single-use coupon on two orders, or race two
   checkouts for its last use.
6. **Stale coupon:** take a quote, let the coupon expire or run out, then pay.
7. **Unexpected order:** apply a coupon, empty the cart, then pay.
8. **Failed payment:** check that a coupon is not used up when payment fails.
9. **Wrong recipient:** use a personal newsletter coupon from another account, or
   register the victim's email without confirming it.
10. **Enumeration:** compare error messages for unknown, expired, inactive,
    exhausted and other-recipient codes.
11. **Error leakage:** cause an internal error during payment.
12. **Newsletter abuse:** sign up repeatedly, reuse the confirmation link,
    vary the email's letter case, forge the token, and guess coupon codes.

## 3. Root Causes

- Trusting money values or decisions sent by the browser.
- Checking a usage counter and updating it in two separate steps (a race).
- Not tying a payment request to a single, signed, one-time quote.
- Detailed error messages that reveal which codes exist.

## 4. Naive Implementations

Demonstration file: `tests/test_naive_promotions_demo.py`

| Test | Naive behaviour reproduced |
|---|---|
| `test_forged_discount_naive_vs_secure` | `/_demo/naive-checkout` charged 0.01 for a 40.00 cart after `discount=39.99` was sent |
| `test_double_spend_naive_vs_secure` | Read-then-write redemption let a single-use coupon be spent twice (`used_count` reached 2 with `max_uses=1`) |
| `test_enumeration_naive_vs_secure` | Three different messages revealed which codes exist, and one leaked the owner's email |

Result: PASS: each abuse was reproduced against the naive code.

## 5. SecureShop Defenses

- **Server-side money:** `app/services/checkout_service.py`
  (`build_checkout_preview`, `pay_for_cart`) prices the cart from `Product`
  rows and gets the discount only from `validate_coupon()` in
  `app/promotions/service.py`. Form fields other than the quote, key and code
  are never read.
- **Signed quote:** `app/checkout/routes.py` signs user, cart, coupon code,
  idempotency key and total (10-minute lifetime). The payment POST must match
  it exactly, and the total is recalculated and compared again.
- **Idempotency:** `Order.idempotency_key` is unique, so a replayed request
  fails and the whole transaction rolls back.
- **One transaction:** credit debit, order and items, `redeem_coupon()`, stock
  update and ledger entry commit together. Any failure rolls everything back.
- **Race-safe redemption:** `redeem_coupon()` increments `used_count` with a
  conditional `UPDATE ... WHERE used_count < max_uses`, requires exactly one
  updated row, checks the per-user limit after taking the write lock, and allows
  one redemption per order (unique `order_id`). The database CHECK
  `used_count <= max_uses` is a second safety net.
- **Recipient binding:** personal coupons require a confirmed account whose
  email matches `assigned_email`.
- **Uniform errors:** every failure gives "This coupon cannot be applied.",
  and payment errors give a generic message with no internal details.
- **Newsletter:** double opt-in with a signed 24-hour token, one subscriber and
  one coupon per normalized email, the same reply whether or not the email is
  subscribed, 3 signups per minute, and coupon codes with 128 random bits
  (`secrets.token_hex(16)`).

## 6. Defensive Security Tests

Test file: `tests/test_security_promotions.py`

| Scenario | Test | Result |
|---|---|---|
| 1 | `test_forged_discount_and_total_fields_are_ignored` | Order total 36.00 (server value) |
| 2 | `test_coupon_cannot_be_added_on_final_post_without_a_matching_quote` | No order, no charge |
| 3 | `test_tampered_checkout_quote_is_rejected` | No order, no charge |
| 4 | `test_replayed_final_payment_request_charges_once` | 1 order, 1 redemption, 1 ledger row, charged once |
| 5 | `test_single_use_coupon_cannot_be_spent_on_a_second_order` | Second use rejected |
| 5 | `test_concurrent_redemption_global_limit` (`tests/test_promotions.py`) | Two threads, one success |
| 6 | `test_stale_coupon_in_quote_is_rejected_after_it_is_used_up` | No order, credit and stock unchanged |
| 7 | `test_coupon_applied_then_cart_emptied_cannot_pay` | No order |
| 8 | `test_failed_payment_does_not_consume_coupon` | `used_count` stays 0 |
| 9 | `test_forwarded_personal_coupon_is_rejected_for_another_account`, `test_personal_coupon_requires_confirmed_owner_account` | Rejected |
| 10 | `test_coupon_failures_are_indistinguishable` (5 cases) | Same single message, no reason words |
| 11 | `test_unexpected_checkout_error_does_not_leak_details` | Generic message, full rollback |
| 12 | `test_repeated_signup_and_reused_confirmation_link_issue_one_coupon`, `test_case_variants_of_an_email_get_one_coupon`, `test_newsletter_does_not_reveal_whether_email_is_subscribed`, `test_confirmation_token_cannot_be_retargeted_to_another_email`, `test_newsletter_coupon_codes_are_unguessable` | One coupon per email, identical replies, forged token rejected, 2,000 codes all unique |
| Access | `test_coupon_actions_require_login` | Redirect to login |

Already covered elsewhere: CSRF on apply-coupon (`tests/test_checkout.py`) and
on newsletter forms (`tests/test_promotions.py`); rate limits returning HTTP 429
(`test_apply_coupon_rate_limit_is_per_user`, `test_newsletter_subscription_rate_limit`).

Observed result: PASS.

## 7. Evidence

- Test output: `docs/evidence/promotion_security_tests.txt`
- Naive versus secure output: `docs/evidence/promotion_naive_comparison.txt`
- Browser and Burp self-test (`docs/self_test_ali.md`, screenshots in
  `docs/evidence/screenshots/`):
  - Scenario 1, forged fields: ST-08. `discount=88.99&total=0.01` added in Burp;
    order saved at 80.10.
  - Scenarios 2 and 3, late coupon / tampered quote: ST-10. Both refused; 0 orders,
    credit unchanged.
  - Scenario 4, replay: ST-09. Repeater replay got 302 back to checkout; still one order.
  - Scenario 5, reuse: ST-03. Scenario 9, other recipient: ST-05.
  - Newsletter abuse and limits: ST-04, ST-12 (CSRF removed: 400), ST-13 and ST-14
    (HTTP 429).

## 8. Conclusion

The naive checkout trusted the browser's discount, spent a single-use coupon
twice and revealed which codes exist. SecureShop computes every amount on the
server, binds the payment to a signed one-time quote, redeems coupons with a
conditional update inside the order transaction, and returns identical errors.
No tested sequence produced an unearned discount, a second use, or a partial
update.

The naive code is test-only and adds no vulnerable route to SecureShop.
