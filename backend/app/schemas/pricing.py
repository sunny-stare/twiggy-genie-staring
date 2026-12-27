"""Customer-facing checkout price components in INR."""

from pydantic import BaseModel


class PricingBreakdown(BaseModel):
    delivery_fee: int | float
    platform_fee: int | float
    tax: int | float
    delivery_fee_estimated: bool = False
