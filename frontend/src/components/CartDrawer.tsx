import { PriceDetails } from "./PriceDetails";
import { useMemo, useState } from "react";
import { api, ApiError } from "../lib/api";
import { formatINR } from "../lib/events";
import { formatEtaLabel, formatSpice, humanizeAllergen, humanizeDiet } from "../lib/format";
import type {
  CartResponse,
  CartSwapAlternative,
  SwapGoal,
} from "../types/api";
import { ConfirmDialog } from "./ConfirmDialog";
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
  const [swapGoal, setSwapGoal] = useState<SwapGoal>("cheaper");
  const [swapOptions, setSwapOptions] = useState<CartSwapAlternative[]>([]);
  const [swapQuery, setSwapQuery] = useState("");
  const [swapLoading, setSwapLoading] = useState(false);
  const [confirmClear, setConfirmClear] = useState(false);
  const [clearing, setClearing] = useState(false);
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
        (err.code === "STALE_CART_VERSION" ||
          err.code === "CART_VERSION_CONFLICT" ||
          err.code === "VERSION_CONFLICT")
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

  async function loadSwapGoal(itemId: string, goal: SwapGoal) {
    setSwapLoading(true);
    setSwapGoal(goal);
    setError(null);
    try {
      const resp = await api.getCartSwapAlternatives(token, itemId, goal, 6);
      setSwapOptions(resp.alternatives);
      setSwapTarget(itemId);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load swap options.");
    } finally {
      setSwapLoading(false);
    }
  }

  async function openSwap(itemId: string, goal: SwapGoal = "cheaper", forceOpen = false) {
    if (!cart || !cart.restaurant_id) return;
    if (!forceOpen && swapTarget === itemId && goal === swapGoal) {
      setSwapTarget(null);
      setSwapQuery("");
      return;
    }
    setSwapQuery("");
    await loadSwapGoal(itemId, goal);
  }

  async function handleClearCart() {
    if (!cart) return;
    setClearing(true);
    setError(null);
    try {
      const updated = await api.clearCart(token, cart.version);
      onCartUpdated(updated);
      setSwapTarget(null);
      setConfirmClear(false);
    } catch (err) {
      if (
        err instanceof ApiError &&
        (err.code === "STALE_CART_VERSION" ||
          err.code === "CART_VERSION_CONFLICT" ||
          err.code === "VERSION_CONFLICT")
      ) {
        setError("Cart changed in another tab. Synced latest state.");
        await onRefreshCart();
        setConfirmClear(false);
      } else {
        setError(err instanceof ApiError ? err.message : "Could not clear cart.");
      }
    } finally {
      setClearing(false);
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
        (err.code === "STALE_CART_VERSION" ||
          err.code === "CART_VERSION_CONFLICT" ||
          err.code === "VERSION_CONFLICT")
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
  const total = cart?.total ?? cart?.subtotal ?? 0;
  const overBudgetDelta = budgetLimit === null ? 0 : Math.max(0, total - budgetLimit);
  const atStrictLimit = Boolean(cart?.constraints.active_budget_strict && total === budgetLimit);
  const overBudget = Boolean(cart?.item_count && (overBudgetDelta > 0 || atStrictLimit));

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
            <div className="row" style={{ gap: "0.35rem" }}>
              {cart.items.length > 0 && (
                <button
                  type="button"
                  className="btn btn-ghost btn-sm cart-clear-btn"
                  disabled={busy || clearing}
                  onClick={() => setConfirmClear(true)}
                  aria-label="Clear cart"
                >
                  <IconTrash size={12} />
                  Clear
                </button>
              )}
              <span className="badge badge-neutral mono">v{cart.version}</span>
            </div>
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
                          Smart safe swaps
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
                      <div className="swap-goals" role="group" aria-label="Swap ranking goal">
                        {(["cheaper", "milder", "faster"] as const).map((goal) => (
                          <button
                            key={goal}
                            type="button"
                            className={`swap-goal-pill${swapGoal === goal ? " active" : ""}`}
                            aria-pressed={swapGoal === goal}
                            disabled={swapLoading}
                            onClick={() => void loadSwapGoal(item.id, goal)}
                          >
                            {goal === "cheaper"
                              ? "Cheaper"
                              : goal === "milder"
                                ? "Milder"
                                : "Faster"}
                          </button>
                        ))}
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
                        {filteredSwapOptions.length === 0 ? (
                          <span className="muted" style={{ fontSize: "0.78rem" }}>
                            No safe alternatives match.
                          </span>
                        ) : (
                          filteredSwapOptions.map((opt) => (
                            <button
                              key={opt.dish_id}
                              type="button"
                              className="btn btn-sm swap-option swap-option-rich"
                              disabled={mutatingId === item.id}
                              onClick={() => applySwap(item.id, opt.dish_id)}
                            >
                              <div className="between" style={{ width: "100%", gap: "0.4rem" }}>
                                <span className="swap-option-name">{opt.name}</span>
                                <span className="tabular swap-option-price">
                                  {formatINR(opt.price)}
                                </span>
                              </div>
                              <div className="swap-option-meta">
                                <span>{opt.reason}</span>
                                {!opt.reason.toLowerCase().includes("spice") && (
                                  <span>· {formatSpice(opt.spice_level)}</span>
                                )}
                                {opt.price_delta < 0 && (
                                  <span className="swap-save-pill tabular">
                                    −{formatINR(-opt.price_delta)}
                                  </span>
                                )}
                                {overBudget && opt.fits_budget && (
                                  <span className="swap-fit-pill">Fits cap</span>
                                )}
                              </div>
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
              {cart.pricing && <PriceDetails subtotal={cart.subtotal} pricing={cart.pricing} />}
              <div className="between" style={{ marginBottom: "0.6rem" }}>
                <strong>Checkout total</strong>
                <strong className="tabular cart-subtotal">{formatINR(cart.total ?? cart.subtotal)}</strong>
              </div>

              {overBudget && (
                <div className="banner banner-error" style={{ marginBottom: "0.55rem", flexDirection: "column", gap: "0.35rem" }}>
                  <span className="tabular">
                    {atStrictLimit ? "Checkout must be below " : (
                      <><strong>{formatINR(overBudgetDelta)}</strong> over your{" "}</>
                    )}
                    <strong>{formatINR(budgetLimit)}</strong> budget cap.
                  </span>
                  <div className="row" style={{ gap: "0.4rem", flexWrap: "wrap" }}>
                    <button
                      type="button"
                      className="btn btn-sm"
                      disabled={swapLoading}
                      onClick={() => {
                        const priciest = [...cart.items].sort(
                          (a, b) => b.line_total - a.line_total,
                        )[0];
                        if (priciest) void openSwap(priciest.id, "cheaper", true);
                      }}
                    >
                      <IconRepeat size={13} />
                      Find cheaper swap
                    </button>
                    {onEditProfile && (
                      <button
                        type="button"
                        className="btn btn-ghost btn-sm"
                        style={{ paddingLeft: "0.3rem", color: "var(--danger)" }}
                        onClick={onEditProfile}
                      >
                        Adjust budget cap
                      </button>
                    )}
                  </div>
                </div>
              )}

              {(cart.total ?? cart.subtotal) > 2000 && (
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
                    ? (atStrictLimit ? "Adjust cart to checkout" : `Remove ${formatINR(overBudgetDelta)} to checkout`)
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

      {confirmClear && (
        <ConfirmDialog
          title="Clear your cart?"
          description="This removes all items from your cart. You can keep browsing or ask Genie for fresh picks."
          confirmLabel="Clear cart"
          danger
          busy={clearing}
          onConfirm={handleClearCart}
          onCancel={() => setConfirmClear(false)}
        />
      )}
    </aside>
  );
}
