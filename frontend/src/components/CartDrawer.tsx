import { useState } from "react";
import { api, ApiError } from "../lib/api";
import { formatINR } from "../lib/events";
import type { CartResponse, MenuDishItem } from "../types/api";

interface CartDrawerProps {
  token: string;
  cart: CartResponse | null;
  busy: boolean;
  onRefreshCart: () => Promise<void>;
  onCartUpdated: (cart: CartResponse) => void;
  onOpenPreview: () => Promise<void>;
}

export function CartDrawer({
  token,
  cart,
  busy,
  onRefreshCart,
  onCartUpdated,
  onOpenPreview,
}: CartDrawerProps) {
  const [mutatingId, setMutatingId] = useState<string | null>(null);
  const [swapTarget, setSwapTarget] = useState<string | null>(null);
  const [swapOptions, setSwapOptions] = useState<MenuDishItem[]>([]);
  const [error, setError] = useState<string | null>(null);

  async function handleQty(itemId: string, nextQty: number) {
    if (!cart) return;
    setMutatingId(itemId);
    setError(null);
    try {
      const updated =
        nextQty <= 0
          ? await api.removeCartItem(token, itemId, cart.version)
          : await api.updateCartItem(token, itemId, nextQty, cart.version);
      onCartUpdated(updated);
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        setError("Cart changed in another tab. Synced latest state.");
        await onRefreshCart();
      } else {
        setError(err instanceof ApiError ? err.message : "Could not update cart item.");
      }
    } finally {
      setMutatingId(null);
    }
  }

  async function openSwap(itemId: string) {
    if (!cart || !cart.restaurant_id) return;
    if (swapTarget === itemId) {
      setSwapTarget(null);
      return;
    }
    setError(null);
    try {
      const menu = await api.getMenu(token, cart.restaurant_id);
      setSwapOptions(menu.dishes.filter((d) => d.eligible));
      setSwapTarget(itemId);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load swap options.");
    }
  }

  async function applySwap(itemId: string, newDishId: string) {
    if (!cart) return;
    setMutatingId(itemId);
    setError(null);
    try {
      const updated = await api.swapCartItem(token, itemId, newDishId, undefined, cart.version);
      onCartUpdated(updated);
      setSwapTarget(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        setError("Cart changed in another tab. Synced latest state.");
        await onRefreshCart();
      } else {
        setError(err instanceof ApiError ? err.message : "Swap blocked by policy.");
      }
    } finally {
      setMutatingId(null);
    }
  }

  const budgetLimit = cart?.constraints.active_budget ?? cart?.constraints.profile_budget ?? null;
  const overBudget = budgetLimit !== null && cart ? cart.subtotal > budgetLimit : false;

  return (
    <aside className="cart-panel" aria-label="Cart summary">
      <div className="card" style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
        <div className="between">
          <h2 style={{ margin: 0, fontSize: "1.05rem" }}>Your cart</h2>
          {cart && (
            <span className="badge badge-neutral mono">v{cart.version}</span>
          )}
        </div>

        {cart && (
          <div className="row">
            <span className="badge badge-ok">{cart.constraints.effective_diet}</span>
            {cart.constraints.effective_allergens.map((a) => (
              <span key={a} className="badge badge-warn">
                No {a}
              </span>
            ))}
            {budgetLimit !== null && (
              <span className={`badge ${overBudget ? "badge-danger" : "badge-neutral"}`}>
                Cap {formatINR(budgetLimit)}
              </span>
            )}
          </div>
        )}

        {error && (
          <div className="banner banner-warn" role="alert">
            <span>{error}</span>
          </div>
        )}

        {cart && cart.warnings.length > 0 && (
          <div className="banner banner-warn">
            <span>{cart.warnings.join(" · ")}</span>
          </div>
        )}

        {!cart || cart.items.length === 0 ? (
          <p className="muted" style={{ margin: "0.5rem 0" }}>
            Your cart is empty. Ask Genie or browse the menu to add safe dishes.
          </p>
        ) : (
          <>
            <p className="muted" style={{ margin: 0 }}>
              From <strong>{cart.restaurant_name}</strong>
              {cart.eta_minutes ? ` · ~${cart.eta_minutes} min` : ""}
            </p>

            <div style={{ display: "flex", flexDirection: "column", gap: "0.65rem" }}>
              {cart.items.map((item) => (
                <div key={item.id} className="cart-item">
                  <div className="between">
                    <strong style={{ fontSize: "0.9rem" }}>{item.name}</strong>
                    <span>{formatINR(item.line_total)}</span>
                  </div>
                  <div className="qty-row">
                    <div className="qty-stepper">
                      <button
                        type="button"
                        aria-label={`Decrease quantity of ${item.name}`}
                        disabled={mutatingId === item.id}
                        onClick={() => handleQty(item.id, item.quantity - 1)}
                      >
                        −
                      </button>
                      <span>{item.quantity}</span>
                      <button
                        type="button"
                        aria-label={`Increase quantity of ${item.name}`}
                        disabled={mutatingId === item.id}
                        onClick={() => handleQty(item.id, item.quantity + 1)}
                      >
                        +
                      </button>
                    </div>
                    <div className="row">
                      <button
                        type="button"
                        className="btn btn-ghost btn-sm"
                        disabled={mutatingId === item.id}
                        onClick={() => openSwap(item.id)}
                      >
                        Swap
                      </button>
                      <button
                        type="button"
                        className="btn btn-ghost btn-sm"
                        style={{ color: "var(--danger)" }}
                        disabled={mutatingId === item.id}
                        onClick={() => handleQty(item.id, 0)}
                      >
                        Remove
                      </button>
                    </div>
                  </div>
                  {swapTarget === item.id && (
                    <div className="card" style={{ padding: "0.5rem", background: "var(--bg)" }}>
                      <div className="muted" style={{ marginBottom: "0.35rem" }}>
                        Atomic swap (safe dishes only):
                      </div>
                      <div style={{ display: "flex", flexDirection: "column", gap: "0.25rem", maxHeight: "140px", overflowY: "auto" }}>
                        {swapOptions
                          .filter((d) => d.id !== item.dish_id)
                          .map((opt) => (
                            <button
                              key={opt.id}
                              type="button"
                              className="btn btn-sm between"
                              style={{ width: "100%" }}
                              onClick={() => applySwap(item.id, opt.id)}
                            >
                              <span>{opt.name}</span>
                              <span>{formatINR(opt.price)}</span>
                            </button>
                          ))}
                      </div>
                    </div>
                  )}
                </div>
              ))}
            </div>

            <div style={{ borderTop: "1px solid var(--border)", paddingTop: "0.65rem" }}>
              <div className="between" style={{ marginBottom: "0.65rem" }}>
                <strong>Subtotal</strong>
                <strong style={{ fontSize: "1.1rem" }}>{formatINR(cart.subtotal)}</strong>
              </div>
              {cart.subtotal > 2000 && (
                <div className="banner banner-warn" style={{ marginBottom: "0.6rem" }}>
                  <span>Orders over ₹2,000 require an extra high-value approval step.</span>
                </div>
              )}
              <button
                type="button"
                className="btn btn-primary btn-block"
                disabled={busy || overBudget}
                onClick={() => onOpenPreview()}
              >
                {busy ? "Loading quote…" : overBudget ? "Over budget cap" : "Review checkout quote"}
              </button>
            </div>
          </>
        )}

        <button
          type="button"
          className="btn btn-ghost btn-sm"
          onClick={() => onRefreshCart()}
          disabled={busy}
        >
          Sync latest cart
        </button>
      </div>
    </aside>
  );
}
