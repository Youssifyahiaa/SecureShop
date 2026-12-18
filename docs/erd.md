# SecureShop database ERD

This diagram is built from the SQLAlchemy models in `app/models/`. It was checked against a fresh
`flask --app app db upgrade` database: Alembic `compare_metadata` reports no difference between the
models and the migrated schema. It lists only what is in the code.

The diagram has 9 tables (plus Alembic's own `alembic_version`) and one read-only SQL view,
`purchases`, which stores no data (see [below](#purchases-view-migration-a7d3e5f1b2c4)). All money columns are
`Numeric(10, 2)` and are read as Python `Decimal`. No foreign key declares `ondelete`, so every one
uses the default `NO ACTION`. SQLite foreign keys are switched on for every connection (`PRAGMA
foreign_keys=ON` in `app/extensions.py`), so you cannot delete a row while another row still
references it.

Markers: **PK** primary key, **FK** foreign key, **UK** unique (constraint or unique index).

```mermaid
erDiagram
    users ||--o{ orders : "places"
    users ||--o{ credit_ledger : "balance history (user_id)"
    users |o--o{ credit_ledger : "admin adjustment by (created_by_id)"
    orders |o--o{ credit_ledger : "paid with (order_id)"
    orders ||--o{ order_items : "contains"
    products ||--o{ order_items : "priced in"
    coupons ||--o{ coupon_redemptions : "redeemed as"
    users ||--o{ coupon_redemptions : "redeems"
    orders ||--o| coupon_redemptions : "at most one coupon"
    coupons ||--o| newsletter_subscribers : "issued to"
    users |o--o{ audit_logs : "subject (user_id)"
    users |o--o{ audit_logs : "actor (actor_id)"
    order_items ||..|| purchases : "VIEW: one row per order item"
    orders ||..o{ purchases : "VIEW: user_id, created_at"

    users {
        int id PK
        string name
        string email UK "indexed"
        string password_hash "Argon2id encoded"
        datetime confirmed_at "NULL = unconfirmed"
        string role "customer | admin (app-enforced)"
        decimal credit_balance "Numeric(10,2), CHECK >= 0"
        datetime created_at
        datetime updated_at
        int session_version "server_default 0"
        string reset_nonce "NULL = no valid reset link"
    }

    products {
        int id PK
        string sku UK "indexed"
        string name
        text description
        decimal price "Numeric(10,2), CHECK >= 0"
        int stock "CHECK >= 0"
        string image_url
        bool active
        datetime created_at
    }

    orders {
        int id PK
        int user_id FK "indexed"
        string status
        decimal subtotal "CHECK >= 0"
        decimal discount "CHECK >= 0 and <= subtotal"
        decimal total "CHECK >= 0"
        datetime created_at
        string idempotency_key UK
    }

    order_items {
        int id PK
        int order_id FK "indexed"
        int product_id FK
        int quantity "CHECK > 0"
        decimal unit_price_snapshot "CHECK >= 0"
    }

    credit_ledger {
        int id PK
        int user_id FK "indexed"
        int order_id FK "nullable"
        decimal change "negative = debit"
        decimal balance_after "CHECK >= 0"
        string reason
        int created_by_id FK "nullable"
        datetime created_at
    }

    coupons {
        int id PK
        string code UK "indexed, CHECK not blank"
        string assigned_email "indexed, nullable"
        string kind "CHECK percent | fixed"
        decimal amount "CHECK by kind"
        datetime expires_at "timezone=True"
        bool active
        int max_uses "NULL or > 0"
        int per_user_limit "NULL or > 0"
        int used_count "CHECK >= 0 and <= max_uses"
    }

    newsletter_subscribers {
        int id PK
        string email UK "indexed, CHECK not blank"
        datetime subscribed_at "timezone=True"
        int coupon_id FK,UK
        string coupon_email_status "CHECK in 4 values"
        int coupon_email_attempts "CHECK >= 0"
    }

    coupon_redemptions {
        int id PK
        int coupon_id FK "indexed"
        int user_id FK "indexed"
        int order_id FK,UK
    }

    audit_logs {
        int id PK
        datetime created_at "indexed"
        string event_type "indexed"
        int user_id FK "nullable"
        int actor_id FK "nullable"
        string ip_address
        text details "JSON, max 2048 bytes (app)"
    }

    purchases {
        int order_item_id "order_items.id"
        int user_id "orders.user_id"
        int product_id "order_items.product_id"
        int quantity "order_items.quantity"
        decimal unit_price_snapshot "order_items.unit_price_snapshot"
        int order_id "order_items.order_id"
        datetime purchased_at "orders.created_at"
    }
```

`purchases` is drawn with dotted lines because it is a SQL VIEW, not a table: it has no keys or
constraints of its own and every row is computed from `order_items JOIN orders` at query time.

Two links are made by matching email, not by a foreign key: `coupons.assigned_email` and
`newsletter_subscribers.email`. A newsletter subscriber does not need to be a registered user.

## Tables

### `users` (`app/models/user.py`)

| | |
|---|---|
| Owner | Youssef (auth) |
| Purpose | Accounts for customers and admins. Holds the store-credit balance and the session and reset state used by auth. |
| Key constraints | PK `id`. Unique index `ix_users_email`. `ck_users_credit_balance_nonneg` (`credit_balance >= 0`). `password_hash` is only ever written by `set_password` (Argon2id). `role` has no CHECK; the admin role-change route accepts only `customer` and `admin`. |

### `products` (`app/models/product.py`)

| | |
|---|---|
| Owner | Mark (catalog, cart) |
| Purpose | Catalog items. The price and stock in this table are the only source checkout trusts. |
| Key constraints | PK `id`. Unique index `ix_products_sku`. `ck_products_price_nonneg` (`price >= 0`), `ck_products_stock_nonneg` (`stock >= 0`). |

### `orders` (`app/models/order.py`)

| | |
|---|---|
| Owner | Youssef (model, migration `0f270982d8f6`), Askar (checkout creates the rows) |
| Purpose | One paid checkout. The totals are computed on the server. |
| Key constraints | PK `id`. FK `user_id → users.id` (indexed). `uq_orders_idempotency_key`. CHECKs: `subtotal >= 0`, `discount >= 0`, `total >= 0`, `discount <= subtotal`. |

### `order_items` (`app/models/order.py`)

| | |
|---|---|
| Owner | Youssef (model, migration `25afbcaf1520`), Askar (checkout creates the rows) |
| Purpose | One line of an order. `unit_price_snapshot` is the database price at checkout time. |
| Key constraints | PK `id`. FK `order_id → orders.id` (indexed), FK `product_id → products.id`. `ck_order_items_quantity_pos` (`quantity > 0`), `ck_order_items_unit_price_nonneg`. ORM cascade `all, delete-orphan` from `Order.items`. |

### `credit_ledger` (`app/models/order.py`)

| | |
|---|---|
| Owner | Youssef (model), Askar (checkout debits) |
| Purpose | Append-only history of every store-credit change. `change < 0` is a debit. |
| Key constraints | PK `id`. FK `user_id → users.id` (indexed), FK `order_id → orders.id` (nullable), FK `created_by_id → users.id` (nullable). `ck_credit_ledger_balance_after_nonneg`. |

### `coupons` (`app/models/promotion.py`)

| | |
|---|---|
| Owner | Ali (promotions) |
| Purpose | Discount codes, either percent or fixed, with expiry and usage limits. |
| Key constraints | PK `id`. Unique index `ix_coupons_code`; index `ix_coupons_assigned_email`. CHECKs: `ck_coupons_code_not_blank`, `ck_coupons_kind` (`percent`/`fixed`), `ck_coupons_amount` (percent: `0 < amount <= 100`; fixed: `amount >= 0`), `ck_coupons_used_count` (`>= 0`), `ck_coupons_max_uses` and `ck_coupons_per_user_limit` (NULL or `> 0`), `ck_coupons_usage_cap` (`used_count <= max_uses`). |

### `newsletter_subscribers` (`app/models/promotion.py`)

| | |
|---|---|
| Owner | Ali (promotions) |
| Purpose | Newsletter sign-ups. Each one is tied to the welcome coupon issued for it. |
| Key constraints | PK `id`. Unique index `ix_newsletter_subscribers_email`. FK `coupon_id → coupons.id`, unique (one coupon per subscriber). CHECKs: `ck_newsletter_email_not_blank`, `ck_newsletter_coupon_email_status` (`pending`, `smtp_accepted`, `dev_saved`, `failed`), `ck_newsletter_coupon_email_attempts` (`>= 0`). |

### `coupon_redemptions` (`app/models/promotion.py`)

| | |
|---|---|
| Owner | Ali (promotions); rows written during checkout (Askar) |
| Purpose | Records that a coupon was used on an order. The per-user limit is counted from these rows. |
| Key constraints | PK `id`. FK `coupon_id → coupons.id` (indexed), FK `user_id → users.id` (indexed), FK `order_id → orders.id`. `uq_coupon_redemptions_order_id` (at most one coupon per order). |

### `audit_logs` (`app/models/audit_log.py`)

| | |
|---|---|
| Owner | Sandy (admin, account) |
| Purpose | Security audit trail: role changes, profile updates and admin session-risk decisions. Written in its own transaction by `app/admin/audit.py`. |
| Key constraints | PK `id`. FK `user_id → users.id` (nullable, the subject), FK `actor_id → users.id` (nullable, who did it). Indexes `ix_audit_logs_created_at`, `ix_audit_logs_event_type`. No CHECK constraints. The 2048-byte limit on `details` and the redaction of sensitive keys are done in application code. |

### `purchases` (VIEW, migration `a7d3e5f1b2c4`)

| | |
|---|---|
| Owner | Youssef (DB / schema) |
| Purpose | Read-only "user X bought product Y" view for demos and checking the shared demo database: `SELECT * FROM purchases`. |
| Definition | `SELECT order_items.id AS order_item_id, orders.user_id, order_items.product_id, order_items.quantity, order_items.unit_price_snapshot, order_items.order_id, orders.created_at AS purchased_at FROM order_items JOIN orders ON orders.id = order_items.order_id` |
| Key constraints | None: it is a view, so it holds no rows and cannot drift from `order_items` and `orders`. Not mapped by any model; SQLite autogenerate ignores views, so `flask --app app db check` stays clean. The app never writes to it. Downgrade drops it. |

## Known limitations and design decisions

Some rules are enforced by the application rather than by the database. Each one below was a
deliberate choice; any of them could become a DB constraint in a future migration.

- **`users.role` has no DB CHECK constraint.** Allowed roles are enforced by the application: new
  accounts are always created as `customer`, and only the admin routes can change a role.
- **`orders.status` values and `total = subtotal - discount` are not checked by the database.**
  The checkout service computes the amounts and sets the status, and it is the only code that
  writes orders.
- **No `ondelete` cascades, on purpose.** Orders, credit ledger rows and audit log rows are
  financial and accountability records. They must never be deleted together with a user, so the
  schema does not cascade a user delete into them.
- **Missing indexes on `order_items.product_id`, `credit_ledger.order_id`, `audit_logs.user_id`
  and `audit_logs.actor_id`.** This is a performance note only, not a correctness or security
  issue; the tables are small at this scale.

## Migration chain

`4638f54b556b` users → `0f270982d8f6` orders, credit_ledger → `813a0be90467` users.session_version,
reset_nonce → `dee020207753` products → `25afbcaf1520` order_items → `92ecec16cbbf` coupons,
newsletter_subscribers, coupon_redemptions → `4ca663e1d523` audit_logs → `45f42c07a68f` corrective
(creates a missing table only; no-op on a fresh database) → `c91095437c53` normalized coupon codes,
fixed coupons > 0 → `a7d3e5f1b2c4` `purchases` view. One head. `tests/test_migrations.py`
runs the full chain on a new SQLite file.
