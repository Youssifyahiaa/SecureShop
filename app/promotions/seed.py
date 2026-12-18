"""Idempotent demo coupons for development databases.

Owner: Ali

Called by `flask --app app seed-dev`, which already refuses to run unless
SECURESHOP_ENV=development (or the app is in TESTING mode).

WELCOME10 is TEST DATA for the demo, not a production rule. A coupon is added
only if its code does not exist yet, so running the seed twice changes nothing.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select

from app.extensions import db
from app.models.promotion import Coupon

DEMO_COUPON_LIFETIME = timedelta(days=30)

DEMO_COUPONS = [
    {
        "code": "WELCOME10",
        "kind": "percent",
        "amount": Decimal("10.00"),
        "max_uses": 10,
        "per_user_limit": 1,
        "assigned_email": None,  # public demo coupon: anyone may use it
    },
]


def seed_demo_coupons(now=None):
    """Insert missing demo coupons; return how many were added."""
    now = now or datetime.now(timezone.utc)
    added = 0

    for data in DEMO_COUPONS:
        exists = db.session.scalar(
            select(Coupon.id).where(Coupon.code == data["code"])
        )
        if exists is not None:
            continue

        db.session.add(
            Coupon(
                expires_at=now + DEMO_COUPON_LIFETIME,
                active=True,
                used_count=0,
                **data,
            )
        )
        added += 1

    db.session.commit()
    return added
