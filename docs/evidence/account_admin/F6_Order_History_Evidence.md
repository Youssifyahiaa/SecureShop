# F6 - Customer Order History Verification

Tester: Sandy
Date: 18 December 2026
Target commit: 43595d2
Database migration: a7d3e5f1b2c4 (head)

## Results

| Customer | Order | Total | Status |
|---|---|---|---|
| sandy@example.com | #1 | 649.00 | Paid |
| mark@example.com | #2 | 299.98 | Paid |

Each customer could only see their own order history.

Database verification confirmed:
- Order #1 belongs to Sandy.
- Order #2 belongs to Mark.

The existing automated order ownership test also passed:
test_customer_only_sees_own_orders

Result: PASS for tested order-history ownership scenarios.

No separate order-detail endpoint was registered on this
revision. Wider checkout authorization requires separate verification.
