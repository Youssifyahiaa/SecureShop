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

---

## Part C: Frozen target retest (`0a3a28a`)

**Result on the frozen target: 10 of 10 tests passed; FT-19 not applicable (admin coupon management not implemented). No vulnerabilities found.**

Red Team assessment target posted by Youssef on 21 Dec 2026:
`0a3a28a2304f53b62166bd4d4ff36428c52111f7`. Setup: `git checkout 0a3a28a`,
`flask --app app db upgrade`, `flask --app app use-shared-db --yes`, `flask --app app run`.
509 tests pass on this commit; evidence outputs regenerated
(`docs/evidence/promotion_security_tests.txt`: 69 passed,
`docs/evidence/promotion_naive_comparison.txt`: 5 passed, both stamped `0a3a28a`).

Promotion and checkout code is unchanged since `43595d2` (ST-11 to ST-15). The
retests below confirm the key attacks on the exact target, and ST-16 to ST-18 move
three scenarios from "automated only" to tested by hand.

- **Accounts:** `ali@example.com` / `Team-Demo-Pass-2026!` (1000.00 credit) unless a
  test says otherwise; `customer@example.com` / `Customer-Demo-Pass-2026!` (100.00).
- **Reset** between tests if needed: stop the app, `flask --app app use-shared-db --yes`, run again.
- **Raw captures:** for every Burp test, right-click the request in Repeater or
  Proxy → HTTP history → **Save item**, and save it to `docs\evidence\burp\` with the
  test ID as the name (for example `FT-08.xml`). The file holds the exact request and
  response. Cookies in it belong to demo accounts on a throwaway local database.
- **Screenshots:** `docs\evidence\screenshots\` with the `FT-` names below.

### FT-06 Newsletter link in the navigation (retest of PR-06)

1. Open `http://127.0.0.1:5000/` and click **Newsletter** in the top menu.

- **Expected:** the link exists and opens `/newsletter/subscribe`.
- **Screenshot:** `FT-06-navbar-newsletter.png`

### FT-08 Forged discount fields (retest of ST-08)

As `ali@example.com`: add the Hardcover Notebook, Checkout, apply `WELCOME10`. Intercept
**on**, click Pay, add `&discount=88.99&total=0.01&subtotal=0.01&price=0.01` to the body,
**Send to Repeater** (for FT-09), Forward, Intercept **off**. Open `/account/`.

- **Expected:** order total 80.10; credit 919.90.
- **Screenshots/captures:** `FT-08a-forged-request.png`, `FT-08b-account.png`, `burp\FT-08.xml`

### FT-09 Replayed payment (retest of ST-09)

In Repeater, send the FT-08 request again. Reload `/account/`.

- **Expected:** 302 back to `/checkout`; still one order; credit still 919.90.
- **Screenshots/captures:** `FT-09a-replay.png`, `FT-09b-account.png`, `burp\FT-09.xml`

### FT-10 Coupon added late / tampered quote (retest of ST-10)

As `ali@example.com`: Notebook in cart, Checkout **without** a coupon. (a) Intercept the
Pay request, change `coupon_code=` to `coupon_code=WELCOME10`, Forward. (b) Reload
Checkout, intercept Pay, change one character in the middle of `checkout_quote`, Forward.

- **Expected:** both "Please review checkout and try again."; no new order.
- **Screenshots/captures:** `FT-10a-late-coupon.png`, `FT-10b-tampered-quote.png`, `burp\FT-10a.xml`, `burp\FT-10b.xml`

### FT-13 / FT-14 Rate limits (retest of ST-13, ST-14)

Repeat ST-13 (apply-coupon sent 11 times in a minute) and ST-14 (4 newsletter signups in
a minute from Repeater).

- **Expected:** HTTP 429 on the 11th coupon attempt and on the 4th signup.
- **Screenshots/captures:** `FT-13-coupon-429.png`, `FT-14-newsletter-429.png`, `burp\FT-13.xml`, `burp\FT-14.xml`

### FT-17 Failed payment does not consume the coupon (Reset first)

Uses two separate browsers, so the same customer has two separate sessions.

1. **Burp browser:** log in as `customer@example.com`, add the Notebook, Checkout, apply
   `WELCOME10` (Total 80.10). Do not pay yet.
2. **Normal Chrome (or Edge):** log in as `customer@example.com`, add the Notebook,
   Checkout **without** a coupon, Pay (89.00). Credit is now 11.00.
3. **Burp browser:** click **Pay** on the 80.10 quote.
4. **Burp browser:** apply `WELCOME10` again.

- **Expected:** step 3 refused (not enough credit), no second order; step 4 still shows
  Discount 8.90, so the failed payment did not use up the coupon. `/account/` shows one
  order (89.00) and credit 11.00.
- **Screenshots:** `FT-17a-payment-refused.png`, `FT-17b-coupon-still-valid.png`, `FT-17c-account.png`

### FT-15 / FT-18 Demo customer's own coupon; confirmation link reused (Reset first)

1. Repeat ST-15 as `customer@example.com`: subscribe, confirm, take the `NL-` code from
   `instance\dev_mail\`, apply it, Pay. Keep the confirmation link.
2. **FT-18:** note the number of files in `instance\dev_mail\`, open the **same**
   confirmation link again and click confirm.

- **Expected:** step 1 as ST-15 (Discount 8.90, Total 80.10, order placed). Step 2: the
  same generic message, **no new email** (no second coupon).
- **Screenshots:** `FT-15-coupon-applied.png`, `FT-18-link-reused.png`

### FT-16 Two payments sent at the same moment (Reset first)

`WELCOME10` allows one use per customer. Two payments carrying it are sent in parallel.

1. As `ali@example.com`: Notebook in cart, Checkout, apply `WELCOME10`.
2. Intercept **on**, click Pay, **Send to Repeater**, then **Drop**. Intercept **off**.
3. Reload the Checkout page (new quote and idempotency key; the coupon stays applied).
   Intercept **on**, click Pay, **Send to Repeater**, **Drop**, Intercept **off**.
4. In Repeater, right-click the first tab → **Add tab to group** → **Create tab group**
   (name it `race`, tick both tabs). Select the group, then use the arrow next to **Send**
   → **Send group in parallel**.
5. Open `/account/`.

- **Expected:** both responses are 302 to `/checkout` (success and refusal look the same
  here), but the account shows **exactly one** order of 80.10 and credit 919.90. Applying
  `WELCOME10` again is refused.
- **Screenshots/captures:** `FT-16a-parallel-send.png`, `FT-16b-account-one-order.png`, `burp\FT-16-1.xml`, `burp\FT-16-2.xml`

### FT-19 Admin coupon management

1. Log in as `admin@example.com` / `Admin-Demo-Pass-2026!`, open `/admin/`.

- **Observed on the target:** the "Coupon Management" card says "Integration pending";
  there are no admin coupon routes. Admin creation and editing of coupons is **not
  implemented**, so it cannot be tested (owner: Askar). Recorded as untested / not
  applicable, not as a vulnerability.
- **Screenshot:** `FT-19-admin-coupon-pending.png`

### Frozen target results

| ID | Test | Expected | Actual | Pass/Fail | Evidence |
|---|---|---|---|---|---|
| FT-06 | Newsletter link in navigation (PR-06) | Link opens subscribe page | "Newsletter" shown in the top menu; opens /newsletter/subscribe. PR-06 fixed (#29). | Pass | FT-06 |
| FT-08 | Forged discount fields | Total 80.10 | ali@example.com, WELCOME10, `&discount=88.99&total=0.01&subtotal=0.01&price=0.01` added in Burp: order #1 saved at 80.10, store credit 919.90. Raw capture re-taken after a Reset (20:19) because the first save was the wrong item; same result. | Pass | FT-08a, FT-08b, burp/FT-08.xml |
| FT-09 | Replayed payment | One order only | Same forged POST /checkout re-sent from Repeater: `302 FOUND` → /checkout; still one order (#1, 80.10), credit 919.90. | Pass | FT-09a, FT-09b, burp/FT-09.xml |
| FT-10 | Late coupon / tampered quote | No order | (a) `coupon_code=WELCOME10` added to a quote made without a coupon; (b) one character of `checkout_quote` changed. Both `302` → /checkout and refused: account still 1 order (80.10), credit 919.90. Raw captures: `burp/FT-10b.xml` = (a) late coupon, `burp/FT-10a.xml` = (b) tampered quote. | Pass | FT-10a, FT-10b, FT-10c, burp/FT-10a.xml, burp/FT-10b.xml |
| FT-13 | Coupon guessing | 429 on 11th | POST /checkout/apply-coupon `coupon_code=GUESS1` re-sent from Repeater: `HTTP/1.1 429 TOO MANY REQUESTS` once the 10-per-minute limit was reached. | Pass | FT-13, burp/FT-13.xml |
| FT-14 | Newsletter flood | 429 on 4th | Four signups in a minute from one IP (a1–a4@example.com): the 4th (`email=a4%40example.com`) got `HTTP/1.1 429 TOO MANY REQUESTS`. | Pass | FT-14, burp/FT-14.xml |
| FT-15 | Demo customer's own coupon | Discount 8.90, order placed | customer@example.com subscribed via the navbar Newsletter link, confirmed, received NL-04B89BAD…; applied: Discount 8.90, "Coupon applied.", Total 80.10; paid (POST /checkout 20:34:10). | Pass | FT-15 |
| FT-16 | Two payments in parallel | Exactly one order | ali@example.com, two separate POST /checkout requests (different quotes and idempotency keys `IW5UoJ…`, `-MUY5l…`, both `coupon_code=WELCOME10`) sent with Burp Repeater "Send group (parallel)": both answered at 20:44:38 with `302` → /checkout. Account: exactly one order (80.10), credit 919.90; WELCOME10 (1 use per customer) used once. | Pass | FT-16a, FT-16b, burp/FT-16-1.xml, burp/FT-16-2.xml |
| FT-17 | Failed payment keeps coupon | Refused; coupon still valid | customer@example.com in two browsers. Browser 2 paid 89.00 without a coupon (credit → 11.00). Browser 1 then paid its WELCOME10 quote (80.10): "Your cart or balance changed. Review checkout and try again.", no order. Re-applying WELCOME10 still accepted (Discount 8.90). Account: 1 order (89.00), credit 11.00. | Pass | FT-17a–c |
| FT-18 | Confirmation link reused | No second coupon | Same confirmation link opened and confirmed again (20:35:20): generic "Your newsletter confirmation has been processed. Please check your email."; instance\dev_mail stayed at 16 files (no second coupon email). | Pass | FT-18 |
| FT-19 | Admin coupon management | Not implemented (untested) | As admin@example.com, /admin/: "Coupon Management" card shows "Integration pending"; no admin coupon routes on the target. Cannot be tested (owner: Askar). Not a vulnerability. | N/A | FT-19 |
