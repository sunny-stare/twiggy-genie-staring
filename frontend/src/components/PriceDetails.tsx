import { formatINR } from "../lib/events";
import type { PricingBreakdown } from "../types/api";

export function PriceDetails({ subtotal, pricing }: { subtotal: number; pricing: PricingBreakdown }) {
  return (
    <dl className="checkout-price-details">
      <div className="between"><dt>Items</dt><dd>{formatINR(subtotal)}</dd></div>
      <div className="between">
        <dt>Delivery{pricing.delivery_fee_estimated ? " (estimated)" : ""}</dt>
        <dd>{formatINR(pricing.delivery_fee)}</dd>
      </div>
      <div className="between"><dt>Platform fee</dt><dd>{formatINR(pricing.platform_fee)}</dd></div>
      <div className="between"><dt>Additional tax</dt><dd>{formatINR(pricing.tax)}</dd></div>
    </dl>
  );
}
