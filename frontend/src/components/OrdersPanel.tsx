import { useEffect, useRef, useState } from "react";
import { api, ApiError, streamOrderEvents } from "../lib/api";
import {
  formatINR,
  mergeOrderEvents,
  ORDER_STEPS,
  reconcileOrderSnapshot,
  statusLabel,
  TERMINAL_ORDER_STATUSES,
} from "../lib/events";
import type { OrderResponse } from "../types/api";
import { ConfirmDialog } from "./ConfirmDialog";
import {
  IconCompass,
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
  onRegisterStreamAbort?: (abortFn: ((graceful?: boolean) => void) | null) => void;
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
  onRegisterStreamAbort,
}: OrdersPanelProps) {
  const [streamState, setStreamState] = useState<"idle" | "live" | "reconnecting" | "done">("idle");
  const [cancelling, setCancelling] = useState(false);
  const [showCancelConfirm, setShowCancelConfirm] = useState(false);
  const [reordering, setReordering] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const selectedRef = useRef<OrderResponse | null>(null);

  const selectedOrder =
    orders.find((o) => o.id === selectedOrderId) ?? orders[0] ?? null;

  useEffect(() => {
    selectedRef.current = selectedOrder;
  }, [selectedOrder]);

  useEffect(() => {
    if (!selectedOrder) {
      setStreamState("idle");
      return;
    }
    if (TERMINAL_ORDER_STATUSES.has(selectedOrder.status)) {
      setStreamState("done");
      return;
    }

    const controller = new AbortController();
    let active = true;
    let gracefulClosing = false;
    let reconnectTimer: number | undefined;
    let safetyAbortTimer: number | undefined;

    function abortStream(graceful = false) {
      active = false;
      if (reconnectTimer !== undefined) {
        window.clearTimeout(reconnectTimer);
        reconnectTimer = undefined;
      }
      if (graceful) {
        gracefulClosing = true;
        if (safetyAbortTimer === undefined && !controller.signal.aborted) {
          // Server closes stream on session revocation; safety abort only if network hangs.
          safetyAbortTimer = window.setTimeout(() => {
            if (!controller.signal.aborted) controller.abort();
          }, 3000);
        }
        return;
      }
      if (safetyAbortTimer !== undefined) {
        window.clearTimeout(safetyAbortTimer);
        safetyAbortTimer = undefined;
      }
      if (!controller.signal.aborted) {
        controller.abort();
      }
    }

    onRegisterStreamAbort?.(abortStream);

    async function connectLoop() {
      const current = selectedRef.current;
      if (!active || !current) return;
      const lastSeq = current.events.reduce((max, ev) => Math.max(max, ev.seq), 0);

      try {
        setStreamState("live");
        await streamOrderEvents(
          token,
          current.id,
          lastSeq,
          {
            onSnapshot: (snapshot) => {
              if (!active) return;
              const merged = reconcileOrderSnapshot(selectedRef.current, snapshot);
              selectedRef.current = merged;
              onOrderUpdated(merged);
            },
            onEvent: (ev) => {
              if (!active || !selectedRef.current) return;
              const nextEvents = mergeOrderEvents(selectedRef.current.events, [ev]);
              const next: OrderResponse = {
                ...selectedRef.current,
                events: nextEvents,
              };
              selectedRef.current = next;
              onOrderUpdated(next);
            },
            onDone: (reason) => {
              if (!active) return;
              if (reason === "terminal" || reason === "unauthorized") {
                setStreamState("done");
              } else {
                setStreamState("reconnecting");
                reconnectTimer = window.setTimeout(() => void connectLoop(), 1200);
              }
            },
          },
          controller.signal,
        );
        if (safetyAbortTimer !== undefined) {
          window.clearTimeout(safetyAbortTimer);
          safetyAbortTimer = undefined;
        }
      } catch {
        if (safetyAbortTimer !== undefined) {
          window.clearTimeout(safetyAbortTimer);
          safetyAbortTimer = undefined;
        }
        if (!active || controller.signal.aborted) return;
        setStreamState("reconnecting");
        try {
          const fresh = await api.getOrder(token, current.id);
          if (active) {
            const merged = reconcileOrderSnapshot(selectedRef.current, fresh);
            selectedRef.current = merged;
            onOrderUpdated(merged);
          }
        } catch {
          // retry loop below
        }
        if (active && selectedRef.current && !TERMINAL_ORDER_STATUSES.has(selectedRef.current.status)) {
          reconnectTimer = window.setTimeout(() => void connectLoop(), 2500);
        }
      }
    }

    void connectLoop();

    return () => {
      onRegisterStreamAbort?.(null);
      if (!gracefulClosing) {
        abortStream(false);
      }
    };
  }, [token, selectedOrder?.id, selectedOrder?.status, onOrderUpdated, onRegisterStreamAbort]);

  async function handleCancelConfirm() {
    if (!selectedOrder) return;
    setCancelling(true);
    setError(null);
    setInfo(null);
    try {
      const updated = await api.cancelOrder(token, selectedOrder.id, "Cancelled by user");
      onOrderUpdated(reconcileOrderSnapshot(selectedOrder, updated));
      setShowCancelConfirm(false);
    } catch (err) {
      setShowCancelConfirm(false);
      setError(err instanceof ApiError ? err.message : "Could not cancel order.");
      await onRefreshOrders();
    } finally {
      setCancelling(false);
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
    } catch (err) {
      setError(
        err instanceof ApiError
          ? `Policy re-check blocked reorder: ${err.message}`
          : "Could not reorder items.",
      );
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
            onClick={() => onSelectOrder(o.id)}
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
            </div>
            <span
              className={`stream-pill ${streamState}`}
              role="status"
              aria-live="polite"
            >
              <span className="stream-dot" aria-hidden="true" />
              {streamState === "live"
                ? "Live"
                : streamState === "reconnecting"
                  ? "Reconnecting…"
                  : streamState === "done"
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
            <div className="between quote-total-row">
              <strong>Total</strong>
              <strong className="tabular quote-total-val">{formatINR(selectedOrder.total)}</strong>
            </div>
          </div>

          <div className="row">
            {selectedOrder.can_cancel && (
              <button
                type="button"
                className="btn btn-danger btn-sm"
                disabled={cancelling}
                onClick={() => setShowCancelConfirm(true)}
              >
                {cancelling ? "Cancelling…" : "Cancel order"}
              </button>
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
                      #{ev.seq} · {statusLabel(ev.status)}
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
          title="Cancel this order?"
          description={`Cancel your order from ${selectedOrder.restaurant_name} (${formatINR(selectedOrder.total)})? This action cannot be undone.`}
          confirmLabel="Cancel order"
          cancelLabel="Keep order"
          danger
          busy={cancelling}
          onConfirm={handleCancelConfirm}
          onCancel={() => setShowCancelConfirm(false)}
        />
      )}
    </div>
  );
}
