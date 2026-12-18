# Integrated auth regression

This report checks that authentication still behaves as designed now that the account/admin (Sandy),
promotions (Ali), catalog/cart (Mark) and checkout (Askar) work has been merged into `main`.

## What was tested

| | |
|---|---|
| Application code | `main` at `9dbb52ec1ab7d4ea3a47875cdd8f36a135e40f03` ("Make migrations work on a fresh database and test full upgrade (#20)"). This branch adds only tests and docs: `git diff --quiet main -- app migrations` reports no change. |
| Environment | Windows 11, Python 3.14.0, project `.venv` |
| Database | A new SQLite file built only by `upgrade head` (the real Alembic chain, not `db.create_all()`), copied fresh for each test |
| Mail | Development outbox (no `MAIL_SERVER`; under `TESTING` it is the in-memory `app.extensions["dev_outbox"]`) |
| Client | Flask test client: real routes, real session cookie. Each request gets its own app context, so the `user_loader` re-checks the session every time. |

## Commands

```powershell
.\.venv\Scripts\python -m pytest -q tests/test_auth_regression.py          # 14 passed
.\.venv\Scripts\python -m pytest -q tests/test_auth.py tests/test_auth_recovery.py `
    tests/test_session_counter.py tests/test_auth_regression.py           # 99 passed
.\.venv\Scripts\python -m pytest -q                                        # 381 passed
git log -p -- app/auth/                                                    # merge review below
```

To check that the new tests can fail, two controls were broken by hand and the file was restored
afterwards:

- Removing `user.session_version += 1` from `reset_password` made
  `test_old_session_logged_out_after_password_reset` fail.
- Weakening `_safe_next` to check only scheme and netloc made
  `test_external_next_goes_home[/\evil.com]` fail.

## Results

All tests below are in `tests/test_auth_regression.py` unless another file is named.

| Check | How tested | Expected | Actual | Test name | Result |
|---|---|---|---|---|---|
| Migrated schema has auth columns | Inspect `users` on the migrated DB | `email`, `password_hash`, `confirmed_at`, `role`, `session_version`, `reset_nonce` present | All present | `test_fresh_migration_has_auth_columns` | Pass |
| Register → confirmation email in dev outbox | `POST /register`, read the outbox | 302, generic flash, one "Confirm your SecureShop account" message containing `/confirm/<token>` | As expected | `test_register_outbox_unconfirmed_refused_confirm_then_login` | Pass |
| Unconfirmed login refused | `POST /login` with the correct password before confirming | 200, "Please confirm your email before logging in.", not logged in | As expected | same | Pass |
| Confirm → login | `GET` the outbox link, then `POST /login` | Confirmation page, `confirmed_at` set, 302 to `/`, "Log out" shown | As expected | same | Pass |
| Wrong email and wrong password give the same message | Wrong password for a real user vs an unknown email | Both 200 with "Invalid email or password."; pages identical apart from the echoed email; no "confirm" hint | Byte-identical after replacing the echoed email | `test_wrong_email_and_wrong_password_same_message` | Pass |
| 6th login in a minute → 429 | 6 × `POST /login` with `RATELIMIT_ENABLED=True` | `[200, 200, 200, 200, 200, 429]` | `[200, 200, 200, 200, 200, 429]` | `test_sixth_login_in_a_minute_is_429` | Pass |
| Reset link works once | Request a reset, use the link, use it again | First use 302 and `reset_nonce` cleared; second use 400 "invalid or has expired"; the password from the first use still works | As expected | `test_reset_link_works_once_second_use_fails` | Pass |
| Newer link kills older link | Request two resets, use the first link, then the second | Older link 400; newer link 302 | As expected | `test_newer_reset_link_kills_older_one` | Pass |
| Expired link fails | `RESET_TOKEN_MAX_AGE = -1`, then use the link | 400, password unchanged | As expected | `test_expired_reset_link_fails` | Pass |
| Old session logged out after reset | Browser A logged in (`/account/` → 200); browser B resets the password | `session_version` = 1; A's `/account/` → 302 `/login`; A not logged in | As expected | `test_old_session_logged_out_after_password_reset` | Pass |
| `?next=https://evil.com` goes home | Login with `next` = `https://evil.com`, `//evil.com`, `/\evil.com` | 302 `Location: /` | `/` for all three | `test_external_next_goes_home[...]` | Pass |
| Logout is POST + CSRF only | CSRF enabled; real register, confirm and login using page tokens | `GET /logout` 405; `POST` with no token 400; forged token 400 (still logged in); valid token 302, then logged out | As expected | `test_logout_is_post_and_csrf_only` | Pass |
| Extra role/credit fields ignored on register | `POST /register` with `role=admin`, `credit_balance=1000000`, `confirmed_at`, `session_version=99`, `is_admin=1` | `role=customer`, `credit_balance=0.00`, unconfirmed, `session_version=0` | As expected | `test_extra_role_and_credit_fields_ignored_on_register` | Pass |
| Passwords stored only as `$argon2id$` | Two registrations and one password reset, then raw `SELECT password_hash FROM users` | Every hash starts with `$argon2id$`; no plaintext | 2/2 hashes `$argon2id$` | `test_passwords_stored_only_as_argon2id` | Pass |

The existing unit-level auth tests (`tests/test_auth.py`, `tests/test_auth_recovery.py`,
`tests/test_session_counter.py`, 85 tests) also pass. They cover the same areas with more edge
cases, such as tampered tokens, wrong-purpose tokens, weak passwords and cart sanitising on login.

## Merge review of `app/auth/`

`git log -- app/auth/` shows these commits from other members:

| Commit | Author | Change in `app/auth/` | Effect |
|---|---|---|---|
| `b5cbfa7` (#8) | Sandy | Stores login baseline in the session (`login_ua_hash`, `login_ip`, `login_role`, `login_at`) | No weakening. The keys are cleared on logout (`session.clear()`). |
| `350bffc` (in PR #7) | Sandy | Adds `session["admin_request_timestamps"] = []` at login. Removed the security comments. Also left `routes.py` with duplicated `logout`, `reset_request` and `_user_for_reset_token`, a truncated `reset_password`, and no `clear_request_counter()` call | The broken state was fixed by `b32a343` in the same PR, so `main` never had it |
| `b32a343` (in PR #7) | Sandy | Removes the duplicated functions and restores `clear_request_counter()` after a reset | Behaviour is back to the original. Security comments still missing (issue 2) |
| `b89ced6` (#18) | Sandy | Nothing in `app/auth/` (models and migration only) | n/a |
| `9f8595e`, `f9833cf`, `77e8ca2` | Askar | Nothing in `app/auth/` | n/a |

## Issues found

None of these weakens authentication today. All 14 checks pass.

1. **Duplicate request counter (Sandy, admin).** There are two per-session request counters:
   - `app/auth/session_tracking.py` keeps `session["req_window_start"]` and `session["req_count"]` for every authenticated request.
   - `admin_required` keeps a separate `session["admin_request_timestamps"]` list of up to 30 ISO timestamps for admin requests. It is also initialised in `auth.login`.

   The two can disagree. A password reset clears the `req_*` keys but not the admin list in the session that did the reset (other sessions are invalidated through `session_version`). Every admin request also adds about 1 KB of timestamps to the signed session cookie.

   Suggested fix, for Sandy to agree to: feed the burst check from the existing counter, and remove the extra list and its initialisation in `auth.login`.
2. **Security comments removed from `app/auth/routes.py` (Sandy, `350bffc` and `b32a343`).** These comments explained why the code is written that way:
   - "prevent session fixation"
   - "only reached after the password was correct"
   - "single use"
   - "logs out every existing session for this user"
   - "the URL contains the reset token"
   - "Identical response whether or not the account exists"

   Behaviour did not change. Restoring them is an auth-owner follow-up. The same commit added a UTF-8 BOM at the start of the file, which is harmless.
3. **Admin login redirect loses its target (Sandy, `app/admin/decorators.py`).** `admin_required` sends anonymous users to `/login?next=<request.url>`, which is an absolute URL. `_safe_next` correctly refuses absolute URLs, so after logging in an admin lands on `/` instead of the admin page. This is safe but a usability bug. Using `request.full_path` would fix it.
4. **Weak existing test (auth owner, `tests/test_auth.py::test_logout_requires_csrf`).** It sets `_user_id = "1"` with no session version, so the client is not actually logged in. The test passes only because CSRF is checked before `login_required`. `test_logout_is_post_and_csrf_only` now covers logout with a real logged-in session.
