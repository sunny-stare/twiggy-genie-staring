import { useEffect, useRef, useState } from "react";
import { api, ApiError, streamOrderEvents } from "../lib/api";
import {
  mergeOrderEvents,
  reconcileOrderSnapshot,
  TERMINAL_ORDER_STATUSES,
} from "../lib/events";
import type { OrderResponse } from "../types/api";

export type OrderStreamState = "idle" | "live" | "reconnecting" | "done";

interface UseOrderEventStreamOptions {
  token: string;
  order: OrderResponse | null;
  onOrderUpdated: (order: OrderResponse) => void;
  onRegisterStreamAbort?: (abortFn: ((graceful?: boolean) => void) | null) => void;
  enabled?: boolean;
}

/**
 * Maintains a single owner-scoped SSE connection (`GET /api/orders/{id}/stream`)
 * with monotonic `after_seq` deduplication, reconnect fallback, and graceful
 * logout-revocation closing (prevents Chromium `ERR_ABORTED` noise).
 */
export function useOrderEventStream({
  token,
  order,
  onOrderUpdated,
  onRegisterStreamAbort,
  enabled = true,
}: UseOrderEventStreamOptions): OrderStreamState {
  const [streamState, setStreamState] = useState<OrderStreamState>("idle");
  const orderRef = useRef<OrderResponse | null>(order);
  const onOrderUpdatedRef = useRef(onOrderUpdated);
  const onRegisterAbortRef = useRef(onRegisterStreamAbort);

  useEffect(() => {
    orderRef.current = order;
  }, [order]);

  useEffect(() => {
    onOrderUpdatedRef.current = onOrderUpdated;
  }, [onOrderUpdated]);

  useEffect(() => {
    onRegisterAbortRef.current = onRegisterStreamAbort;
  }, [onRegisterStreamAbort]);

  const orderId = order?.id ?? null;
  const orderStatus = order?.status ?? null;

  useEffect(() => {
    if (!enabled) {
      setStreamState("idle");
      return;
    }
    if (!orderId || !orderStatus) {
      setStreamState("idle");
      return;
    }
    if (TERMINAL_ORDER_STATUSES.has(orderStatus)) {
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

    onRegisterAbortRef.current?.(abortStream);

    async function connectLoop() {
      const current = orderRef.current;
      if (!active || !current || current.id !== orderId) return;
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
              const merged = reconcileOrderSnapshot(orderRef.current, snapshot);
              orderRef.current = merged;
              onOrderUpdatedRef.current(merged);
            },
            onEvent: (ev) => {
              if (!active || !orderRef.current) return;
              const nextEvents = mergeOrderEvents(orderRef.current.events, [ev]);
              const next: OrderResponse = {
                ...orderRef.current,
                events: nextEvents,
              };
              orderRef.current = next;
              onOrderUpdatedRef.current(next);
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
      } catch (err) {
        if (safetyAbortTimer !== undefined) {
          window.clearTimeout(safetyAbortTimer);
          safetyAbortTimer = undefined;
        }
        if (!active || controller.signal.aborted) return;
        if (err instanceof ApiError && err.status === 401) {
          setStreamState("idle");
          return;
        }
        setStreamState("reconnecting");
        try {
          const fresh = await api.getOrder(token, current.id);
          if (active) {
            const merged = reconcileOrderSnapshot(orderRef.current, fresh);
            orderRef.current = merged;
            onOrderUpdatedRef.current(merged);
          }
        } catch (fetchErr) {
          if (fetchErr instanceof ApiError && fetchErr.status === 401) {
            setStreamState("idle");
            return;
          }
          // retry loop below
        }
        if (
          active &&
          orderRef.current &&
          !TERMINAL_ORDER_STATUSES.has(orderRef.current.status)
        ) {
          reconnectTimer = window.setTimeout(() => void connectLoop(), 2500);
        }
      }
    }

    void connectLoop();

    return () => {
      onRegisterAbortRef.current?.(null);
      if (!gracefulClosing) {
        abortStream(false);
      }
    };
  }, [enabled, token, orderId, orderStatus]);

  return streamState;
}
