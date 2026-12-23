import { useState } from "react";
import { api, ApiError } from "../lib/api";
import { formatINR, isStaleConfirmationCode } from "../lib/events";
import type { OrderResponse, PreviewOrderResponse } from "../types/api";

interface QuoteModalProps {
  token: string;
  preview: PreviewOrderResponse;
  onClose: () => void;
  onRefreshQuote: () => Promise<void>;
  onOrderPlaced: (order: OrderResponse) => Promise<void>;
  onPreviewUpdated: (preview: PreviewOrderResponse) => void;
}

export function QuoteModal({
  token,
  preview,
  onClose,
  onRefreshQuote,
  onOrderPlaced,
  onPreviewUpdated,
}: QuoteModalProps) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [isStale, setIsStale] = useState(false);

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
      if (
        err instanceof ApiError &&
        (isStaleConfirmationCode(err.code) || err.status === 409)
      ) {
        if (err.code === "HIGH_VALUE_APPROVAL_REQUIRED") {
          setError("Please complete the high-value approval step before placing this order.");
        } else {
          setIsStale(true);
          setError(
            "Quote expired or cart changed in another tab. No order was placed — refresh the quote.",
          );
        }
      } else {
        setError(err instanceof ApiError ? err.message : "Could not place order.");
      }
    } finally {
      setBusy(false);
    }
  }

  const needsHighValue = preview.high_value_required && !preview.high_value_approved;

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label="Checkout quote">
      <div className="modal">
        <div className="modal-header">
          <h2>Review order quote</h2>
          <button type="button" className="btn btn-ghost btn-sm" onClick={onClose} disabled={busy}>
            Close
          </button>
        </div>

        <div className="row">
          <span className="badge badge-neutral mono">Cart v{preview.cart_version}</span>
          <span className="badge badge-neutral mono">Profile v{preview.profile_version}</span>
          <span className="badge badge-ok">{preview.effective_diet}</span>
          {preview.effective_allergens.map((a) => (
            <span key={a} className="badge badge-warn">
              No {a}
            </span>
          ))}
        </div>

        <div>
          <strong>{preview.restaurant_name}</strong>
          <div className="muted">
            {preview.address_summary} · ~{preview.eta_minutes} min
            {preview.is_eta_estimated ? " (est.)" : ""}
          </div>
          <div className="muted mono" style={{ marginTop: "0.2rem" }}>
            Confirmation: {preview.confirmation_id}
          </div>
        </div>

        <div style={{ borderTop: "1px solid var(--border)", borderBottom: "1px solid var(--border)", padding: "0.65rem 0", display: "flex", flexDirection: "column", gap: "0.35rem" }}>
          {preview.items.map((item) => (
            <div key={item.dish_id} className="between">
              <span>
                {item.quantity} × {item.name}
              </span>
              <strong>{formatINR(item.line_total)}</strong>
            </div>
          ))}
          <div className="between" style={{ marginTop: "0.4rem", paddingTop: "0.4rem", borderTop: "1px dashed var(--border)" }}>
            <strong>Total</strong>
            <strong style={{ fontSize: "1.15rem" }}>{formatINR(preview.total)}</strong>
          </div>
        </div>

        {preview.high_value_required && (
          <div className={`banner ${preview.high_value_approved ? "banner-ok" : "banner-warn"}`}>
            <span>
              {preview.high_value_approved
                ? "High-value approval recorded (> ₹2,000). Ready to place order."
                : "Total exceeds ₹2,000. Explicit second approval is required before checkout."}
            </span>
          </div>
        )}

        {error && (
          <div className="banner banner-error" role="alert">
            <span>{error}</span>
          </div>
        )}

        <div className="row" style={{ justifyContent: "flex-end" }}>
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
              Refresh quote from latest cart
            </button>
          ) : needsHighValue ? (
            <button
              type="button"
              className="btn btn-primary"
              disabled={busy}
              onClick={handleApproveHighValue}
            >
              {busy ? "Approving…" : `Step 1: Approve ${formatINR(preview.total)} high-value order`}
            </button>
          ) : (
            <button
              type="button"
              className="btn btn-primary"
              disabled={busy}
              onClick={handleConfirmOrder}
            >
              {busy ? "Placing order…" : `Confirm & place order (${formatINR(preview.total)})`}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
