"""Add the read-only purchases view (who bought what)

Revision ID: a7d3e5f1b2c4
Revises: c91095437c53
Create Date: 2026-12-18 12:00:00

Owner: Youssef

purchases is a SQL VIEW over order_items JOIN orders, so the demo data reads as
"user X bought product Y":

    SELECT * FROM purchases;
    -- order_item_id | user_id | product_id | quantity | unit_price_snapshot | order_id | purchased_at

It stores nothing: no new table and no copied rows. Every row comes from the
existing order_items and orders tables at query time, so it can never drift from
them. The models do not map it, and SQLite autogenerate ignores views, so
`flask db check` keeps reporting no changes.
"""
from alembic import op


# revision identifiers, used by Alembic.
revision = "a7d3e5f1b2c4"
down_revision = "c91095437c53"
branch_labels = None
depends_on = None


CREATE_PURCHASES_VIEW = """
CREATE VIEW purchases AS
SELECT
    order_items.id                  AS order_item_id,
    orders.user_id                  AS user_id,
    order_items.product_id          AS product_id,
    order_items.quantity            AS quantity,
    order_items.unit_price_snapshot AS unit_price_snapshot,
    order_items.order_id            AS order_id,
    orders.created_at               AS purchased_at
FROM order_items
JOIN orders ON orders.id = order_items.order_id
"""


def upgrade():
    op.execute(CREATE_PURCHASES_VIEW)


def downgrade():
    op.execute("DROP VIEW IF EXISTS purchases")
