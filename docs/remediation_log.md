# Blue Team Remediation Log

Owner: Youssef (Blue Team, configuration).
Red Team target: frozen commit `0a3a28a` (findings in `docs/evidence/sandy_formal_assessment.md`).
Remediation PR: [#38](https://github.com/Youssifyahiaa/SecureShop/pull/38), branch `fix/rt-security-hardening`.
Code commit on the branch: `4a5d9d3`. PR #38 is squash-merged into `main` as `bf756b4`, the
**remediation verification target**. Sandy verified it independently (see "Independent verification" below).

All tests are in `tests/test_rt_hardening.py` (31 tests). Each one fails when its control is removed;
see "Proof that the tests guard the controls" below.

## Findings

| Finding | Decision | PR | Commit | Test(s) | How the Red Team can verify |
|---|---|---|---|---|---|
| RT-S03 Browser security headers / framing | **Fixed + independently verified** | #38 | `4a5d9d3` | `test_rt_s03_security_headers_on_public_pages_and_static`, `test_rt_s03_security_headers_on_logged_in_and_admin_pages`, `test_rt_s03_csp_never_allows_inline_or_remote_script`, `test_rt_s03_stricter_route_referrer_policy_is_kept` | `curl -I http://127.0.0.1:5000/login` and `curl -I http://127.0.0.1:5000/static/css/style.css` show `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin` and the CSP below. Put the page in an `<iframe>` on another origin: the browser refuses to frame it. |
| RT-S02 Sensitive response caching | **Fixed + independently verified** | #38 | `4a5d9d3` | `test_rt_s02_no_store_on_account_pages_when_logged_in`, `test_rt_s02_no_store_on_auth_pages_for_anonymous_visitors`, `test_rt_s02_no_store_on_reset_and_confirm_link_pages`, `test_rt_s02_login_redirect_itself_is_no_store`, `test_rt_s02_static_files_keep_normal_caching`, `test_rt_s02_public_pages_cacheable_for_anonymous_visitors` | `curl -I http://127.0.0.1:5000/login` and `curl -I http://127.0.0.1:5000/reset-password` show `Cache-Control: no-store` and `Pragma: no-cache`. In Burp, any response to a logged-in session (e.g. `GET /account/`) has the same headers. `curl -I http://127.0.0.1:5000/static/css/style.css` keeps Flask's normal `Cache-Control: no-cache` (ETag revalidation), with no `no-store`. Log out and press Back: the account page is re-requested, not shown from cache. |
| RT-S12 / RT-S16 Session timeout policy | **Fixed + independently verified** (policy: 30-minute idle timeout) | #38 | `4a5d9d3` | `test_rt_s12_default_idle_timeout_is_30_minutes`, `test_rt_s12_login_cookie_is_permanent_with_session_lifetime`, `test_rt_s12_expired_session_redirects_to_login`, `test_rt_s12_activity_refreshes_the_idle_timer`, `test_rt_s12_session_minutes_env_controls_lifetime` | Log in. The `Set-Cookie: session=...` on the login response has `Expires` 30 minutes ahead, plus `HttpOnly` and `SameSite=Lax`. Save that cookie, wait more than `SESSION_MINUTES` (set `SESSION_MINUTES=1` in `.env` for a quick check) and replay it in Burp Repeater on `GET /account/`: the response is `302` to `/login`. The server rejects it even if the browser would still send it. |
| RT-S20 Development email outbox | **Fixed + independently verified** | #38 | `4a5d9d3` | `test_rt_s20_dev_outbox_refused_outside_development_and_test` (empty / `production` / `staging`), `test_rt_s20_dev_outbox_still_works_in_development_and_test`, `test_rt_s20_reset_request_outside_dev_is_generic_and_writes_nothing` | Start the app with `SECURESHOP_ENV=production` and an empty `MAIL_SERVER`, then request a password reset for a known account. No new file appears in `instance/dev_mail/`. The log shows `[MAIL] not sent to c***@example.com: ...` (masked). The page shows the same generic message as for an unknown email. |
| RT-S11 Coupon replacement / stacking | **Fixed + independently verified** | #37 (Ali) | `1cec954` | `tests/test_coupon_stacking.py` | Apply one coupon, then another, on `/checkout`: the second replaces the first and only one discount is ever applied to the order. |
| RT-S21 Dependency hashes | **Accepted risk** | #38 (docs) | n/a | n/a (`docs/evidence/sandy_dependency_audit.txt`: pip-audit, no known vulnerabilities) | `pip-audit -r requirements.txt` reports no known vulnerabilities. All 35 requirements are pinned with `==`. See the accepted-risk note below. |

## Control details

### RT-S03: headers (`app/security_headers.py`, registered in `create_app`)

An `after_request` hook adds these to every response, static files and error pages included:

```
X-Content-Type-Options: nosniff
X-Frame-Options: DENY
Referrer-Policy: strict-origin-when-cross-origin
Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline';
  img-src 'self' data:; form-action 'self'; frame-ancestors 'none'; base-uri 'self'; object-src 'none'
```

Routes that already send a stricter value keep it. The hook uses `setdefault`, so the password-reset
and newsletter-confirm pages still send `Referrer-Policy: no-referrer`.

How the CSP was chosen. All templates and `app/static/` were scanned before writing it:

| Looked for | Found | Consequence |
|---|---|---|
| Inline `<script>` / `javascript:` | none | `script-src 'self'` (no inline, no eval, no remote) |
| `on*=` event handlers | none | nothing to allow |
| External URLs (CDN, fonts, remote images) | none; `products.image_url` is empty in the seed and is not rendered | `img-src 'self' data:`, no `https:` needed |
| Forms posting elsewhere | none (all `url_for` / same page) | `form-action 'self'` |
| Inline `<style>` block | `app/templates/admin/dashboard.html` | needs `style-src 'unsafe-inline'` |
| `style="..."` attributes | `app/templates/admin/audit_logs.html`, `app/templates/admin/users.html`, `app/templates/auth/login.html`, `app/templates/promotions/confirm.html` | needs `style-src 'unsafe-inline'` |

`'unsafe-inline'` covers **styles only**. Inline CSS cannot run code, and scripts stay `'self'` only.
To reach `style-src 'self'`, the owners of the five templates above would move those styles into
`app/static/css/style.css`. No template was changed in this PR.

**HSTS is not sent**, because the demo runs on plain `http://127.0.0.1`. Production recommendation:
behind HTTPS, add `Strict-Transport-Security: max-age=31536000; includeSubDomains` and set
`SESSION_COOKIE_SECURE=true`.

### RT-S02: caching

`Cache-Control: no-store` and `Pragma: no-cache` go on:

- every response to a logged-in user (account, cart, checkout, admin, and the post-login redirect);
- the login, register, email-confirm and both password-reset pages, even for anonymous visitors.

Static files are excluded and keep Flask's default caching. Public pages viewed anonymously
(home, product list) are not forced to `no-store`.

### RT-S12: idle session timeout

- `PERMANENT_SESSION_LIFETIME` = `SESSION_MINUTES` from the environment (default 30). The variable is
  listed in `.env.example` and the README.
- Login sets `session.permanent = True`. `SESSION_REFRESH_EACH_REQUEST = True` re-signs the cookie on
  every request, so the 30 minutes count from the **last** request (idle timeout).
- The timeout is enforced on the server. Flask rejects a cookie whose signature timestamp is older
  than the lifetime, so a copied or stolen cookie stops working after 30 idle minutes.
- Remember-me is not offered (`login_user` is called without `remember=True`). It is still configured
  defensively: `REMEMBER_COOKIE_DURATION` = session lifetime, `HttpOnly`, `SameSite=Lax`, and
  `Secure` follows `SESSION_COOKIE_SECURE`, like the session cookie.

### RT-S20: development outbox

- The file outbox (`instance/dev_mail/`) is used only when `TESTING` is on or `SECURESHOP_ENV` is
  `development` or `test`.
- In any other environment without `MAIL_SERVER`, the email is not written anywhere. An error is
  logged with the masked recipient only (never the body, link or code), and `send_email` returns
  `False`. Callers already show the same generic message either way, so there is no account
  enumeration.
- Retention: `instance/dev_mail/` is gitignored, holds demo emails only, and can be deleted at any time.

### RT-S21: accepted risk (dependency integrity)

No change to installation. Current state: every requirement is pinned to an exact version, and
`pip-audit` reports no known vulnerabilities (`docs/evidence/sandy_dependency_audit.txt`). Residual
risk: without hashes, a compromised package index could serve a different file for the same version.
For a demo installed from PyPI by the team, this is accepted.

Production recommendation: generate a hash-locked file with
`pip-compile --generate-hashes -o requirements.lock requirements.in`, and install with
`pip install --require-hashes -r requirements.lock`.

## Proof that the tests guard the controls (mutation check)

Each control was removed in turn, the matching tests were run, and the code was restored.

| Control removed | Result |
|---|---|
| `register_security_headers(app)` not called | 11 RT-S03 tests fail |
| `script-src` weakened to `'self' 'unsafe-inline'` | 11 RT-S03 tests fail |
| no-store block disabled | 6 RT-S02 tests fail |
| static-file exclusion removed | `test_rt_s02_static_files_keep_normal_caching` fails |
| lifetime back to Flask's default 31 days | 4 RT-S12 tests fail, including `test_rt_s12_expired_session_redirects_to_login` |
| `session.permanent = True` removed from login | `test_rt_s12_login_cookie_is_permanent_with_session_lifetime` fails |
| `SESSION_REFRESH_EACH_REQUEST = False` | `test_rt_s12_default_idle_timeout_is_30_minutes` fails (the behaviour itself stays idle-based, because the per-session request counter modifies the session on every request) |
| outbox environment guard removed | 4 RT-S20 tests fail |

## Verification run (21 December 2026)

- `python -m pytest -q`: **546 passed** (515 before this PR, plus 31 new).
- `flask --app app db heads`: single head `a7d3e5f1b2c4`. `flask --app app db check`: no new
  upgrade operations (no migration in this PR).
- Real-browser smoke test (headless Chrome over the DevTools protocol, run on a copy of the dev
  database), **22/22 checks**: anonymous pages render with the stylesheet; customer login, browse,
  product detail, add to cart, checkout with `WELCOME10` (89.00, then 8.90 off, 80.10 paid), order
  placed and listed on `/account/`, profile, logout; admin dashboard, users and audit logs. Inline
  `style=` attributes and the admin `<style>` block still apply. An injected inline `<script>` is
  blocked by the CSP. No other CSP violation was reported on any page.

## Independent verification (Sandy, on `bf756b4`)

Sandy (assessor) re-ran the regression tests on the remediation target `bf756b4` on 21 December 2026.
Full record: [docs/evidence/sandy_remediation_verification.md](evidence/sandy_remediation_verification.md).

| Finding | Tests | Result | Status |
|---|---|---|---|
| RT-S02 Sensitive response caching | `tests/test_rt_hardening.py` | 8/8 passed | Fixed + independently verified |
| RT-S03 Browser security headers | `tests/test_rt_hardening.py` | 12/12 passed | Fixed + independently verified |
| RT-S12 Session timeout (covers RT-S16) | `tests/test_rt_hardening.py` | 5/5 passed | Fixed + independently verified |
| RT-S20 Development email safeguards | `tests/test_rt_hardening.py` | 6/6 passed | Fixed + independently verified |
| RT-S11 Coupon replacement regression | `tests/test_coupon_stacking.py` | 6/6 passed | Fixed + independently verified |

- Targeted suite: **37 passed**. Full suite on `bf756b4`: **546 passed**.
- RT-S21 stays an accepted risk (pinned versions, `pip-audit` clean); the assessor's record lists it
  as "Blue Team accepted dependency audit and version pinning".
- The verification is automated regression only; no separate manual browser retest is claimed by
  the assessor. The final submission run (real browser, headers via `curl -I`) is in
  [final_test_run.md](final_test_run.md).
