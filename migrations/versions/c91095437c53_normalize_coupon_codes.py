"""Normalize coupon codes and reject zero-value fixed coupons

Revision ID: c91095437c53
Revises: 45f42c07a68f
Create Date: 2026-12-18 03:30:00

Owner: Ali

* Existing coupon codes are trimmed and uppercased, and recipient emails are
  trimmed and lowercased, BEFORE the new CHECK constraints are added.
* New CHECK constraints keep them in that form:
    ck_coupons_code_normalized            code = upper(trim(code))
    ck_coupons_assigned_email_normalized  assigned_email is NULL or lower(trim(...))
* ck_coupons_amount now requires fixed coupons to be worth more than 0.

SQLite cannot alter CHECK constraints in place and does not reflect them, so the
coupons table is rebuilt from the full definition below (batch mode with
copy_from). migrations/env.py turns foreign keys off during migrations and runs
PRAGMA foreign_key_check afterwards, so rows in newsletter_subscribers and
coupon_redemptions keep pointing at the same coupon ids.

The upgrade stops with a clear message instead of guessing when existing data
cannot be converted safely (two codes that differ only by case, or a fixed
coupon worth 0).
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "c91095437c53"
# TODO before merging: set to the head Youssef posts after fixing 45f42c07a68f.
down_revision = "45f42c07a68f"
branch_labels = None
depends_on = None


OLD_AMOUNT_RULE = (
    "(kind = 'percent' AND amount > 0 AND amount <= 100) "
    "OR (kind = 'fixed' AND amount >= 0)"
)
NEW_AMOUNT_RULE = (
    "(kind = 'percent' AND amount > 0 AND amount <= 100) "
    "OR (kind = 'fixed' AND amount > 0)"
)


def _coupons_table(amount_rule, normalized):
    """Full definition of the coupons table, used to rebuild it on SQLite."""
    checks = [
        sa.CheckConstraint("length(trim(code)) > 0", name="ck_coupons_code_not_blank"),
        sa.CheckConstraint("kind IN ('percent', 'fixed')", name="ck_coupons_kind"),
        sa.CheckConstraint(amount_rule, name="ck_coupons_amount"),
        sa.CheckConstraint("used_count >= 0", name="ck_coupons_used_count"),
        sa.CheckConstraint("max_uses IS NULL OR max_uses > 0", name="ck_coupons_max_uses"),
        sa.CheckConstraint(
            "per_user_limit IS NULL OR per_user_limit > 0", name="ck_coupons_per_user_limit"
        ),
        sa.CheckConstraint(
            "max_uses IS NULL OR used_count <= max_uses", name="ck_coupons_usage_cap"
        ),
    ]
    if normalized:
        checks += [
            sa.CheckConstraint("code = upper(trim(code))", name="ck_coupons_code_normalized"),
            sa.CheckConstraint(
                "assigned_email IS NULL OR assigned_email = lower(trim(assigned_email))",
                name="ck_coupons_assigned_email_normalized",
            ),
        ]

    return sa.Table(
        "coupons",
        sa.MetaData(),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("assigned_email", sa.String(length=255), nullable=True),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("amount", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("max_uses", sa.Integer(), nullable=True),
        sa.Column("per_user_limit", sa.Integer(), nullable=True),
        sa.Column("used_count", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.Index("ix_coupons_code", "code", unique=True),
        sa.Index("ix_coupons_assigned_email", "assigned_email"),
        *checks,
    )


def _refuse_unsafe_data(bind):
    clashes = bind.execute(sa.text(
        "SELECT upper(trim(code)) AS normalized, count(*) AS n FROM coupons "
        "GROUP BY upper(trim(code)) HAVING count(*) > 1"
    )).fetchall()
    if clashes:
        names = ", ".join(row.normalized for row in clashes)
        raise RuntimeError(
            "Cannot normalize coupon codes: these codes exist more than once when "
            f"case and spaces are ignored: {names}. Rename or remove the duplicates "
            "through the admin panel, then run the upgrade again."
        )

    zero_fixed = bind.execute(sa.text(
        "SELECT id FROM coupons WHERE kind = 'fixed' AND amount <= 0"
    )).fetchall()
    if zero_fixed:
        ids = ", ".join(str(row.id) for row in zero_fixed)
        raise RuntimeError(
            "Cannot require fixed coupons to be worth more than 0: coupon id(s) "
            f"{ids} are fixed coupons worth 0. Change or remove them, then run the "
            "upgrade again."
        )


def upgrade():
    bind = op.get_bind()
    _refuse_unsafe_data(bind)

    # Normalize existing data first, so the new CHECK constraints accept it.
    bind.execute(sa.text("UPDATE coupons SET code = upper(trim(code))"))
    bind.execute(sa.text(
        "UPDATE coupons SET assigned_email = lower(trim(assigned_email)) "
        "WHERE assigned_email IS NOT NULL"
    ))
    bind.execute(sa.text(
        "UPDATE coupons SET assigned_email = NULL WHERE assigned_email = ''"
    ))

    with op.batch_alter_table(
        "coupons",
        recreate="always",
        copy_from=_coupons_table(NEW_AMOUNT_RULE, normalized=True),
    ):
        pass


def downgrade():
    with op.batch_alter_table(
        "coupons",
        recreate="always",
        copy_from=_coupons_table(OLD_AMOUNT_RULE, normalized=False),
    ):
        pass
