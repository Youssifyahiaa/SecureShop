# Sandy - Phase 2 Security Verification Evidence

Date: 18 December 2026
Target commit: 43595d2
Database migration: a7d3e5f1b2c4 (head)

## Regression Results

| Test scope | Result |
|---|---|
| Complete project suite | 499 passed |
| Account, admin, audit and risk tests | 108 passed |
| Naive-versus-secure comparisons | 5 passed |
| Failed tests | 0 |

Full-suite duration: 41.35 seconds.
22 warnings relate to the deprecated get_engine() call
in migrations/env.py.

The test counts overlap and must not be added together.

## Customer Account Security

- Populated order-history ownership: PASS.
- Profile update CSRF protection: PASS (HTTP 400).
- Profile XSS escaping regression: PASS.
- Valid profile update and audit recording: PASS.
- Unauthorized account access protection: PASS.

## Administrator Security

- Anonymous administrator access protection: PASS.
- Customer administrator access protection: PASS.
- Authorized role change and restoration: PASS.
- Role change CSRF protection: PASS.
- Administrator search XSS regression: PASS.
- Audit history access protection: PASS.

## Audit Logging

Profile updates and administrator role changes generated
the expected audit events. The isolated transaction
comparison verified that the secure audit service does
not commit unrelated pending changes.

## Session Risk

- First 30 administrator requests allowed.
- Burst-only automated scenario: HTTP 403, score 30.
- Combined burst and role inconsistency: HTTP 403, score 80.
- Expected risk signals recorded in audit events.

## Naive Comparisons

Existing isolated pytest comparisons were revalidated:
- Account IDOR.
- Administrator access control.
- Audit transaction isolation.

Result: 5 passed in 0.32 seconds.

## Remaining Work

- Merge pending fix branch at commit fd506b7.
- Repeat final regression on the final integrated revision.
- Coordinate formal Red Team assessment with Saif.
- Finalize the Security Design Report and Coverage Matrix.

These results represent individual local verification,
not completion of the independent Red Team assessment.
