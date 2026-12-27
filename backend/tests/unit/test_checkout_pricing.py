import pytest

from app.core.config import settings
from app.services.pricing import price_checkout


@pytest.mark.parametrize(
    ("distance", "delivery"),
    [(3, 2000), (3.001, 3500), (6, 3500), (6.001, 5000), (None, 5000)],
)
def test_checkout_distance_bands_and_item_tax(
    distance: float | None, delivery: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "checkout_item_tax_bps", 500)
    price = price_checkout(10010, distance)
    assert price.delivery_fee_paise == delivery
    assert price.tax_paise == 501
    assert price.total_paise == 10010 + delivery + 500 + 501
    assert price.delivery_fee_estimated is (distance is None)
    assert price_checkout(0, distance, has_items=False).total_paise == 0
