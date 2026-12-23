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

interface OrdersPanelProps {
  token: string;
  orders: OrderResponse[];
  selectedOrderId: string | null;
  onSelectOrder: (orderId: string) => void;
  onOrderUpdated: (order: OrderResponse) => void;
  onRefreshOrders: () => Promise<void>;
  onReorderDish: (dishId: string, quantity: number) => Promise<void>;
}

export function OrdersPanel({
  token,
  orders,
  selectedOrderId,
  onSelectOrder,
  onOrderUpdated,
  onRefreshOrders,
  onReorderDish,
}: OrdersPanelProps) {
  const [streamState, setStreamState] = useState<"idle" | "live" | "reconnecting" | "done">("idle");
  const [cancelling, setCancelling] = useState(false);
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
    let reconnectTimer: number | undefined;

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
              if (reason === "terminal") {
                setStreamState("done");
              } else {
                setStreamState("reconnecting");
                reconnectTimer = window.setTimeout(() => void connectLoop(), 1200);
              }
            },
          },
          controller.signal,
        );
      } catch {
        if (!active || controller.signal.aborted) return;
        setStreamState("reconnecting");
        // Reconcile authoritative snapshot on reconnect failure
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
      active = false;
      controller.abort();
      if (reconnectTimer !== undefined) {
        window.clearTimeout(reconnectTimer);
      }
    };
  }, [token, selectedOrder?.id, selectedOrder?.status, onOrderUpdated]);

  async function handleCancel() {
    if (!selectedOrder) return;
    setCancelling(true);
    setError(null);
    setInfo(null);
    try {
      const updated = await api.cancelOrder(token, selectedOrder.id, "Cancelled by user");
      onOrderUpdated(reconcileOrderSnapshot(selectedOrder, updated));
      setInfo("Order cancelled.");
    } catch (err) {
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
      <div className="card">
        <h2 style={{ marginTop: 0 }}>Orders</h2>
        <p className="muted">No orders yet. Place your first safe order via Genie or Browse Menu.</p>
      </div>
    );
  }

  const activeIdx = selectedOrder ? ORDER_STEPS.indexOf(selectedOrder.status) : -1;

  return (
    <div className="orders-layout">
      <div className="card" style={{ display: "flex", flexDirection: "column", gap: "0.55rem" }}>
        <div className="between">
          <h2 style={{ margin: 0, fontSize: "1.05rem" }}>Order history</h2>
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => onRefreshOrders()}>
            Refresh
          </button>
        </div>
        {orders.map((o) => (
          <button
            key={o.id}
            type="button"
            className={`order-row ${selectedOrder?.id === o.id ? "selected" : ""}`}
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
              <span>{o.items.length} item(s)</span>
              <strong>{formatINR(o.total)}</strong>
            </div>
          </button>
        ))}
      </div>

      {selectedOrder && (
        <div className="card" style={{ display: "flex", flexDirection: "column", gap: "0.85rem" }}>
          <div className="between">
            <div>
              <h2 style={{ margin: 0, fontSize: "1.15rem" }}>{selectedOrder.restaurant_name}</h2>
              <div className="muted mono">
                {selectedOrder.id} · v{selectedOrder.version}
              </div>
            </div>
            <div className="row">
              <span
                className={`badge ${
                  streamState === "live"
                    ? "badge-ok"
                    : streamState === "reconnecting"
                      ? "badge-warn"
                      : "badge-neutral"
                }`}
              >
                {streamState === "live"
                  ? "Live SSE"
                  : streamState === "reconnecting"
                    ? "Reconnecting…"
                    : streamState === "done"
                      ? "Finalized"
                      : "Idle"}
              </span>
            </div>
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

          <div style={{ borderTop: "1px solid var(--border)", paddingTop: "0.65rem" }}>
            <h3 style={{ margin: "0 0 0.45rem", fontSize: "0.95rem" }}>Items</h3>
            {selectedOrder.items.map((item) => (
              <div key={item.id} className="between" style={{ padding: "0.18rem 0" }}>
                <span>
                  {item.quantity} × {item.dish_name}
                </span>
                <strong>{formatINR(item.line_total)}</strong>
              </div>
            ))}
            <div className="between" style={{ marginTop: "0.45rem", paddingTop: "0.45rem", borderTop: "1px dashed var(--border)" }}>
              <strong>Total</strong>
              <strong style={{ fontSize: "1.1rem" }}>{formatINR(selectedOrder.total)}</strong>
            </div>
          </div>

          <div className="row">
            {selectedOrder.can_cancel && (
              <button
                type="button"
                className="btn btn-danger btn-sm"
                disabled={cancelling}
                onClick={handleCancel}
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
              {reordering ? "Checking policy…" : "Reorder (policy checked)"}
            </button>
          </div>

          <div>
            <h3 style={{ margin: "0 0 0.45rem", fontSize: "0.95rem" }}>
              Event timeline ({selectedOrder.events.length} deduplicated)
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
                    <span className="muted">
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
    </div>
  );
}
