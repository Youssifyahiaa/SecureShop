"""Single entry point checkout uses to validate coupons."""
from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class CouponResult:
    valid: bool
    discount: Decimal = Decimal("0.00")
    reason: str = ""
    coupon_id: int | None = None


def validate_coupon(user_id, code, subtotal, now):
    """Delegate coupon validation to the promotions service."""
    from app.promotions.service import validate_coupon as promotions_validate_coupon

    outcome = promotions_validate_coupon(user_id, code, subtotal, now)
    return CouponResult(
        valid=outcome.valid,
        discount=outcome.discount,
        reason=outcome.reason,
        coupon_id=outcome.coupon_id,
    )
