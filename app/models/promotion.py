
"""Database models for SecureShop promotions.

Owner: Ali
"""

from datetime import datetime, timezone

from sqlalchemy.orm import validates

from app.extensions import db



class Coupon(db.Model):
    """A discount coupon with usage restrictions."""

    __tablename__ = "coupons"

    id = db.Column(db.Integer, primary_key=True)

    code = db.Column(
        db.String(64),
        unique=True,
        nullable=False,
        index=True,
    )

    assigned_email = db.Column(
        db.String(255),
        nullable=True,
        index=True,
    )

    kind = db.Column(
        db.String(10),
        nullable=False,
    )

    amount = db.Column(
        db.Numeric(10, 2, asdecimal=True),
        nullable=False,
    )

    expires_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
    )

    active = db.Column(
        db.Boolean,
        nullable=False,
        default=True,
    )

    max_uses = db.Column(
        db.Integer,
        nullable=True,
    )

    per_user_limit = db.Column(
        db.Integer,
        nullable=True,
    )

    used_count = db.Column(
        db.Integer,
        nullable=False,
        default=0,
    )

    __table_args__ = (
        db.CheckConstraint(
            "length(trim(code)) > 0",
            name="ck_coupons_code_not_blank",
        ),
        db.CheckConstraint(
            "kind IN ('percent', 'fixed')",
            name="ck_coupons_kind",
        ),
        db.CheckConstraint(
            "(kind = 'percent' AND amount > 0 AND amount <= 100) "
            "OR (kind = 'fixed' AND amount > 0)",
            name="ck_coupons_amount",
        ),
        # Codes are stored in one canonical form (trimmed, uppercase) so
        # "welcome10" and "WELCOME10" can never be two different coupons.
        db.CheckConstraint(
            "code = upper(trim(code))",
            name="ck_coupons_code_normalized",
        ),
        db.CheckConstraint(
            "assigned_email IS NULL "
            "OR assigned_email = lower(trim(assigned_email))",
            name="ck_coupons_assigned_email_normalized",
        ),
        db.CheckConstraint(
            "used_count >= 0",
            name="ck_coupons_used_count",
        ),
        db.CheckConstraint(
            "max_uses IS NULL OR max_uses > 0",
            name="ck_coupons_max_uses",
        ),
        db.CheckConstraint(
            "per_user_limit IS NULL OR per_user_limit > 0",
            name="ck_coupons_per_user_limit",
        ),
        db.CheckConstraint(
            "max_uses IS NULL OR used_count <= max_uses",
            name="ck_coupons_usage_cap",
        ),
    )

    @validates("code")
    def _normalize_code(self, key, value):
        """Store codes trimmed and uppercase, matching validate_coupon's lookup."""
        if isinstance(value, str):
            return value.strip().upper()
        return value

    @validates("expires_at")
    def _expires_at_in_utc(self, key, value):
        """Store expiry as a UTC instant.

        SQLite keeps no time-zone offset, so a value entered in another zone
        (for example Cairo, UTC+2) would otherwise be saved as if it were UTC.
        Aware values are converted to UTC; naive values are treated as UTC,
        the same convention the rest of the schema uses.
        """
        if isinstance(value, datetime):
            if value.tzinfo is None or value.utcoffset() is None:
                return value.replace(tzinfo=timezone.utc)
            return value.astimezone(timezone.utc)
        return value

    @validates("assigned_email")
    def _normalize_assigned_email(self, key, value):
        """Store recipient emails trimmed and lowercase; blank means public."""
        if isinstance(value, str):
            value = value.strip().lower()
            return value or None
        return value


class NewsletterSubscriber(db.Model):
    """A newsletter subscriber linked to an issued coupon."""

    __tablename__ = "newsletter_subscribers"

    id = db.Column(db.Integer, primary_key=True)

    email = db.Column(
        db.String(255),
        unique=True,
        nullable=False,
        index=True,
    )

    subscribed_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    coupon_id = db.Column(
        db.Integer,
        db.ForeignKey("coupons.id"),
        unique=True,
        nullable=False,
    )

    # Track the welcome coupon email separately
    # from the newsletter subscription itself.
    coupon_email_status = db.Column(
        db.String(20),
        nullable=False,
        default="pending",
        server_default="pending",
    )

    coupon_email_attempts = db.Column(
        db.Integer,
        nullable=False,
        default=0,
        server_default="0",
    )

    coupon = db.relationship(
        "Coupon",
        backref="newsletter_subscriber",
    )

    __table_args__ = (
        db.CheckConstraint(
            "length(trim(email)) > 0",
            name="ck_newsletter_email_not_blank",
        ),
        db.CheckConstraint(
            "coupon_email_status IN "
            "('pending', 'smtp_accepted', 'dev_saved', 'failed')",
            name="ck_newsletter_coupon_email_status",
        ),
        db.CheckConstraint(
            "coupon_email_attempts >= 0",
            name="ck_newsletter_coupon_email_attempts",
        ),
    )


class CouponRedemption(db.Model):
    """Records a successful coupon redemption on an order."""

    __tablename__ = "coupon_redemptions"

    id = db.Column(
        db.Integer,
        primary_key=True,
    )

    coupon_id = db.Column(
        db.Integer,
        db.ForeignKey("coupons.id"),
        nullable=False,
        index=True,
    )

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id"),
        nullable=False,
        index=True,
    )

    order_id = db.Column(
        db.Integer,
        db.ForeignKey("orders.id"),
        nullable=False,
    )

    coupon = db.relationship(
        "Coupon",
        backref="redemptions",
    )

    user = db.relationship(
        "User",
        backref="coupon_redemptions",
    )

    __table_args__ = (
        db.UniqueConstraint(
            "order_id",
            name="uq_coupon_redemptions_order_id",
        ),
    )