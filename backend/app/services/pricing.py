"""Shared personal checkout pricing in integer paise."""

from dataclasses import dataclass

from app.core.config import settings
from app.schemas.pricing import PricingBreakdown
from app.services.policy import paise_to_rupees_value


@dataclass(frozen=True)
class CheckoutPrice:
    subtotal_paise: int
    delivery_fee_paise: int = 0
    platform_fee_paise: int = 0
    tax_paise: int = 0
    delivery_fee_estimated: bool = False

    @property
    def total_paise(self) -> int:
        return (
            self.subtotal_paise + self.delivery_fee_paise + self.platform_fee_paise
            + self.tax_paise
        )

    def breakdown(self) -> PricingBreakdown:
        return PricingBreakdown(
            delivery_fee=paise_to_rupees_value(self.delivery_fee_paise),
            platform_fee=paise_to_rupees_value(self.platform_fee_paise),
            tax=paise_to_rupees_value(self.tax_paise),
            delivery_fee_estimated=self.delivery_fee_estimated,
        )


def price_checkout(
    subtotal_paise: int,
    distance_km: float | None,
    *,
    estimated: bool = False,
    has_items: bool = True,
) -> CheckoutPrice:
    if not has_items:
        return CheckoutPrice(subtotal_paise)
    delivery_fee = 5000
    if distance_km is not None:
        if distance_km <= 3:
            delivery_fee = 2000
        elif distance_km <= 6:
            delivery_fee = 3500
    # Additional tax applies to items only. The default assumes catalogue tax is included.
    tax = (subtotal_paise * settings.checkout_item_tax_bps + 5000) // 10000
    return CheckoutPrice(subtotal_paise, delivery_fee, 500, tax, estimated or distance_km is None)
