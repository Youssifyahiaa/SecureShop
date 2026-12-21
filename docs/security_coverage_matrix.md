# SecureShop — Security Coverage Matrix

**Phase 2 working draft — 21 December 2026**
**Team:** Sandy (account/admin, security coordination), Ali (promotions), Mark (catalogue/cart), Youssef (authentication/integration), Askar (checkout/orders), Saif (Red Team testing/reporting).

**Frozen target:** 0a3a28a. Integration owner reported 509 passed, zero warnings and 17/17 smoke checks. Independent assessment and remediation remain in progress.

This matrix tracks the CET431 project requirement to identify an attack, its root cause, the in-application defense, its location, and evidence **for every course security topic**. It does not claim that a passing test suite proves every topic is secure.

## How to read this file

- **Tested:** A specific defensive test exists and has passed locally; further manual attack evidence may still be required.
- **Partial:** Some defenses exist, but relevant features, adversarial tests, or integration are unfinished.
- **Documented:** Security reasoning exists; no complete executable defense is claimed.
- **Pending:** Work has not been demonstrated in the application.
- **Scope decision:** The topic is taught, but applying it to SecureShop needs an instructor-approved approach. Do not treat it as exempt without approval.
- **Evidence pending:** A test file or mitigation is known, but no saved naive-versus-secure attack transcript has been verified.

Where a filename is listed below, it is a **location to inspect**, not proof of complete protection. Update each row after the relevant team member tests it.

## A. Course-topic matrix

| ID | Course topic | SecureShop attack scenario and root cause | Defense and code/document location | Evidence, owner, status |
|---|---|---|---|---|
| C01 | CIA objectives | Exposure of customer data; unauthorized price/order changes; service disruption. Root causes: excessive access, trusting requests, unavailable services. | Confidentiality: login/authorization; integrity: database checks and server-side prices; availability: request limits. See `security_requirements.md` §2 and `asset_inventory.md`. | Sandy + all; **Documented / Partial**. Test each concrete threat under its own row. |
| C02 | Authentication, authorization, accountability | Fake identity, customer opening `/admin/`, or an action with no trace. Root causes: weak login, missing role check, missing events. | `app/auth/routes.py`, `app/admin/decorators.py`, `app/admin/audit.py`, `app/models/audit_log.py`. | `tests/test_auth.py`, `tests/test_admin.py`, `tests/test_audit.py`, `tests/test_admin_risk_integration.py`; Youssef/Sandy; **Partial** (cross-feature event coverage pending). |
| C03 | STRIDE and DREAD | Threats may be missed or poorly prioritized when assets, entry points and actors are not identified. | `threat_model.md`, `asset_inventory.md`, `attack_surface_inventory.md`, `data_flow_diagram.md`. | Sandy; **Documented**, review that each STRIDE category and DREAD priority has concrete entries. |
| C04 | OWASP security risks | Injection, authorization bypass, cryptographic failures and insecure design across different routes. Root cause: examining only the happy path. | Requirements in `security_requirements.md`; use C05–C10, C17–C18 and feature rows below for explicit controls. | Sandy + all; **Partial**. Cross-feature OWASP mapping and negative tests are pending. |
| C05 | SQL injection and other injection | A crafted name, search term, coupon, or order parameter changes a query. Root cause: building commands or SQL from raw input. | Parameterized ORM queries, e.g. `app/admin/routes.py`; other feature queries must be reviewed when merged. | **Partial.** Catalogue, administrator search and promotion input-validation evidence exists. See tests/test_catalog.py, tests/test_security_promotions.py and A-SEC-01. Other query contexts remain subject to verification. Mark reports completed naive-versus-secure SQL injection and literal search matching comparisons on 20 December, with secure catalogue regressions rerun on frozen target 0a3a28a. |
| C06 | Cross-site scripting (XSS) | An attacker enters markup in names, product data, or comments and it executes in another browser. Root cause: unsafe HTML/JS output. | Jinja templates under `app/templates/`; escape output and avoid marking untrusted content `safe`. | **Partial.** Profile, administrator search, catalogue, cart and promotion escaping regressions recorded. See A-SEC-02 and merged PR #33. Remaining display contexts require evidence. Mark reports completed cart output-escaping comparison evidence and frozen-target regression verification. |
| C07 | Broken access control and IDOR | A customer requests another user's profile/order or an admin URL. Root cause: trusting URL IDs instead of ownership/roles. | `app/admin/decorators.py`, `app/account/routes.py`; checkout/order ownership checks still need end-to-end verification. | **Partial.** Customer account ownership, administrator authorization and cart isolation have documented regression evidence. Broader order and cross-feature authorization remain under review. Mark reports additional cart integrity comparisons and browser verification. |
| C08 | Security misconfiguration | Debug traces, exposed development secrets, unsafe cookies, or missing DB protections. Root cause: insecure defaults/deployment. | `app/config.py`, `app/errors.py`, `app/extensions.py`, `.env.example`, `.gitignore`. | **Partial.** Local configuration controls reviewed. RT-S02/03 remediation merged in PR #38 and independently verified on bf756b4 (20/20 targeted tests passed). Production deployment safeguards require separate verification. |
| C09 | Cryptographic failures | Password or recovery token disclosure, insecure hashing, reused/expired reset links. Root cause: weak storage/signing/key handling. | `app/models/user.py` (Argon2id), `app/auth/tokens.py`, `app/config.py`; secrets must remain outside Git. | `tests/test_auth.py`, `tests/test_auth_recovery.py`; Youssef; **Partial** until token and secrets evidence is collected. |
| C10 | Session security | Session fixation, session reuse after reset, browser/IP changes, role changes and request bursts. Root cause: unbound or suspicious sessions. | `app/auth/routes.py`, `app/extensions.py`, `app/admin/session_risk.py`, `app/admin/risk_policy.py`, `app/admin/decorators.py`. | **Partial.** Login baselines, session version validation and integrated administrator risk/request tracking are implemented and tested in named scopes. PR #27 merged. RT-S01 and RT-S08 passed; RT-S12 timeout policy implemented and independently verified (5/5 tests passed). MFA/passkeys remain pending. |

| C11 | Password, PIN and security-question attacks | Guessing/reusing passwords, weak resets, or bypassing knowledge factors. Root cause: weak password policy or recovery. | `app/auth/forms.py`, `app/auth/routes.py`, `app/auth/common_passwords.txt`; the site currently does not use PINs/security questions. | `tests/test_auth.py`, `tests/test_auth_recovery.py`; Youssef; **Partial**, PIN/question demonstration needs scope decision. |
| C12 | Possession authentication and smart cards | A stolen password grants privileged access without a second factor. Root cause: password-only administration. | Planned administrator TOTP in auth; no smart-card integration is claimed. | Youssef/Sandy; **Pending / Scope decision** on smart-card demonstration. |
| C13 | Physiological and behavioral biometrics | Impersonation or spoofing of a biometric authentication factor. Root cause: trusting an unverified factor. | No biometric collection or verification is implemented in SecureShop. | Sandy/Youssef; **Scope decision**. Do not claim a biometric defense without a demonstrable implementation or instructor-approved substitute. |
| C14 | Location- and time-based authentication | Login from a changed location/time without a risk check. Root cause: ignoring context or treating IP as authoritative location. | Login IP and UTC login time are planned session baselines; this is **not** geographic authentication. | Youssef/Sandy; **Pending / Scope decision**. Verify whether a demo is required. |
| C15 | OTP and multi-factor authentication | Password compromise reaches administrator actions. Root cause: no step-up factor. | Risk policy currently denies medium/high-risk admin access until MFA exists; admin TOTP is planned in auth. | `tests/test_admin_risk_policy.py`, `tests/test_admin_risk_integration.py` prove denial, **not OTP**; Youssef/Sandy; **Pending MFA**. |
| C16 | Passkeys and authentication recovery | Phishing and unsafe password reset. Root cause: phishable factors or replayable links. | Reset-request/reset-password routes and nonce/version checks exist; passkeys are planned, not implemented. | `tests/test_auth_recovery.py`; Youssef; **Partial** (recovery), **Pending** (passkeys). |
| C17 | Availability/resource exhaustion | Flooding login/reset/search, or submitting oversized bodies. Root cause: unbounded requests/work. | `app/extensions.py` limiter, auth route limits, `app/config.py` request-size cap. Extend protection to new routes when merged. | **Partial.** Authentication and promotion rate-limiting evidence recorded. Search and cart rate limits remain documented limitations. In-memory storage is development-only. Catalogue search length, cart quantity and cart entry restrictions have regression coverage. |
| C18 | Secure configuration/dependency management | Leaked keys, outdated packages, insecure defaults. Root cause: unmanaged configuration/dependencies. | `.env.example`, `.gitignore`, `app/config.py`, dependency lock/requirements files (verify versions and audit). | Sandy + all; **Partial — dependency review completed.** RT-S21: pip-audit 2.10.1 reported no known vulnerabilities across 35 pinned dependencies on frozen target 0a3a28a. RT-S22: pip check reported no broken requirements. Evidence: docs/evidence/sandy_dependency_audit.txt and docs/evidence/sandy_dependency_compatibility.txt. RT-S21 accepted by Blue Team; production dependency hashes documented. RT-S20 development mail safeguards independently verified (6/6 tests passed). Wider production review remains pending. |

## B. All required website features and their attack surfaces

This table prevents the team from testing one vulnerability only in a single feature. For every new route or form, revisit the relevant C01–C18 rows.

| Feature | Owner | Inputs/actions to attack | Current status and evidence |
|---|---|---|---|
| F1 Registration/login | Youssef | Registration, confirmation, login, logout, reset forms, signed links, redirects | **Implemented and tested in named scopes.** Authentication regression, final integration smoke tests and Sandy RT-S01/05/08 recorded. |
| F2 Product catalogue | Mark | Search/filter query, product IDs, prices/images, public listing/detail | **Implemented and tested in reported scope.** Catalogue/search, product validation and escaping regressions recorded. PRs #29 and #31 merged; remaining visual and usability evidence pending. Mark reports completed search-security and product-integrity comparisons on 20 December and frozen-target regression verification. Additional browser, Burp and mobile evidence remains pending. |
| F3 Cart | Mark | Add/remove/update quantity, forged product IDs/quantities, session cart | **Implemented and tested in reported scope.** Quantity, stock, price and cart isolation controls have regression coverage. PRs #32 and #33 merged; wider verification pending. Mark reports completed price-integrity, output-escaping and CSRF comparisons. Mark reports browser evidence for price integrity, quantity validation and cart-update CSRF protection on 21 December (21:47-21:58 Cairo). Mark reports 78 selected tests passed on 0a3a28a; the integration owner reports 509 full-suite tests passed. Remaining browser, Burp and mobile evidence pending. |
| F4 Newsletter/coupons | Ali | Email signup, coupon code, discount constraints, recipient binding | **Implemented and tested in reported scope.** Double opt-in, personal coupons, recipient binding, server-side discounts and atomic redemption. Evidence: A-SEC-01 to A-SEC-03, 69 promotion tests, 5 comparison tests, 15/15 earlier manual checks and 10/10 frozen-target cases reported blocked by Ali. New evidence PR awaiting merge confirmation. |
| F5 Checkout/orders | Askar | Subtotal, discount, order IDs, credit balance, repeat checkout | **Implemented; security coverage remains partial.** Owner smoke verifies normal checkout, order history, credit ledger and stock updates. Independent broader transaction review remains under Saif. |
| F6 Customer account | Sandy | Profile update, viewing own orders, authenticated session | **Implemented and tested in named scope.** Profile management, separate populated order histories, input validation, audit and CSRF evidence recorded in PR #28. |
| F7 Admin panel | Sandy (users), product owner pending confirmation, Askar (coupons) | Users, roles, audit history, product/coupon administration | **Partial.** User management, audit and session-risk controls tested. Product and coupon administration are absent from the frozen route inventory. Ali finding PR-09 tracks the coupon administration gap. Product administration ownership awaits Youssef's confirmation. |
| F8 Usability | Mark + team | Navigation, form feedback, mobile layout, accessible errors | **Partial.** Navigation improvements merged in PR #29. Final mobile and desktop walkthroughs remain pending. |

## C. General requirement cross-reference

| Requirement | Main course topics | Primary evidence or gap |
|---|---|---|
| SR-01 Authentication | C02, C09, C11, C15, C16 | Youssef auth tests; MFA/passkeys pending. |
| SR-02 Authorization | C02, C07 | Admin and account tests; order ownership pending. |
| SR-03 Access control | C02, C07, C10 | Admin gate and risk tests; all new routes must be reviewed. |
| SR-04 Input validation | C05, C11, C17 | Promotion input validation tested in reported scopes (A-SEC-01, ST-07, ST-11). Other feature contexts remain partially verified. Catalogue search length is capped at 100 characters. Cart quantity validation is covered by test_add_rejects_bad_quantities and test_update_rejects_bad_quantities in tests/test_cart.py. |
| SR-05 Output security | C06, C08 | Promotion output escaping tested in reported scopes (A-SEC-02, ST-06). Catalogue, cart, account and admin regression evidence exists. Wider output contexts remain partial. |
| SR-06 CSRF | C04, C08 | Promotion form protections tested (ST-12). Authentication, account, admin and cart regression evidence exists. Full cross-feature verification remains partial. |
| SR-07 Database security | C05, C07, C09 | ORM, foreign keys, constraints; migrations and transaction tests. Product database integrity includes non-negative price and stock CHECK constraints (ck_products_price_nonneg, ck_products_stock_nonneg) and unique SKU enforcement. Evidence: tests/test_product_integrity.py, merged PR #31. |
| SR-08 Session security | C10, C14, C15 | Session baseline, risk tracking and session-version controls implemented. PR #27 merged. RT-S01/08 passed in named scopes; RT-S12 remediation independently verified on bf756b4; RT-S16 covered by the related verification. |
| SR-09 Security logging | C02, C10 | Audit model/service/UI tests; security-event coverage pending. |
| SR-10 Secrets/configuration | C08, C09, C18 | Environment-only secrets, startup safeguards and local configuration reviewed. RT-S02/03/20 remediation independently verified on bf756b4. Wider deployment audit remains pending. |
| SR-11 Safe error handling | C06, C08, C17 | `app/errors.py`; attack-response evidence pending. |
| SR-12 Business logic integrity | C04, C07, C17 | Coupon integrity controls tested on frozen target in Ali's reported scope (A-SEC-03). Broader checkout consistency remains under Saif's review. Cart integrity uses database-authoritative prices, stock checks, quantity cap 99, entry cap 50 and session storage limited to product identifiers and quantities. Evidence: tests/test_cart.py. RT-S11 regression coverage merged in PR #37 and independently verified by Sandy (6/6 passed). |

## D. Evidence required for every applicable attack

For **each course row that applies to a SecureShop feature**, record the following. A passing unit test alone is not a substitute for the course's required naive-versus-secure comparison.

1. **Attack goal and root cause:** one or two sentences.
2. **Naive demonstration:** in a disposable, isolated version owned by the team, show the failure safely. Never deliberately weaken the shared `main` branch.
3. **Defended demonstration:** identify the same input/request against the defended SecureShop route and show the safe response.
4. **Exact reproduction steps:** HTTP method/path, sanitized inputs, account role, expected and observed result. Never include real passwords, cookies, email tokens, payment data or private personal information.
5. **Code and tests:** filename and test function name; include a screenshot or a sanitized test run where useful.
6. **Result:** `PASS`, `FAIL`, `PARTIAL`, or `SCOPE DECISION`, with date and responsible team member.

Suggested evidence index: `docs/attack_evidence_index.md`. Link screenshots or sanitized logs from the index, and keep a reference to any separate Red Team report.

## E. Outstanding Phase 1 coordination

- **Youssef:** Review and coordinate the login-baseline changes now present in `app/auth/routes.py` and tested in `tests/test_auth.py`. Integrate a bounded server-side request-burst tracker and pass its timestamps to session-risk assessment. Verify interaction with Flask-Login session protection.
- **Mark:** Finish catalogue/cart routes, secure server-side prices and stock checks, and product migration; provide negative test names.
- **Ali:** Finish newsletter/coupon issuance, assigned-email checks, atomic redemption contract, migration and adversarial tests.
- **Sandy:** Finish this matrix's evidence pointers, review administrator risk events, demonstrate read-only user/audit pages, and prepare Phase 1 security design summary.
- **Team:** Complete a working site integration, verify migrations in the agreed order (**Mark → Ali → Sandy → Youssef's later OrderItem**), and run the full suite after each merge.
- **Instructor:** Confirm the four-person team arrangement against the project description's six-person requirement; resolve scope for smart cards, biometrics and location/time authentication if those topics need demonstrations.

## F. Phase 1 versus Phase 2

**Phase 1 (Week 9):** requirements/design, threat model, first working website and defenses for topics taught so far. This matrix should show honest current coverage and remaining work.

**Phase 2 (Week 14):** full website, complete Security Coverage Matrix, Security Design Report, Attack Evidence Report, Red Team Penetration Test Report, and live demonstration.

**Update rule:** do not change any item to **Tested** until its named defensive test passes and its relevant feature actually runs. Do not mark an unbuilt factor (TOTP, passkey, smart card, biometric) as implemented because the idea is documented.


## Remediation verification update

Sandy independently verified the Blue Team remediation on bf756b4:
37 targeted regression tests passed in 3.84 seconds and the full
integrated suite reported 546 passed.

Evidence: docs/evidence/sandy_remediation_verification.md

These results supersede the earlier pending remediation statuses
for RT-S02, RT-S03, RT-S11, RT-S12 and RT-S20.
