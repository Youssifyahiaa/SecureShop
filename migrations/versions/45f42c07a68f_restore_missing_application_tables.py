"""restore missing application tables

Revision ID: 45f42c07a68f
Revises: 4ca663e1d523
Create Date: 2026-12-16 16:07:24.253500

Corrective migration. Earlier revisions already create these five tables:

    products                      -> dee020207753
    order_items                   -> 25afbcaf1520
    coupons, newsletter_subscribers,
    coupon_redemptions            -> 92ecec16cbbf

On a database that ran those revisions normally (including every fresh
database), the tables already exist and this migration must do nothing.
It only creates a table on a database that is stamped past those revisions
but is missing the table. Each table is therefore created only if
``inspector.has_table()`` says it is absent. A table that exists but lacks
columns is reported, never altered: guessing how to repair it could lose data.
"""
import logging

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '45f42c07a68f'
down_revision = '4ca663e1d523'
branch_labels = None
depends_on = None

logger = logging.getLogger('alembic.runtime.migration')


def _coupons():
    return [
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('code', sa.String(length=64), nullable=False),
        sa.Column('assigned_email', sa.String(length=255), nullable=True),
        sa.Column('kind', sa.String(length=10), nullable=False),
        sa.Column('amount', sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('active', sa.Boolean(), nullable=False),
        sa.Column('max_uses', sa.Integer(), nullable=True),
        sa.Column('per_user_limit', sa.Integer(), nullable=True),
        sa.Column('used_count', sa.Integer(), nullable=False),
        sa.CheckConstraint("(kind = 'percent' AND amount > 0 AND amount <= 100) OR (kind = 'fixed' AND amount >= 0)", name='ck_coupons_amount'),
        sa.CheckConstraint("kind IN ('percent', 'fixed')", name='ck_coupons_kind'),
        sa.CheckConstraint('length(trim(code)) > 0', name='ck_coupons_code_not_blank'),
        sa.CheckConstraint('max_uses IS NULL OR max_uses > 0', name='ck_coupons_max_uses'),
        sa.CheckConstraint('max_uses IS NULL OR used_count <= max_uses', name='ck_coupons_usage_cap'),
        sa.CheckConstraint('per_user_limit IS NULL OR per_user_limit > 0', name='ck_coupons_per_user_limit'),
        sa.CheckConstraint('used_count >= 0', name='ck_coupons_used_count'),
        sa.PrimaryKeyConstraint('id'),
    ], [
        ('ix_coupons_assigned_email', ['assigned_email'], False),
        ('ix_coupons_code', ['code'], True),
    ]


def _products():
    return [
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('sku', sa.String(length=64), nullable=False),
        sa.Column('name', sa.String(length=200), nullable=False),
        sa.Column('description', sa.Text(), nullable=False),
        sa.Column('price', sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column('stock', sa.Integer(), nullable=False),
        sa.Column('image_url', sa.String(length=500), nullable=True),
        sa.Column('active', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.CheckConstraint('price >= 0', name='ck_products_price_nonneg'),
        sa.CheckConstraint('stock >= 0', name='ck_products_stock_nonneg'),
        sa.PrimaryKeyConstraint('id'),
    ], [
        ('ix_products_sku', ['sku'], True),
    ]


def _newsletter_subscribers():
    return [
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('email', sa.String(length=255), nullable=False),
        sa.Column('subscribed_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('coupon_id', sa.Integer(), nullable=False),
        sa.Column('coupon_email_status', sa.String(length=20), server_default='pending', nullable=False),
        sa.Column('coupon_email_attempts', sa.Integer(), server_default='0', nullable=False),
        sa.CheckConstraint('length(trim(email)) > 0', name='ck_newsletter_email_not_blank'),
        sa.CheckConstraint("coupon_email_status IN ('pending', 'smtp_accepted', 'dev_saved', 'failed')", name='ck_newsletter_coupon_email_status'),
        sa.CheckConstraint('coupon_email_attempts >= 0', name='ck_newsletter_coupon_email_attempts'),
        sa.ForeignKeyConstraint(['coupon_id'], ['coupons.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('coupon_id'),
    ], [
        ('ix_newsletter_subscribers_email', ['email'], True),
    ]


def _coupon_redemptions():
    return [
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('coupon_id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('order_id', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['coupon_id'], ['coupons.id']),
        sa.ForeignKeyConstraint(['order_id'], ['orders.id']),
        sa.ForeignKeyConstraint(['user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('order_id', name='uq_coupon_redemptions_order_id'),
    ], [
        ('ix_coupon_redemptions_coupon_id', ['coupon_id'], False),
        ('ix_coupon_redemptions_user_id', ['user_id'], False),
    ]


def _order_items():
    return [
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('order_id', sa.Integer(), nullable=False),
        sa.Column('product_id', sa.Integer(), nullable=False),
        sa.Column('quantity', sa.Integer(), nullable=False),
        sa.Column('unit_price_snapshot', sa.Numeric(precision=10, scale=2), nullable=False),
        sa.CheckConstraint('quantity > 0', name='ck_order_items_quantity_pos'),
        sa.CheckConstraint('unit_price_snapshot >= 0', name='ck_order_items_unit_price_nonneg'),
        sa.ForeignKeyConstraint(['order_id'], ['orders.id']),
        sa.ForeignKeyConstraint(['product_id'], ['products.id']),
        sa.PrimaryKeyConstraint('id'),
    ], [
        ('ix_order_items_order_id', ['order_id'], False),
    ]


# Parents before children, so foreign-key targets exist first.
TABLES = (
    ('coupons', _coupons),
    ('products', _products),
    ('newsletter_subscribers', _newsletter_subscribers),
    ('coupon_redemptions', _coupon_redemptions),
    ('order_items', _order_items),
)


def upgrade():
    inspector = sa.inspect(op.get_bind())
    problems = []

    for name, spec in TABLES:
        elements, indexes = spec()

        if inspector.has_table(name):
            expected = {e.name for e in elements if isinstance(e, sa.Column)}
            present = {c['name'] for c in inspector.get_columns(name)}
            missing = sorted(expected - present)
            if missing:
                problems.append(f"{name}: missing column(s) {', '.join(missing)}")
            else:
                logger.info("Table %s already exists; leaving it unchanged.", name)
            continue

        logger.info("Table %s is missing; creating it.", name)
        op.create_table(name, *elements)
        with op.batch_alter_table(name, schema=None) as batch_op:
            for index_name, columns, unique in indexes:
                batch_op.create_index(index_name, columns, unique=unique)

    for problem in problems:
        # Report, do not repair: a hand-written fix is safer than a guess.
        logger.warning("Schema problem left for manual repair -> %s", problem)
    if problems:
        print(
            "WARNING: 45f42c07a68f found existing tables that are missing columns:\n  "
            + "\n  ".join(problems)
            + "\nThey were NOT changed. Repair them by hand or rebuild the database "
            "(see README, Troubleshooting)."
        )


def downgrade():
    # Intentionally a no-op. These tables are owned by earlier migrations
    # (dee020207753, 25afbcaf1520, 92ecec16cbbf), whose own downgrade() drops
    # them. Dropping them here would destroy tables and data this revision
    # never created on a normally migrated database.
    pass
