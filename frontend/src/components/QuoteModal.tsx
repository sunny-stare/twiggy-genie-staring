import { PriceDetails } from "./PriceDetails";
import { useState } from "react";
import { useDialogFocus } from "../hooks/useDialogFocus";
import { api, ApiError } from "../lib/api";
import { formatINR, isStaleConfirmationCode } from "../lib/events";
import { formatEtaLabel, humanizeAllergen, humanizeDiet } from "../lib/format";
import type { OrderResponse, PreviewOrderResponse } from "../types/api";
import { IconCheck, IconClock, IconRefresh, IconShield, IconX } from "./Icons";

interface QuoteModalProps {
  token: string;
  preview: PreviewOrderResponse;
  paymentMethod?: "POD" | "ONLINE" | null;
  onPaymentMethodChange?: (method: "POD" | "ONLINE" | null) => void;
  onClose: () => void;
  onRefreshQuote: () => Promise<void>;
  onOrderPlaced: (order: OrderResponse) => Promise<void>;
  onPreviewUpdated: (preview: PreviewOrderResponse) => void;
  onPayNow: (preview: PreviewOrderResponse) => void;
}

export function QuoteModal({
  token,
  preview,
  paymentMethod,
  onPaymentMethodChange,
  onClose,
  onRefreshQuote,
  onOrderPlaced,
  onPreviewUpdated,
  onPayNow,
}: QuoteModalProps) {
  const [localMethod, setLocalMethod] = useState<"POD" | "ONLINE" | null>(null);
  const method = paymentMethod !== undefined ? paymentMethod : localMethod;
  const setMethod = (next: "POD" | "ONLINE" | null) => {
    if (onPaymentMethodChange) onPaymentMethodChange(next);
    else setLocalMethod(next);
  };
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [isStale, setIsStale] = useState(false);
  const dialogRef = useDialogFocus<HTMLDivElement>({
    disabled: busy,
    onEscape: onClose,
  });

  async function handleApproveHighValue() {
    setBusy(true);
    setError(null);
    try {
      const updated = await api.approveHighValue(token, preview.confirmation_id);
      onPreviewUpdated(updated);
    } catch (err) {
      if (err instanceof ApiError && isStaleConfirmationCode(err.code)) {
        setIsStale(true);
        setError("This quote is stale because your cart or profile changed. Refresh to continue.");
      } else {
        setError(err instanceof ApiError ? err.message : "Could not record high-value approval.");
      }
    } finally {
      setBusy(false);
    }
  }

  async function handleConfirmOrder() {
    if (method === "ONLINE") {
      onPayNow(preview);
      return;
    }
    if (method !== "POD") return;
    setBusy(true);
    setError(null);
    try {
      const order = await api.placeOrder(
        token,
        preview.confirmation_id,
        `ui-${preview.confirmation_id}`,
      );
      await onOrderPlaced(order);
    } catch (err) {
      if (err instanceof ApiError && err.code === "HIGH_VALUE_APPROVAL_REQUIRED") {
        setError("Please complete the high-value approval step before placing this order.");
      } else if (
        err instanceof ApiError &&
        (isStaleConfirmationCode(err.code) || err.status === 409)
      ) {
        setIsStale(true);
        setError(
          "Quote expired or cart changed in another tab. No order was placed — refresh the quote.",
        );
      } else {
        setError(err instanceof ApiError ? err.message : "Could not place order.");
      }
    } finally {
      setBusy(false);
    }
  }

  const needsHighValue = preview.high_value_required && !preview.high_value_approved;

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby="quote-modal-title"
      onClick={(e) => {
        if (e.target === e.currentTarget && !busy) onClose();
      }}
    >
      <div ref={dialogRef} className="modal">
        <div className="modal-header">
          <div className="row" style={{ gap: "0.45rem" }}>
            <IconShield size={18} className="text-accent" />
            <h2 id="quote-modal-title">Review order quote</h2>
          </div>
          <button
            type="button"
            className="icon-btn icon-btn-ghost"
            onClick={onClose}
            disabled={busy}
            aria-label="Close quote modal"
          >
            <IconX size={18} />
          </button>
        </div>

        <div className="row" style={{ gap: "0.35rem" }}>
          <span className="badge badge-neutral mono">Cart v{preview.cart_version}</span>
          <span className="badge badge-neutral mono">Profile v{preview.profile_version}</span>
          <span className="badge badge-ok">{humanizeDiet(preview.effective_diet)}</span>
          {preview.effective_allergens.map((a) => (
            <span key={a} className="badge badge-warn">
              No {humanizeAllergen(a)}
            </span>
          ))}
        </div>

        <div className="quote-restaurant-box">
          <strong>{preview.restaurant_name}</strong>
          <div className="muted quote-eta-row">
            <IconClock size={13} />
            <span>
              {preview.is_eta_estimated
                ? `Estimated delivery · ${formatEtaLabel(preview.eta_minutes, false)}`
                : `Delivery · ${formatEtaLabel(preview.eta_minutes, false)}`}
            </span>
          </div>
          <div className="muted mono quote-conf-id">
            ID: {preview.confirmation_id}
            {preview.expires_at && Number.isFinite(new Date(preview.expires_at).getTime())
              ? ` · Valid until ${new Date(preview.expires_at).toLocaleTimeString([], {
                  hour: "2-digit",
                  minute: "2-digit",
                })}`
              : ""}
          </div>
        </div>

        <div className="quote-items-box">
          {preview.items.map((item) => (
            <div key={item.dish_id} className="between">
              <span>
                {item.quantity} × {item.name}
              </span>
              <strong className="tabular">{formatINR(item.line_total)}</strong>
            </div>
          ))}
          {preview.pricing && <PriceDetails subtotal={preview.subtotal} pricing={preview.pricing} />}
          <div className="between quote-total-row">
            <strong>Total</strong>
            <strong className="tabular quote-total-val">{formatINR(preview.total)}</strong>
          </div>
        </div>

        {preview.high_value_required && (
          <div className="hv-gate">
            <div className={`hv-step ${preview.high_value_approved ? "done" : "active"}`}>
              <span className="hv-step-num">
                {preview.high_value_approved ? <IconCheck size={12} /> : "1"}
              </span>
              <span>Approve high-value total (&gt; ₹2,000)</span>
            </div>
            <div className={`hv-step ${preview.high_value_approved ? "active" : ""}`}>
              <span className="hv-step-num">2</span>
              <span>Confirm &amp; place order</span>
            </div>
          </div>
        )}

        {!isStale && (
          <fieldset className="payment-options" disabled={busy}>
            <legend>Payment method</legend>
            <label>
              <input type="radio" name="checkout-payment" checked={method === "ONLINE"}
                onChange={() => setMethod("ONLINE")} />
              Pay Now
            </label>
            <label>
              <input type="radio" name="checkout-payment" checked={method === "POD"}
                onChange={() => setMethod("POD")} />
              Pay on Delivery
            </label>
          </fieldset>
        )}

        {error && (
          <div className="banner banner-error" role="alert">
            <span>{error}</span>
          </div>
        )}

        <div className="row" style={{ justifyContent: "flex-end" }}>
          <button type="button" className="btn" onClick={onClose} disabled={busy}>
            Cancel
          </button>
          {isStale ? (
            <button
              type="button"
              className="btn btn-primary"
              disabled={busy}
              onClick={async () => {
                setIsStale(false);
                setError(null);
                await onRefreshQuote();
              }}
            >
              <IconRefresh size={14} />
              Refresh quote from latest cart
            </button>
          ) : needsHighValue ? (
            <button
              type="button"
              className="btn btn-primary"
              disabled={busy}
              onClick={handleApproveHighValue}
            >
              {busy ? "Approving…" : `Step 1: Approve ${formatINR(preview.total)}`}
            </button>
          ) : (
            <button
              type="button"
              className="btn btn-primary"
              disabled={busy || method === null}
              onClick={handleConfirmOrder}
            >
              {method === "ONLINE"
                ? "Continue to payment"
                : busy ? "Placing order…" : `Confirm & place (${formatINR(preview.total)})`}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
