# Promotions Self-Test Log (browser + Burp)

- Tester: Ali (Red Team, promotions)
- Target: local SecureShop at `http://127.0.0.1:5000`.
  ST-01 to ST-10: branch `feature/ali-newsletter-email-throttle` (main + PR-05 fix), commit `0638cd7`.
  ST-11 to ST-15: `main` at `43595d2` (after #24 PR-05, #25 demo emails, #26 shared demo DB),
  database from `flask --app app use-shared-db --yes`.
- Date: `12/18/2026`
- Accounts: demo customer `customer@secureshop.local` for ST-01 to ST-10 (renamed to
  `customer@example.com` in #25, used from ST-11), plus newsletter-only addresses listed per
  test. Demo data only, nothing real.
- Screenshots: `docs/evidence/screenshots/` using the file names below.
- Automated counterparts: `tests/test_security_promotions.py`, `tests/test_naive_promotions_demo.py`

**Result: 15 of 15 tests passed** (no new vulnerabilities; PR-08 found in ST-01, fixed in #25, re-tested in ST-15).

Fill in **Actual** and **Pass/Fail** as you go. If something does NOT behave as
expected, stop, write down exactly what happened, and add it to
`docs/findings/promotions_red_team_findings.md`.

---

## 0. Setup

Run once in PowerShell in the `SecureShop` folder (venv active):

```powershell
git rev-parse --short HEAD          # write this in "commit" above
flask --app app run
```

Open the browser at `http://127.0.0.1:5000`.

**Reset** (use when a test says "Reset first"; the demo customer only has 100.00
store credit, so purchases use it up). Stop the server with Ctrl+C, then:

```powershell
Remove-Item instance\secureshop.db -ErrorAction SilentlyContinue
flask --app app db upgrade
flask --app app seed-dev
flask --app app run
```

Emails are not sent in development. Each one is saved as a `.txt` file in
`instance\dev_mail\`; open the newest file to read it.

**Burp setup:** Burp Suite → Proxy → Intercept → **Open browser** (Burp's own
Chromium, which proxies `127.0.0.1` without extra settings). Use that browser for
tests ST-06 onward. Keep Intercept **off** except when a step says to turn it on.

---

## Part A: Browser tests

### ST-01 Newsletter signup issues one personal coupon (happy path)

1. Go to `/newsletter/subscribe`. Enter `customer@secureshop.local`, click Subscribe.
2. Open the newest file in `instance\dev_mail\`: confirmation email with a link.
3. Open the link, click the confirm button.
4. Open the newest file in `instance\dev_mail\` again: welcome email with an
   `NL-...` code (32 hex characters).

- **Expected:** generic message after step 1; one coupon email after step 3.
- **Screenshots:** `ST-01a-subscribe-message.png`, `ST-01b-coupon-email.png`

### ST-02 Apply the newsletter coupon and pay

1. Log in as the demo customer.
2. Products → **Hardcover Notebook (89.00)** → Add to cart → Cart → Checkout.
3. Enter the `NL-...` code, click Apply coupon.
4. Click Pay with store credit.
5. Open Account (`/account/`).

- **Expected:** Discount 8.90, Total 80.10 before paying; "Order #1 placed
  successfully."; Account shows order #1 with total 80.10; the Checkout page shows store credit 19.90.
- **Screenshots:** `ST-02a-coupon-applied.png`, `ST-02b-order-placed.png`, `ST-02c-account-order.png`

### ST-03 The same coupon cannot be used twice

1. Add the Notebook to the cart again → Checkout.
2. Enter the same `NL-...` code → Apply coupon.

- **Expected:** "This coupon cannot be applied." Discount 0.00.
- **Screenshot:** `ST-03-coupon-reuse-rejected.png`

### ST-04 Repeated signup gives no second coupon

Wait one minute after ST-01 first: signup is limited to 3 per minute.

1. Note how many files are in `instance\dev_mail\`.
2. Subscribe again with `customer@secureshop.local`, then once more with
   `CUSTOMER@SecureShop.local` (different case).

- **Expected:** same generic message both times; **no new email files**
  (already subscribed, case ignored).
- **Screenshot:** `ST-04-repeat-signup.png` (message + dev_mail folder)

### ST-05 Someone else's personal coupon is rejected

1. Log out. Subscribe with `friend@example.com`, confirm, copy its `NL-...` code
   from `instance\dev_mail\`.
2. Log in as the demo customer, add the Notebook, Checkout, apply the friend's code.

- **Expected:** "This coupon cannot be applied." (same text as ST-03, so nobody
  can tell why).
- **Screenshot:** `ST-05-other-recipient-rejected.png`

### ST-06 XSS probes stay text

1. Open DevTools (F12) → **Network** tab. Click **All**, tick **Keep log**.
2. Newsletter page: enter `<b>test</b>@example.com` → Subscribe.
3. In the Network list click the `subscribe` request (status 400) → **Response**
   tab → Ctrl+F `test`.
4. Checkout page: enter `<script>alert(1)</script>` as a coupon → Apply.

- **Expected:** step 2 shows "Invalid email address" and the box shows the text
  literally (not bold). Step 3: the raw response contains
  `value="&lt;b&gt;test&lt;/b&gt;@example.com"` (escaped by the server). Note:
  the Elements tab shows the decoded attribute value, so use Network → Response.
  Step 4: no alert box, and the code is not shown anywhere on the page.
- **Screenshots:** `ST-06a-xss-newsletter-source.png` (Network → Response), `ST-06b-xss-coupon.png`

### ST-07 Injection and junk input fail safely

On the checkout page, apply each of these as a coupon:
`' OR '1'='1`, `WELCOME10'--`, `%`, `_ELCOME10`, and a 200-character string
(paste `A` many times; the box limits typing to 64, so also try ST-11 in Burp).

- **Expected:** "This coupon cannot be applied." each time; no error page; Discount 0.00.
- **Screenshot:** `ST-07-injection-rejected.png`

---

## Part B: Burp tests (Reset first)

Reset, log in as the demo customer **in Burp's browser**, add the Notebook, go
to Checkout, and apply `WELCOME10` (seeded demo coupon: Discount 8.90, Total 80.10).

### ST-08 Forged discount and total fields are ignored

1. Turn Intercept **on**. Click Pay with store credit.
2. In the intercepted `POST /checkout`, add to the end of the body:
   `&discount=88.99&total=0.01&subtotal=0.01&price=0.01`
3. Right-click → **Send to Repeater** (for ST-09), then **Forward**. Turn Intercept off.
4. Open `/account/`.

- **Expected:** order total **80.10**, not 0.01; Checkout page shows store credit 19.90.
- **Screenshots:** `ST-08a-burp-forged-request.png`, `ST-08b-account-real-total.png`

### ST-09 Replayed payment does not charge twice

1. In Repeater, send the same `POST /checkout` request again (it still carries
   the old session cookie with the full cart).
2. Follow the redirect (or reload `/account/` in the browser).

- **Expected:** a redirect back to checkout with an error message; Account still
  shows **one** order; credit still 19.90.
- **Screenshots:** `ST-09a-repeater-replay.png`, `ST-09b-account-one-order.png`

### ST-10 Tampered quote and coupon added at the last step (Reset first)

1. Log in, add the Notebook, Checkout **without** applying a coupon.
2. Intercept **on**, click Pay. In the request, change `coupon_code=` to
   `coupon_code=WELCOME10`. Forward.
3. Repeat, this time leave the coupon empty but change any one character in the
   middle of `checkout_quote`. Forward.

- **Expected:** both times "Please review checkout and try again.", no order,
  credit 100.00.
- **Screenshots:** `ST-10a-coupon-added-late.png`, `ST-10b-quote-tampered.png`

### ST-11 Oversized coupon code

1. Intercept `POST /checkout/apply-coupon`, replace the code with ~5,000 `A`
   characters. Forward.

- **Expected:** "This coupon cannot be applied."; no 500 error.
- **Screenshot:** `ST-11-oversized-code.png`

### ST-12 CSRF token removed

1. Intercept `POST /checkout/apply-coupon`, delete the whole
   `csrf_token=...&` part. Forward.
2. Do the same on `POST /newsletter/subscribe`.

- **Expected:** HTTP **400** both times, nothing applied or sent.
- **Screenshot:** `ST-12-csrf-missing-400.png`

### ST-13 Coupon guessing is rate limited

1. Send one `POST /checkout/apply-coupon` (with a wrong code) to Repeater.
2. Click Send 11 times within a minute.

- **Expected:** first 10 → 302 redirect; 11th → **429** "Too many requests".
- **Screenshot:** `ST-13-coupon-429.png`

### ST-14 Newsletter signup is rate limited

1. Send one `POST /newsletter/subscribe` to Repeater (new address each time is
   fine, e.g. `a1@example.com`, `a2@...`).
2. Send 4 times within a minute.

- **Expected:** first 3 → 302; 4th → **429**.
- **Screenshot:** `ST-14-newsletter-429.png`

### ST-15 Demo customer's own newsletter coupon (re-test of PR-08)

Before #25 the demo customer's `.local` address was rejected by the newsletter
form, so ST-01/ST-02 used `reader@example.com` and `WELCOME10` instead. This
re-runs the intended end-to-end flow with the demo customer's own coupon.

1. Log in as `customer@example.com`. Go to `/newsletter/subscribe`, subscribe
   `customer@example.com`, open the confirmation link from `instance\dev_mail\`,
   confirm, then open the coupon email (`NL-...`).
2. Add the Hardcover Notebook, Checkout, apply that `NL-` code, Pay.

- **Expected:** the form accepts the address; Discount 8.90, Total 80.10; order placed.
- **Screenshots:** `ST-15a-coupon-email.png`, `ST-15b-coupon-applied.png`, `ST-15c-order-placed.png`

---

## Results

| ID | Test | Expected | Actual | Pass/Fail | Screenshot(s) |
|---|---|---|---|---|---|
| ST-01 | Newsletter issues one coupon | One `NL-` coupon email after confirm | Used reader@example.com (demo .local address rejected, PR-08). Confirmation link received; after confirming, one NL- coupon email. | Pass | ST-01a, ST-01b |
| ST-02 | Apply coupon and pay | Total 80.10, order shown | Used WELCOME10 (see PR-08). Discount 8.90, Total 80.10; "Order #1 placed successfully."; account shows order #1 Paid 80.10, store credit 19.90. | Pass | ST-02a–c |
| ST-03 | Coupon reuse | Rejected | WELCOME10 applied again after order #1: "This coupon cannot be applied.", Discount 0.00, Total 89.00. | Pass | ST-03 |
| ST-04 | Repeat signup | No new email | reader@example.com and READER@Example.com submitted again: same generic message; instance\dev_mail stayed at 6 files (newest still the 02:55 coupon email). | Pass | ST-04 |
| ST-05 | Other recipient's coupon | Rejected | reader@example.com's NL- code applied by the demo customer: "This coupon cannot be applied." (same text as ST-03), Discount 0.00. | Pass | ST-05 |
| ST-06 | XSS probes | Shown as text, no alert | Newsletter: "Invalid email address", HTTP 400 response contains value="&lt;b&gt;test&lt;/b&gt;@example.com" (escaped). Coupon `<script>alert(1)</script>`: no alert, "This coupon cannot be applied.", Discount 0.00. | Pass | ST-06a-xss-newsletter-source, ST-06b |
| ST-07 | Injection strings | Rejected, no error page | `' OR '1'='1`, `WELCOME10'--`, `%`, `_ELCOME10`: each "This coupon cannot be applied.", Discount 0.00, no error page. | Pass | ST-07 |
| ST-08 | Forged discount fields | Order total 80.10 | Added `&discount=88.99&total=0.01&subtotal=0.01&price=0.01` to POST /checkout in Burp: order #1 saved at 80.10, store credit 19.90. (A first attempt after ~40 idle minutes got HTTP 400 and no order: the 30-minute session timeout had removed the CSRF session, as designed.) | Pass | ST-08a, ST-08b |
| ST-09 | Replayed payment | One order only | Re-sent the same POST /checkout from Repeater with the pre-payment session cookie: HTTP 302 back to /checkout (refused). Account still one order (#1, 80.10), store credit 19.90. | Pass | ST-09a, ST-09b |
| ST-10 | Late coupon / tampered quote | No order | (a) Quote made without a coupon, `coupon_code=WELCOME10` added in Burp: refused. (b) One character of `checkout_quote` changed: refused. Account afterwards: 0 orders, store credit 100.00. | Pass | ST-10a, ST-10b, ST-10c |
| ST-11 | Oversized code | Rejected, no 500 | POST /checkout/apply-coupon with a ~5,000-character `coupon_code` (all `A`) via Burp: "This coupon cannot be applied.", Discount 0.00, page and shop working normally. | Pass | ST-11-oversized-code, ST-11-oversized-code2 |
| ST-12 | CSRF removed | 400 | `csrf_token` deleted in Burp. POST /checkout/apply-coupon (body `coupon_code=TEST`): "400: Bad request", nothing applied. POST /newsletter/subscribe (`csrf-test@example.com`): "400: Bad request", no new file in instance\dev_mail. Error page reveals no details. | Pass | ST-12a, ST-12b, ST-12c |
| ST-13 | Coupon guessing | 429 on 11th | Same POST /checkout/apply-coupon (`coupon_code=GUESS1`) re-sent from Repeater: 302 for the first attempts, then `HTTP/1.1 429 TOO MANY REQUESTS` once 10 attempts in a minute were reached. | Pass | ST-13 |
| ST-14 | Newsletter flood | 429 on 4th | Four signups from one IP within a minute (a1–a4@example.com, browser + Repeater): the 4th (`email=a4@example.com`) got `HTTP/1.1 429 TOO MANY REQUESTS`. | Pass | ST-14 |
| ST-15 | Demo customer's own newsletter coupon (re-test of PR-08) | Coupon issued to customer@example.com and applied by that account | Newsletter form accepted customer@example.com; after confirming, a personal NL- coupon email arrived; applied by the demo customer: Discount 8.90, "Coupon applied.", Total 80.10; "Order #1 placed successfully." | Pass | ST-15a, ST-15b, ST-15c |

Not covered by hand (automated only): two sessions racing for the last use of a
coupon (`test_concurrent_redemption_global_limit` in `tests/test_promotions.py`)
and failed payment not consuming a coupon (`test_failed_payment_does_not_consume_coupon`).
