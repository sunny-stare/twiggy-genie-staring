import { PriceDetails } from "./PriceDetails";
import { useEffect, useRef, useState } from "react";
import { useOrderEventStream, type OrderStreamState } from "../hooks/useOrderEventStream";
import { api, ApiError } from "../lib/api";
import {
  formatINR,
  ORDER_STEPS,
  reconcileOrderSnapshot,
  statusLabel,
  TERMINAL_ORDER_STATUSES,
} from "../lib/events";
import { humanizeAllergen, humanizeDiet } from "../lib/format";
import type { OrderResponse } from "../types/api";
import { ConfirmDialog } from "./ConfirmDialog";
import {
  IconCheck,
  IconClock,
  IconCompass,
  IconCopy,
  IconReceipt,
  IconRefresh,
  IconRepeat,
  IconSparkles,
} from "./Icons";

interface OrdersPanelProps {
  token: string;
  orders: OrderResponse[];
  selectedOrderId: string | null;
  onSelectOrder: (orderId: string) => void;
  onOrderUpdated: (order: OrderResponse) => void;
  onRefreshOrders: () => Promise<void>;
  onReorderDish: (dishId: string, quantity: number) => Promise<void>;
  onGoToGenie: () => void;
  onGoToMenu: () => void;
  onPayNow?: (order: OrderResponse) => void;
  onViewTransaction?: (order: OrderResponse) => void;
  onFindFaster?: (prompt: string) => void;
  streamState?: OrderStreamState;
  onRegisterStreamAbort?: (abortFn: ((graceful?: boolean) => void) | null) => void;
}

function formatReceiptText(order: OrderResponse): string {
  const lines = [
    `Twiggy Genie Receipt — ${order.id}`,
    `Restaurant: ${order.restaurant_name}`,
    `Status: ${statusLabel(order.status)} (v${order.version})`,
    `Placed: ${new Date(order.placed_at).toLocaleString()}`,
    `Policy: ${humanizeDiet(order.effective_diet)} | Excluded allergens: ${
      order.effective_allergens.length > 0
        ? order.effective_allergens.map(humanizeAllergen).join(", ")
        : "none"
    }`,
    "",
    "Items:",
    ...order.items.map(
      (i) => `  - ${i.quantity}x ${i.dish_name}: ${formatINR(i.line_total)}`,
    ),
    "",
    ...(order.pricing ? [
      `Items: ${formatINR(order.subtotal)}`,
      `Delivery: ${formatINR(order.pricing.delivery_fee)}`,
      `Platform fee: ${formatINR(order.pricing.platform_fee)}`,
      `Additional tax: ${formatINR(order.pricing.tax)}`,
    ] : []),
    `Total: ${formatINR(order.total)}`,
    ...(order.group_order_id ? ["Payment: Pay on Delivery"] : []),
    ...(order.payment_status === "DUE" && order.balance_due != null
      ? [`Payment: ${formatINR(order.balance_due)} due on delivery`]
      : []),
    ...(order.payment_status === "PAID" ? ["Payment: Paid (simulated)"] : []),
    ...(order.payment_status === "REVERSED" ? ["Payment: Reversed (simulated)"] : []),
    ...(order.payment_status === "VOID" ? ["Payment: No amount due"] : []),
    ...(order.payment_status === "COLLECTION_UNVERIFIED"
      ? ["Payment: Cash collection unverified"]
      : []),
    ...(order.group_order_id && order.delivery_mode
      ? [`Group delivery mode: ${order.delivery_mode === "SOLO" ? "Solo" : "Joint"}`]
      : []),
    `Estimated ETA: ~${order.eta_minutes} min`,
  ];
  return lines.join("\n");
}

function formatEtaCountdown(order: OrderResponse, nowMs: number): string | null {
  if (TERMINAL_ORDER_STATUSES.has(order.status)) return null;
  const placedMs = new Date(order.placed_at).getTime();
  if (!Number.isFinite(placedMs)) return null;
  const targetMs = placedMs + order.eta_minutes * 60_000;
  const remainingSec = Math.round((targetMs - nowMs) / 1000);
  if (remainingSec <= 60) return "Arriving shortly";
  const mins = Math.ceil(remainingSec / 60);
  return `~${mins} min remaining`;
}

function getCancelRemainingSeconds(order: OrderResponse, nowMs: number): number | null {
  if (order.status !== "ACCEPTED" || !order.cancel_expires_at) return null;
  const expiresMs = new Date(order.cancel_expires_at).getTime();
  if (!Number.isFinite(expiresMs)) return null;
  return Math.max(0, Math.ceil((expiresMs - nowMs) / 1000));
}

function formatCountdownClock(totalSeconds: number): string {
  const mins = Math.floor(totalSeconds / 60);
  const secs = totalSeconds % 60;
  return `${mins}:${String(secs).padStart(2, "0")}`;
}

export function OrdersPanel({
  token,
  orders,
  selectedOrderId,
  onSelectOrder,
  onOrderUpdated,
  onRefreshOrders,
  onReorderDish,
  onGoToGenie,
  onGoToMenu,
  onFindFaster,
  onPayNow,
  onViewTransaction,
  streamState: externalStreamState,
  onRegisterStreamAbort,
}: OrdersPanelProps) {
  const [cancelling, setCancelling] = useState(false);
  const [showCancelConfirm, setShowCancelConfirm] = useState(false);
  const [cancelThenFindFaster, setCancelThenFindFaster] = useState(false);
  const [copiedReceipt, setCopiedReceipt] = useState(false);
  const [nowMs, setNowMs] = useState(() => Date.now());
  const [reordering, setReordering] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);

  const selectedOrder =
    orders.find((o) => o.id === selectedOrderId) ?? orders[0] ?? null;

  const countdownActive = Boolean(selectedOrder && !TERMINAL_ORDER_STATUSES.has(selectedOrder.status));
  const cancelCountdownActive = Boolean(
    selectedOrder?.status === "ACCEPTED" && selectedOrder.cancel_expires_at,
  );
  const refreshedExpiredOrderRef = useRef<string | null>(null);

  useEffect(() => {
    if (!countdownActive) return;
    setNowMs(Date.now());
    const intervalMs = cancelCountdownActive ? 1_000 : 15_000;
    const id = window.setInterval(() => setNowMs(Date.now()), intervalMs);
    return () => window.clearInterval(id);
  }, [countdownActive, cancelCountdownActive, selectedOrder?.id]);

  const cancelRemainingSec = selectedOrder
    ? getCancelRemainingSeconds(selectedOrder, nowMs)
    : null;
  const cancelWindowExpired = cancelRemainingSec === 0;
  const effectiveCanCancel = Boolean(selectedOrder?.can_cancel) && !cancelWindowExpired;

  useEffect(() => {
    if (!selectedOrder || !cancelWindowExpired) return;
    if (refreshedExpiredOrderRef.current === selectedOrder.id) return;
    refreshedExpiredOrderRef.current = selectedOrder.id;
    setShowCancelConfirm(false);
    setCancelThenFindFaster(false);
    setInfo("The 2-minute cancellation window has expired.");
    void onRefreshOrders();
  }, [selectedOrder?.id, cancelWindowExpired, onRefreshOrders]);

  const localStreamState = useOrderEventStream({
    token,
    order: selectedOrder,
    onOrderUpdated,
    onRegisterStreamAbort,
    enabled: externalStreamState === undefined,
  });
  const streamState = externalStreamState ?? localStreamState;
  const displayStreamState =
    selectedOrder && TERMINAL_ORDER_STATUSES.has(selectedOrder.status)
      ? "done"
      : streamState;

  async function handleCancelConfirm() {
    if (!selectedOrder) return;
    const handoff = cancelThenFindFaster;
    const prevRest = selectedOrder.restaurant_name;
    const targetEta = Math.max(15, selectedOrder.eta_minutes - 5);
    setCancelling(true);
    setError(null);
    setInfo(null);
    try {
      const updated = await api.cancelOrder(
        token,
        selectedOrder.id,
        handoff ? "Cancelled to find faster alternative" : "Cancelled by user",
      );
      onOrderUpdated(reconcileOrderSnapshot(selectedOrder, updated));
      setShowCancelConfirm(false);
      setCancelThenFindFaster(false);
      if (handoff && onFindFaster) {
        onFindFaster(
          `Find a faster safe alternative to ${prevRest} delivered in under ${targetEta} min.`,
        );
      }
    } catch (err) {
      setShowCancelConfirm(false);
      setCancelThenFindFaster(false);
      setError(err instanceof ApiError ? err.message : "Could not cancel order.");
      await onRefreshOrders();
    } finally {
      setCancelling(false);
    }
  }

  async function handleCopyReceipt() {
    if (!selectedOrder) return;
    const text = formatReceiptText(selectedOrder);
    try {
      await navigator.clipboard.writeText(text);
      setCopiedReceipt(true);
      setInfo("Receipt summary copied to clipboard.");
      window.setTimeout(() => setCopiedReceipt(false), 2000);
    } catch {
      setInfo(text);
    }
  }

  async function handleReorder() {
    if (!selectedOrder) return;
    setReordering(true);
    setError(null);
    setInfo(null);
    try {
      for (const item of selectedOrder.items) {
        await onReorderDish(item.dish_id, item.quantity);
      }
      setInfo("Reorder items checked against your current dietary policy and added to cart.");
      onGoToMenu();
    } catch (err) {
      const msg =
        err instanceof ApiError
          ? err.code === "STALE_CART_VERSION"
            ? "Cart changed in another tab. Please retry reorder."
            : err.code === "ALLERGEN_CONFLICT" || err.code === "INELIGIBLE_DIET"
              ? `Policy re-check blocked reorder: ${err.message}`
              : err.message
          : "Could not reorder items.";
      setError(msg);
    } finally {
      setReordering(false);
    }
  }

  if (orders.length === 0) {
    return (
      <div className="card empty-state">
        <IconReceipt size={26} className="empty-state-icon" />
        <h3>No orders yet</h3>
        <p className="muted">
          Once you approve and place an order, live status updates appear here automatically.
        </p>
        <div className="row" style={{ justifyContent: "center" }}>
          <button type="button" className="btn btn-primary btn-sm" onClick={onGoToGenie}>
            <IconSparkles size={14} />
            Order with Genie
          </button>
          <button type="button" className="btn btn-sm" onClick={onGoToMenu}>
            <IconCompass size={14} />
            Browse Menu
          </button>
        </div>
      </div>
    );
  }

  const activeIdx = selectedOrder ? ORDER_STEPS.indexOf(selectedOrder.status) : -1;

  return (
    <div className="orders-layout">
      <div className="card order-list-card">
        <div className="between">
          <h2 style={{ margin: 0, fontSize: "1.02rem" }}>Order history</h2>
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => onRefreshOrders()}>
            <IconRefresh size={13} />
            Refresh
          </button>
        </div>
        {orders.map((o) => (
          <button
            key={o.id}
            type="button"
            className={`order-row ${selectedOrder?.id === o.id ? "selected" : ""}`}
            aria-current={selectedOrder?.id === o.id ? "true" : undefined}
            onClick={() => {
              setError(null);
              setInfo(null);
              onSelectOrder(o.id);
            }}
          >
            <div className="between">
              <strong style={{ fontSize: "0.92rem" }}>{o.restaurant_name}</strong>
              <span
                className={`badge ${
                  o.status === "DELIVERED"
                    ? "badge-ok"
                    : o.status === "CANCELLED"
                      ? "badge-danger"
                      : "badge-accent"
                }`}
              >
                {statusLabel(o.status)}
              </span>
            </div>
            <div className="between muted">
              <span className="tabular">
                {o.items.length} {o.items.length === 1 ? "item" : "items"}
              </span>
              <strong className="tabular">{formatINR(o.total)}</strong>
            </div>
          </button>
        ))}
      </div>

      {selectedOrder && (
        <div className="card order-detail-card">
          <div className="between" style={{ alignItems: "flex-start", gap: "0.5rem" }}>
            <div style={{ minWidth: 0 }}>
              <h2 style={{ margin: 0, fontSize: "1.12rem" }}>{selectedOrder.restaurant_name}</h2>
              <div className="muted mono truncate-line">
                {selectedOrder.id} · v{selectedOrder.version}
              </div>
              <div className="row" style={{ gap: "0.35rem", flexWrap: "wrap", marginTop: "0.25rem" }}>
                {selectedOrder.group_order_id && (
                  <span className="badge badge-accent">
                    Group · {selectedOrder.delivery_mode === "SOLO" ? "Solo" : "Joint"}
                  </span>
                )}
                {selectedOrder.group_order_id && selectedOrder.payment_method === "PAY_ON_DELIVERY" && (
                  <span className="badge badge-neutral">Pay on Delivery</span>
                )}
                {selectedOrder.payment_status === "DUE" && selectedOrder.balance_due != null && (
                  <span className="badge badge-neutral">
                    {formatINR(selectedOrder.balance_due)} due on delivery
                  </span>
                )}
                {selectedOrder.payment_status === "PAID" && (
                  <span className="badge badge-neutral">Paid (simulated)</span>
                )}
                {selectedOrder.payment_status === "REVERSED" && (
                  <span className="badge badge-neutral">Payment reversed (simulated)</span>
                )}
                {selectedOrder.payment_status === "VOID" && (
                  <span className="badge badge-neutral">No amount due</span>
                )}
                {selectedOrder.payment_status === "COLLECTION_UNVERIFIED" && (
                  <span className="badge badge-neutral">Cash collection unverified</span>
                )}
              </div>
              {formatEtaCountdown(selectedOrder, nowMs) && (
                <div className="eta-countdown tabular">
                  <IconClock size={13} />
                  <span>{formatEtaCountdown(selectedOrder, nowMs)}</span>
                </div>
              )}
            </div>
            <span
              className={`stream-pill ${displayStreamState}`}
              role="status"
              aria-live="polite"
            >
              <span className="stream-dot" aria-hidden="true" />
              {displayStreamState === "live"
                ? "Live"
                : displayStreamState === "reconnecting"
                  ? "Reconnecting…"
                  : displayStreamState === "done"
                    ? "Finalized"
                    : "Idle"}
            </span>
          </div>

          {selectedOrder.status === "CANCELLED" ? (
            <div className="banner banner-error">
              <span>
                Order cancelled
                {selectedOrder.cancellation_reason ? `: ${selectedOrder.cancellation_reason}` : ""}
              </span>
            </div>
          ) : (
            <div className="timeline" aria-label="Order progress">
              {ORDER_STEPS.map((step, idx) => {
                const state =
                  idx < activeIdx ? "done" : idx === activeIdx ? "current" : "upcoming";
                return (
                  <div key={step} className={`step-dot ${state}`}>
                    <div className="step-bar" />
                    <span>{statusLabel(step)}</span>
                  </div>
                );
              })}
            </div>
          )}

          {error && (
            <div className="banner banner-error" role="alert">
              <span>{error}</span>
            </div>
          )}
          {info && (
            <div className="banner banner-ok">
              <span>{info}</span>
            </div>
          )}

          <div className="order-items-box">
            <h3 style={{ margin: "0 0 0.45rem", fontSize: "0.94rem" }}>Items</h3>
            {selectedOrder.items.map((item) => (
              <div key={item.id} className="between" style={{ padding: "0.18rem 0" }}>
                <span>
                  {item.quantity} × {item.dish_name}
                </span>
                <strong className="tabular">{formatINR(item.line_total)}</strong>
              </div>
            ))}
            {selectedOrder.pricing && (
              <PriceDetails subtotal={selectedOrder.subtotal} pricing={selectedOrder.pricing} />
            )}
            <div className="between quote-total-row">
              <strong>Total</strong>
              <strong className="tabular quote-total-val">{formatINR(selectedOrder.total)}</strong>
            </div>
          </div>

          {effectiveCanCancel && cancelRemainingSec !== null && cancelRemainingSec > 0 && (
            <div className="banner banner-warn tabular" role="status" aria-live="polite">
              <span>
                Cancel window: <strong>{formatCountdownClock(cancelRemainingSec)}</strong> left to
                decide before preparation starts.
              </span>
            </div>
          )}
          {effectiveCanCancel && selectedOrder.status === "PLACED" && (
            <div className="muted" style={{ fontSize: "0.82rem" }}>
              Cancel anytime before acceptance, or within 2 minutes after the restaurant accepts.
            </div>
          )}

          <div className="row" style={{ flexWrap: "wrap", gap: "0.4rem" }}>
            {selectedOrder.can_pay_now && onPayNow && (
              <button className="btn btn-primary" type="button"
                onClick={() => onPayNow(selectedOrder)}>
                Pay Now
              </button>
            )}
            {selectedOrder.payment_method === "SIMULATED_ONLINE" && onViewTransaction && (
              <button className="btn btn-sm" type="button"
                onClick={() => onViewTransaction(selectedOrder)}>
                View transaction
              </button>
            )}
            {effectiveCanCancel && (
              <>
                <button
                  type="button"
                  className="btn btn-danger btn-sm tabular"
                  disabled={cancelling}
                  onClick={() => {
                    setCancelThenFindFaster(false);
                    setShowCancelConfirm(true);
                  }}
                >
                  {cancelling
                    ? "Cancelling…"
                    : cancelRemainingSec !== null
                      ? `Cancel order · ${formatCountdownClock(cancelRemainingSec)}`
                      : "Cancel order"}
                </button>
                {onFindFaster && (
                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={cancelling}
                    onClick={() => {
                      setCancelThenFindFaster(true);
                      setShowCancelConfirm(true);
                    }}
                  >
                    <IconSparkles size={13} />
                    Cancel &amp; find faster
                  </button>
                )}
              </>
            )}
            <button
              type="button"
              className="btn btn-sm"
              disabled={reordering}
              onClick={handleReorder}
            >
              <IconRepeat size={14} />
              {reordering ? "Checking policy…" : "Reorder (policy checked)"}
            </button>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={() => void handleCopyReceipt()}
            >
              {copiedReceipt ? <IconCheck size={13} /> : <IconCopy size={13} />}
              {copiedReceipt ? "Copied" : "Copy receipt"}
            </button>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={() => window.print()}
            >
              <IconReceipt size={13} />
              Print receipt
            </button>
          </div>

          <div>
            <h3 style={{ margin: "0 0 0.45rem", fontSize: "0.94rem" }}>
              Event timeline ({selectedOrder.events.length})
            </h3>
            <div className="event-log">
              {selectedOrder.events.map((ev) => (
                <div
                  key={ev.seq}
                  className={`event-row ${
                    ev.status === "CANCELLED"
                      ? "cancelled"
                      : ev.status === "DELIVERED"
                        ? "delivered"
                        : ""
                  }`}
                >
                  <div className="between">
                    <strong>
                      #{ev.seq} · {ev.event_type === "PAYMENT" ? "Payment" : statusLabel(ev.status)}
                    </strong>
                    <span className="muted tabular">
                      {new Date(ev.created_at).toLocaleTimeString()}
                    </span>
                  </div>
                  <div className="muted">{ev.message}</div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {showCancelConfirm && selectedOrder && (
        <ConfirmDialog
          title={cancelThenFindFaster ? "Cancel and find a faster option?" : "Cancel this order?"}
          description={
            (cancelThenFindFaster
              ? `Cancel your order from ${selectedOrder.restaurant_name} (${formatINR(selectedOrder.total)}) and ask Genie for a faster safe alternative?`
              : `Cancel your order from ${selectedOrder.restaurant_name} (${formatINR(selectedOrder.total)})? This action cannot be undone.`) +
            (cancelRemainingSec !== null && cancelRemainingSec > 0
              ? ` (${formatCountdownClock(cancelRemainingSec)} left to cancel)`
              : "")
          }
          confirmLabel={cancelThenFindFaster ? "Cancel & find faster" : "Cancel order"}
          cancelLabel="Keep order"
          danger
          busy={cancelling}
          onConfirm={handleCancelConfirm}
          onCancel={() => {
            setShowCancelConfirm(false);
            setCancelThenFindFaster(false);
          }}
        />
      )}
    </div>
  );
}
