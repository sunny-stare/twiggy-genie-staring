import { useMemo, useState } from "react";
import { api, ApiError } from "../lib/api";
import { formatINR } from "../lib/events";
import { formatEtaLabel, humanizeAllergen, humanizeDiet } from "../lib/format";
import type { CartResponse, MenuDishItem } from "../types/api";
import {
  IconBag,
  IconCompass,
  IconRefresh,
  IconRepeat,
  IconSearch,
  IconShield,
  IconSparkles,
  IconTrash,
  IconX,
} from "./Icons";

interface CartDrawerProps {
  token: string;
  cart: CartResponse | null;
  busy: boolean;
  onRefreshCart: () => Promise<void>;
  onCartUpdated: (cart: CartResponse) => void;
  onOpenPreview: () => Promise<void>;
  onGoToGenie?: () => void;
  onGoToMenu?: () => void;
  onEditProfile?: () => void;
}

export function CartDrawer({
  token,
  cart,
  busy,
  onRefreshCart,
  onCartUpdated,
  onOpenPreview,
  onGoToGenie,
  onGoToMenu,
  onEditProfile,
}: CartDrawerProps) {
  const [mutatingId, setMutatingId] = useState<string | null>(null);
  const [swapTarget, setSwapTarget] = useState<string | null>(null);
  const [swapOptions, setSwapOptions] = useState<MenuDishItem[]>([]);
  const [swapQuery, setSwapQuery] = useState("");
  const [swapLoading, setSwapLoading] = useState(false);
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
      if (
        err instanceof ApiError &&
        (err.code === "CART_VERSION_CONFLICT" || err.code === "VERSION_CONFLICT")
      ) {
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
      setSwapQuery("");
      return;
    }
    setSwapLoading(true);
    setSwapQuery("");
    setError(null);
    try {
      const menu = await api.getMenu(token, cart.restaurant_id);
      setSwapOptions(menu.dishes.filter((d) => d.eligible));
      setSwapTarget(itemId);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load swap options.");
    } finally {
      setSwapLoading(false);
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
      setSwapQuery("");
    } catch (err) {
      if (
        err instanceof ApiError &&
        (err.code === "CART_VERSION_CONFLICT" || err.code === "VERSION_CONFLICT")
      ) {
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
  const overBudgetDelta =
    budgetLimit !== null && cart && cart.subtotal > budgetLimit
      ? cart.subtotal - budgetLimit
      : 0;
  const overBudget = overBudgetDelta > 0;

  const filteredSwapOptions = useMemo(() => {
    const q = swapQuery.trim().toLowerCase();
    return swapOptions.filter((d) => {
      if (!q) return true;
      return d.name.toLowerCase().includes(q) || d.veg_type.toLowerCase().includes(q);
    });
  }, [swapOptions, swapQuery]);

  return (
    <aside className="cart-panel" aria-label="Cart summary">
      <div className="card cart-card">
        <div className="between">
          <div className="row" style={{ gap: "0.45rem" }}>
            <IconBag size={17} className="text-accent" />
            <h2 style={{ margin: 0, fontSize: "1.02rem" }}>Your cart</h2>
          </div>
          {cart && (
            <span className="badge badge-neutral mono">v{cart.version}</span>
          )}
        </div>

        {cart && (
          <div className="row" style={{ gap: "0.35rem" }}>
            <span className="badge badge-ok">
              {humanizeDiet(cart.constraints.effective_diet)}
            </span>
            {cart.constraints.effective_allergens.map((a) => (
              <span key={a} className="badge badge-warn">
                No {humanizeAllergen(a)}
              </span>
            ))}
            {budgetLimit !== null && (
              <span className={`badge ${overBudget ? "badge-danger" : "badge-neutral"} tabular`}>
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
          <div className="cart-empty">
            <div className="cart-empty-icon">
              <IconBag size={20} />
            </div>
            <p className="muted" style={{ margin: 0 }}>
              Your cart is empty. Pick safe dishes manually or let Genie build a meal within your
              budget.
            </p>
            <div className="cart-empty-actions">
              {onGoToGenie && (
                <button type="button" className="btn btn-primary btn-sm" onClick={onGoToGenie}>
                  <IconSparkles size={14} />
                  Ask Genie
                </button>
              )}
              {onGoToMenu && (
                <button type="button" className="btn btn-sm" onClick={onGoToMenu}>
                  <IconCompass size={14} />
                  Browse Menu
                </button>
              )}
            </div>
          </div>
        ) : (
          <>
            <p className="muted cart-restaurant-line">
              From <strong>{cart.restaurant_name}</strong>
              {cart.eta_minutes ? ` · ${formatEtaLabel(cart.eta_minutes)}` : ""}
            </p>

            <div className="cart-items-list">
              {cart.items.map((item) => (
                <div key={item.id} className="cart-item">
                  <div className="between">
                    <strong className="cart-item-name">{item.name}</strong>
                    <span className="tabular cart-item-price">
                      {formatINR(item.line_total)}
                    </span>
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
                    <div className="row" style={{ gap: "0.25rem" }}>
                      <button
                        type="button"
                        className="btn btn-ghost btn-sm"
                        disabled={mutatingId === item.id || swapLoading}
                        onClick={() => openSwap(item.id)}
                      >
                        <IconRepeat size={13} />
                        Swap
                      </button>
                      <button
                        type="button"
                        className="btn btn-ghost btn-sm cart-remove-btn"
                        aria-label={`Remove ${item.name}`}
                        disabled={mutatingId === item.id}
                        onClick={() => handleQty(item.id, 0)}
                      >
                        <IconTrash size={13} />
                      </button>
                    </div>
                  </div>
                  {swapTarget === item.id && (
                    <div className="swap-picker">
                      <div className="between" style={{ marginBottom: "0.35rem" }}>
                        <span className="muted" style={{ fontSize: "0.78rem", fontWeight: 600 }}>
                          Safe alternatives
                        </span>
                        <button
                          type="button"
                          className="icon-btn icon-btn-ghost"
                          style={{ height: 24, padding: "0 0.25rem" }}
                          aria-label="Close swap picker"
                          onClick={() => setSwapTarget(null)}
                        >
                          <IconX size={13} />
                        </button>
                      </div>
                      <div className="search-input-wrap" style={{ marginBottom: "0.4rem" }}>
                        <IconSearch size={13} className="search-input-icon" />
                        <input
                          className="input search-input swap-search"
                          value={swapQuery}
                          onChange={(e) => setSwapQuery(e.target.value)}
                          placeholder="Filter dishes…"
                          aria-label="Filter swap options"
                        />
                      </div>
                      <div className="swap-list">
                        {filteredSwapOptions.filter((d) => d.id !== item.dish_id).length === 0 ? (
                          <span className="muted" style={{ fontSize: "0.78rem" }}>
                            No safe alternatives match.
                          </span>
                        ) : (
                          filteredSwapOptions
                            .filter((d) => d.id !== item.dish_id)
                            .map((opt) => (
                              <button
                                key={opt.id}
                                type="button"
                                className="btn btn-sm between swap-option"
                                disabled={mutatingId === item.id}
                                onClick={() => applySwap(item.id, opt.id)}
                              >
                                <span className="swap-option-name">{opt.name}</span>
                                <span className="tabular">{formatINR(opt.price)}</span>
                              </button>
                            ))
                        )}
                      </div>
                    </div>
                  )}
                </div>
              ))}
            </div>

            <div className="cart-summary-footer">
              <div className="between" style={{ marginBottom: "0.6rem" }}>
                <strong>Subtotal</strong>
                <strong className="tabular cart-subtotal">{formatINR(cart.subtotal)}</strong>
              </div>

              {overBudget && (
                <div className="banner banner-error" style={{ marginBottom: "0.55rem", flexDirection: "column", gap: "0.35rem" }}>
                  <span className="tabular">
                    <strong>{formatINR(overBudgetDelta)}</strong> over your{" "}
                    <strong>{formatINR(budgetLimit)}</strong> budget cap.
                  </span>
                  {onEditProfile && (
                    <button
                      type="button"
                      className="btn btn-ghost btn-sm"
                      style={{ paddingLeft: 0, color: "var(--danger)" }}
                      onClick={onEditProfile}
                    >
                      Adjust budget cap
                    </button>
                  )}
                </div>
              )}

              {cart.subtotal > 2000 && (
                <div className="banner banner-warn" style={{ marginBottom: "0.55rem" }}>
                  <IconShield size={15} style={{ flexShrink: 0, marginTop: "0.1rem" }} />
                  <span>Orders over ₹2,000 require an extra high-value approval step.</span>
                </div>
              )}

              <button
                type="button"
                className="btn btn-primary btn-block"
                disabled={busy || overBudget}
                onClick={() => onOpenPreview()}
              >
                {busy
                  ? "Loading quote…"
                  : overBudget
                    ? `Remove ${formatINR(overBudgetDelta)} to checkout`
                    : "Review checkout quote"}
              </button>
            </div>
          </>
        )}

        <button
          type="button"
          className="btn btn-ghost btn-sm cart-sync-btn"
          onClick={() => onRefreshCart()}
          disabled={busy}
        >
          <IconRefresh size={13} />
          Sync latest cart
        </button>
      </div>
    </aside>
  );
}
