import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useDialogFocus } from "./hooks/useDialogFocus";
import { useOrderEventStream } from "./hooks/useOrderEventStream";
import { AuthPanel } from "./components/AuthPanel";
import { CartDrawer } from "./components/CartDrawer";
import { ChatPanel, type PrefillPrompt } from "./components/ChatPanel";
import { ConstraintStrip } from "./components/ConstraintStrip";
import { DiscoveryPanel } from "./components/DiscoveryPanel";
import { GenieDrawer } from "./components/GenieDrawer";
import { GroupOrderPanel } from "./components/GroupOrderPanel";
import {
  BrandMark,
  IconBag,
  IconCompass,
  IconLogOut,
  IconReceipt,
  IconSparkles,
  IconUsers,
  IconX,
} from "./components/Icons";
import { OrdersPanel } from "./components/OrdersPanel";
import { ProfileModal } from "./components/ProfileModal";
import { QuoteModal } from "./components/QuoteModal";
import { RecommendationsCard } from "./components/RecommendationsCard";
import { ThemeToggle } from "./components/ThemeToggle";
import { api, ApiError } from "./lib/api";
import { reconcileOrderSnapshot, TERMINAL_ORDER_STATUSES } from "./lib/events";
import {
  applyResolvedTheme,
  getInitialThemeMode,
  resolveTheme,
  saveThemeMode,
  type ThemeMode,
} from "./lib/theme";
import type {
  AgentSessionResponse,
  CartResponse,
  OrderResponse,
  PreviewOrderResponse,
  ProfileResponse,
  RecommendationsResponse,
  TimeBucket,
} from "./types/api";

const TOKEN_STORAGE_KEY = "twiggy_genie_token";
const SESSION_STORAGE_KEY = "twiggy_genie_agent_session";
const MEMORY_HIDDEN_KEY = "twiggy_genie_memory_hidden";
const GROUP_INVITE_KEY = "twiggy_genie_pending_group";

type Tab = "chat" | "menu" | "group" | "orders";

export default function App() {
  const [token, setToken] = useState<string | null>(() => {
    try {
      return localStorage.getItem(TOKEN_STORAGE_KEY);
    } catch {
      return null;
    }
  });
  const [profile, setProfile] = useState<ProfileResponse | null>(null);
  const [cart, setCart] = useState<CartResponse | null>(null);
  const [orders, setOrders] = useState<OrderResponse[]>([]);
  const [recommendations, setRecommendations] = useState<RecommendationsResponse | null>(null);
  const [selectedDaypart, setSelectedDaypart] = useState<TimeBucket | undefined>(undefined);
  const [pendingGroupInvite, setPendingGroupInvite] = useState<string | null>(() => {
    try {
      const params = new URLSearchParams(window.location.search);
      const fromUrl = params.get("group");
      if (fromUrl) {
        sessionStorage.setItem(GROUP_INVITE_KEY, fromUrl);
        params.delete("group");
        const cleanQs = params.toString();
        window.history.replaceState(
          null,
          "",
          `${window.location.pathname}${cleanQs ? `?${cleanQs}` : ""}${window.location.hash}`,
        );
        return fromUrl;
      }
      return sessionStorage.getItem(GROUP_INVITE_KEY);
    } catch {
      return null;
    }
  });
  const [memoryHidden, setMemoryHidden] = useState<boolean>(() => {
    try {
      return localStorage.getItem(MEMORY_HIDDEN_KEY) === "1";
    } catch {
      return false;
    }
  });
  const [recentOrderIds, setRecentOrderIds] = useState<string[]>([]);
  const [selectedOrderId, setSelectedOrderId] = useState<string | null>(null);
  const [agentSession, setAgentSession] = useState<AgentSessionResponse | null>(null);
  const [preview, setPreview] = useState<PreviewOrderResponse | null>(null);
  const [tab, setTab] = useState<Tab>("chat");
  const [showProfile, setShowProfile] = useState(false);
  const [showCartSheet, setShowCartSheet] = useState(false);
  const [showGenieDrawer, setShowGenieDrawer] = useState(false);
  const [prefillPrompt, setPrefillPrompt] = useState<PrefillPrompt | null>(null);
  const [hydrating, setHydrating] = useState(false);
  const [previewBusy, setPreviewBusy] = useState(false);
  const [globalError, setGlobalError] = useState<string | null>(null);
  const activeStreamAbortRef = useRef<((graceful?: boolean) => void) | null>(null);
  const registerStreamAbort = useCallback((abortFn: ((graceful?: boolean) => void) | null) => {
    activeStreamAbortRef.current = abortFn;
  }, []);
  const closeCartSheet = useCallback(() => setShowCartSheet(false), []);
  const cartSheetRef = useDialogFocus<HTMLDivElement>({
    active: showCartSheet,
    onEscape: closeCartSheet,
  });
  const [themeMode, setThemeMode] = useState<ThemeMode>(() => getInitialThemeMode());
  const resolvedTheme = resolveTheme(themeMode);

  useEffect(() => {
    applyResolvedTheme(resolvedTheme);
    saveThemeMode(themeMode);
  }, [themeMode, resolvedTheme]);

  useEffect(() => {
    if (themeMode !== "auto") return;
    const id = window.setInterval(() => {
      applyResolvedTheme(resolveTheme("auto"));
    }, 60_000);
    return () => window.clearInterval(id);
  }, [themeMode]);

  const clearSession = useCallback(() => {
    try {
      localStorage.removeItem(TOKEN_STORAGE_KEY);
      localStorage.removeItem(SESSION_STORAGE_KEY);
      localStorage.removeItem(MEMORY_HIDDEN_KEY);
    } catch {
      // ignore storage failure
    }
    setToken(null);
    setProfile(null);
    setCart(null);
    setOrders([]);
    setRecommendations(null);
    setMemoryHidden(false);
    setRecentOrderIds([]);
    setSelectedOrderId(null);
    setAgentSession(null);
    setPreview(null);
    setShowCartSheet(false);
    setShowGenieDrawer(false);
    setPrefillPrompt(null);
  }, []);

  const hydrateAll = useCallback(
    async (activeToken: string) => {
      setHydrating(true);
      setGlobalError(null);
      try {
        const prof = await api.getProfile(activeToken);
        const [cartData, orderList, recs] = await Promise.all([
          api.getCart(activeToken),
          api.listOrders(activeToken),
          api.getRecommendations(activeToken).catch(() => null),
        ]);
        setProfile(prof);
        setCart(cartData);
        setOrders(orderList);
        setRecommendations(recs);
        if (orderList.length > 0) {
          setSelectedOrderId((prev) => prev ?? orderList[0].id);
        }
        const savedSessionId = localStorage.getItem(SESSION_STORAGE_KEY);
        if (savedSessionId) {
          try {
            const loaded = await api.getAgentSession(activeToken, savedSessionId);
            setAgentSession(loaded);
          } catch {
            localStorage.removeItem(SESSION_STORAGE_KEY);
          }
        }
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) {
          clearSession();
        } else {
          setGlobalError(
            err instanceof ApiError ? err.message : "Could not load account state.",
          );
        }
      } finally {
        setHydrating(false);
      }
    },
    [clearSession],
  );

  useEffect(() => {
    if (token) {
      void hydrateAll(token);
    }
  }, [token, hydrateAll]);

  const handleAuthenticated = useCallback(async (newToken: string) => {
    try {
      localStorage.setItem(TOKEN_STORAGE_KEY, newToken);
    } catch {
      // ignore
    }
    setToken(newToken);
  }, []);

  const handleLogout = useCallback(async () => {
    // Stop reconnect timers and let the server close SSE cleanly on revocation (no ERR_ABORTED).
    activeStreamAbortRef.current?.(true);
    activeStreamAbortRef.current = null;
    if (token) {
      try {
        await api.logout(token);
      } catch {
        // revoke best effort
      }
    }
    clearSession();
  }, [token, clearSession]);

  const refreshCart = useCallback(async () => {
    if (!token) return;
    const latest = await api.getCart(token);
    setCart(latest);
  }, [token]);

  const refreshOrders = useCallback(async () => {
    if (!token) return;
    const latest = await api.listOrders(token);
    setOrders(latest);
  }, [token]);

  const handleOrderUpdated = useCallback((updated: OrderResponse) => {
    setOrders((prev) => {
      const idx = prev.findIndex((o) => o.id === updated.id);
      if (idx === -1) return [updated, ...prev];
      const next = [...prev];
      next[idx] = reconcileOrderSnapshot(prev[idx], updated);
      return next;
    });
  }, []);

  const refreshRecommendations = useCallback(
    async (bucket?: TimeBucket) => {
      if (!token) return;
      try {
        const next = await api.getRecommendations(token, 3, bucket ?? selectedDaypart);
        setRecommendations(next);
      } catch {
        // non-blocking
      }
    },
    [token, selectedDaypart],
  );

  const handleSelectDaypart = useCallback(
    (bucket: TimeBucket) => {
      setSelectedDaypart(bucket);
      void refreshRecommendations(bucket);
    },
    [refreshRecommendations],
  );

  const handleGroupInviteConsumed = useCallback(() => {
    setPendingGroupInvite(null);
    try {
      sessionStorage.removeItem(GROUP_INVITE_KEY);
    } catch {
      // ignore
    }
  }, []);

  useEffect(() => {
    if (token && profile && pendingGroupInvite) {
      setTab("group");
    }
  }, [token, profile, pendingGroupInvite]);

  const handleToggleMemory = useCallback(() => {
    setMemoryHidden((prev) => {
      const next = !prev;
      try {
        localStorage.setItem(MEMORY_HIDDEN_KEY, next ? "1" : "0");
      } catch {
        // ignore
      }
      return next;
    });
  }, []);

  const handleOrderPlaced = useCallback(
    async (order: OrderResponse, stayInChat = false) => {
      setPreview(null);
      setShowCartSheet(false);
      setShowGenieDrawer(false);
      handleOrderUpdated(order);
      setRecentOrderIds((prev) => (prev.includes(order.id) ? prev : [order.id, ...prev].slice(0, 4)));
      setSelectedOrderId(order.id);
      if (!stayInChat) {
        setTab("orders");
      }
      await Promise.all([refreshCart(), refreshRecommendations()]);
    },
    [handleOrderUpdated, refreshCart, refreshRecommendations],
  );

  const handleChatOrderPlaced = useCallback(
    async (order: OrderResponse) => {
      await handleOrderPlaced(order, true);
    },
    [handleOrderPlaced],
  );

  const handleViewOrder = useCallback((orderId: string) => {
    setSelectedOrderId(orderId);
    setTab("orders");
  }, []);

  // G3: keep a single owner-scoped SSE order stream alive across ALL tabs (chat, menu, orders).
  const activeStreamOrder = useMemo(() => {
    if (orders.length === 0) return null;
    const selected = orders.find((o) => o.id === selectedOrderId) ?? null;
    if (selected && !TERMINAL_ORDER_STATUSES.has(selected.status)) {
      return selected;
    }
    return orders.find((o) => !TERMINAL_ORDER_STATUSES.has(o.status)) ?? selected ?? orders[0];
  }, [orders, selectedOrderId]);

  const orderStreamState = useOrderEventStream({
    token: token ?? "",
    order: activeStreamOrder,
    onOrderUpdated: handleOrderUpdated,
    onRegisterStreamAbort: registerStreamAbort,
    enabled: Boolean(token && activeStreamOrder),
  });

  const trackedChatOrders = useMemo(() => {
    const lastSessionOrderId =
      typeof agentSession?.referenced_ids?.last_order_id === "string"
        ? agentSession.referenced_ids.last_order_id
        : null;
    const active = orders.filter((o) => !TERMINAL_ORDER_STATUSES.has(o.status));
    const recent = orders.filter(
      (o) =>
        TERMINAL_ORDER_STATUSES.has(o.status) &&
        (recentOrderIds.includes(o.id) || o.id === lastSessionOrderId),
    );
    const seen = new Set<string>();
    const combined: OrderResponse[] = [];
    for (const ord of [...active, ...recent]) {
      if (seen.has(ord.id)) continue;
      seen.add(ord.id);
      combined.push(ord);
      if (combined.length >= 2) break;
    }
    return combined;
  }, [orders, recentOrderIds, agentSession?.referenced_ids]);

  const handleAddDish = useCallback(
    async (dishId: string, replaceRestaurant = false) => {
      if (!token) return;
      const updated = await api.addCartItem(token, {
        dish_id: dishId,
        quantity: 1,
        expected_version: cart?.version,
        replace_restaurant: replaceRestaurant,
      });
      setCart(updated);
    },
    [token, cart?.version],
  );

  const handleReorderDish = useCallback(
    async (dishId: string, quantity: number) => {
      if (!token) return;
      const updated = await api.addCartItem(token, {
        dish_id: dishId,
        quantity,
        expected_version: cart?.version,
      });
      setCart(updated);
      setTab("menu");
    },
    [token, cart?.version],
  );

  const handleOpenPreview = useCallback(async () => {
    if (!token || !cart) return;
    setPreviewBusy(true);
    setGlobalError(null);
    try {
      const freshCart = await api.getCart(token);
      setCart(freshCart);
      const quote = await api.previewOrder(token, freshCart.version);
      setShowCartSheet(false);
      setPreview(quote);
    } catch (err) {
      setGlobalError(err instanceof ApiError ? err.message : "Could not create checkout quote.");
      await refreshCart();
    } finally {
      setPreviewBusy(false);
    }
  }, [token, cart, refreshCart]);

  const handleSessionChange = useCallback((session: AgentSessionResponse) => {
    setAgentSession(session);
    try {
      localStorage.setItem(SESSION_STORAGE_KEY, session.session_id);
    } catch {
      // ignore
    }
  }, []);

  const handleNewSession = useCallback(async () => {
    if (!token) return;
    const created = await api.createAgentSession(token);
    handleSessionChange(created);
  }, [token, handleSessionChange]);

  const handleAskGenie = useCallback((prompt: string) => {
    setPrefillPrompt({ id: Date.now(), text: prompt });
    setShowCartSheet(false);
    setShowGenieDrawer(true);
  }, []);

  const clearPrefill = useCallback(() => {
    setPrefillPrompt(null);
  }, []);

  const cartDishCounts = useMemo(() => {
    const map: Record<string, number> = {};
    for (const item of cart?.items ?? []) {
      map[item.dish_id] = (map[item.dish_id] ?? 0) + item.quantity;
    }
    return map;
  }, [cart]);

  if (!token) {
    return (
      <AuthPanel
        onAuthenticated={handleAuthenticated}
        themeMode={themeMode}
        resolvedTheme={resolvedTheme}
        onThemeModeChange={setThemeMode}
      />
    );
  }

  if (hydrating || !profile) {
    return (
      <div className="auth-page">
        <div className="loading-card" role="status" aria-live="polite">
          <BrandMark size={44} className="brand-mark-pulse" />
          <h2 style={{ margin: 0, fontSize: "1.18rem" }}>Loading Twiggy Genie…</h2>
          <p className="muted" style={{ margin: 0 }}>
            Syncing your dietary profile, cart, and order history.
          </p>
        </div>
      </div>
    );
  }

  const cartCount = cart?.item_count ?? 0;
  const showDesktopCartRail = tab !== "orders";

  return (
    <div className="app-shell">
      <a className="skip-link" href="#main-content">
        Skip to main content
      </a>

      <header className="topbar">
        <div className="topbar-inner">
          <div className="brand">
            <BrandMark size={30} />
            <span>Twiggy Genie</span>
          </div>

          <nav className="nav-tabs" aria-label="Main navigation">
            <button
              type="button"
              className={`nav-tab ${tab === "chat" ? "active" : ""}`}
              aria-current={tab === "chat" ? "page" : undefined}
              onClick={() => setTab("chat")}
            >
              <IconSparkles size={16} />
              <span>Genie</span>
            </button>
            <button
              type="button"
              className={`nav-tab ${tab === "menu" ? "active" : ""}`}
              aria-current={tab === "menu" ? "page" : undefined}
              onClick={() => setTab("menu")}
            >
              <IconCompass size={16} />
              <span>Menu</span>
            </button>
            <button
              type="button"
              className={`nav-tab ${tab === "group" ? "active" : ""}`}
              aria-current={tab === "group" ? "page" : undefined}
              onClick={() => setTab("group")}
            >
              <IconUsers size={16} />
              <span>Group</span>
            </button>
            <button
              type="button"
              className={`nav-tab ${tab === "orders" ? "active" : ""}`}
              aria-current={tab === "orders" ? "page" : undefined}
              onClick={() => setTab("orders")}
            >
              <IconReceipt size={16} />
              <span>Orders</span>
              {orders.length > 0 && <span className="nav-count">{orders.length}</span>}
            </button>
          </nav>

          <div className="topbar-actions">
            <span className="desktop-only">
              <ThemeToggle
                mode={themeMode}
                resolved={resolvedTheme}
                onChange={setThemeMode}
              />
            </span>
            <span className="mobile-only">
              <ThemeToggle
                mode={themeMode}
                resolved={resolvedTheme}
                onChange={setThemeMode}
                compact
              />
            </span>
            {tab !== "chat" && (
              <button
                type="button"
                className="icon-btn btn-genie-soft desktop-only"
                onClick={() => setShowGenieDrawer(true)}
                aria-label="Open Genie drawer"
              >
                <IconSparkles size={15} />
                <span>Ask Genie</span>
              </button>
            )}
            {tab === "orders" && (
              <button
                type="button"
                className="icon-btn icon-btn-cart desktop-only"
                onClick={() => setShowCartSheet(true)}
                aria-label={`Open cart (${cartCount} ${cartCount === 1 ? "item" : "items"})`}
              >
                <IconBag size={16} />
                <span className="tabular">Cart{cartCount > 0 ? ` (${cartCount})` : ""}</span>
              </button>
            )}
            <button
              type="button"
              className="icon-btn icon-btn-ghost"
              onClick={handleLogout}
              aria-label="Sign out"
            >
              <IconLogOut size={16} />
              <span className="desktop-only">Sign out</span>
            </button>
          </div>
        </div>
      </header>

      <ConstraintStrip profile={profile} onEdit={() => setShowProfile(true)} />

      <main
        id="main-content"
        className={`workspace ${showDesktopCartRail ? "" : "no-cart"}`}
      >
        <div className="workspace-main">
          {globalError && (
            <div className="banner banner-error" role="alert">
              <span>{globalError}</span>
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                onClick={() => setGlobalError(null)}
              >
                Dismiss
              </button>
            </div>
          )}

          {tab === "chat" && (
            <ChatPanel
              token={token}
              profile={profile}
              session={agentSession}
              onSessionChange={handleSessionChange}
              onRefreshCart={refreshCart}
              onOrderPlaced={handleChatOrderPlaced}
              onNewSession={handleNewSession}
              onGoToMenu={() => setTab("menu")}
              prefillPrompt={prefillPrompt}
              onPrefillConsumed={clearPrefill}
              resolvedTheme={resolvedTheme}
              trackedOrders={trackedChatOrders}
              orderStreamState={orderStreamState}
              onViewOrder={handleViewOrder}
              recommendations={recommendations}
              onSelectDaypart={handleSelectDaypart}
              cartDishCounts={cartDishCounts}
            />
          )}

          {tab === "menu" && (
            <DiscoveryPanel
              token={token}
              profile={profile}
              cart={cart}
              onAddDish={handleAddDish}
              onAskGenie={handleAskGenie}
              recommendationsSlot={
                <RecommendationsCard
                  data={recommendations}
                  memoryHidden={memoryHidden}
                  onToggleMemory={handleToggleMemory}
                  onSelectBucket={handleSelectDaypart}
                  onAskGenie={handleAskGenie}
                  onAddDish={handleAddDish}
                />
              }
            />
          )}

          {tab === "group" && (
            <GroupOrderPanel
              token={token}
              profile={profile}
              pendingInviteToken={pendingGroupInvite}
              onInviteConsumed={handleGroupInviteConsumed}
              onOrderPlaced={handleOrderPlaced}
            />
          )}

          {tab === "orders" && (
            <OrdersPanel
              token={token}
              orders={orders}
              selectedOrderId={selectedOrderId}
              onSelectOrder={setSelectedOrderId}
              onOrderUpdated={handleOrderUpdated}
              onRefreshOrders={refreshOrders}
              onReorderDish={handleReorderDish}
              onGoToGenie={() => setTab("chat")}
              onGoToMenu={() => setTab("menu")}
              onFindFaster={(prompt) => {
                setTab("chat");
                handleAskGenie(prompt);
              }}
              streamState={orderStreamState}
            />
          )}
        </div>

        {showDesktopCartRail && (
          <div className="cart-panel-desktop">
            <CartDrawer
              token={token}
              cart={cart}
              busy={previewBusy}
              onRefreshCart={refreshCart}
              onCartUpdated={setCart}
              onOpenPreview={handleOpenPreview}
              onGoToGenie={() => setTab("chat")}
              onGoToMenu={() => setTab("menu")}
              onEditProfile={() => setShowProfile(true)}
            />
          </div>
        )}
      </main>

      <nav className="mobile-bottom-nav" aria-label="Mobile navigation">
        <button
          type="button"
          className={`mobile-nav-btn ${tab === "chat" && !showCartSheet ? "active" : ""}`}
          aria-current={tab === "chat" && !showCartSheet ? "page" : undefined}
          onClick={() => {
            setShowCartSheet(false);
            setShowGenieDrawer(false);
            setTab("chat");
          }}
        >
          <IconSparkles size={20} />
          <span>Genie</span>
        </button>
        <button
          type="button"
          className={`mobile-nav-btn ${tab === "menu" && !showCartSheet ? "active" : ""}`}
          aria-current={tab === "menu" && !showCartSheet ? "page" : undefined}
          onClick={() => {
            setShowCartSheet(false);
            setShowGenieDrawer(false);
            setTab("menu");
          }}
        >
          <IconCompass size={20} />
          <span>Menu</span>
        </button>
        <button
          type="button"
          className={`mobile-nav-btn ${tab === "group" && !showCartSheet ? "active" : ""}`}
          aria-current={tab === "group" && !showCartSheet ? "page" : undefined}
          onClick={() => {
            setShowCartSheet(false);
            setShowGenieDrawer(false);
            setTab("group");
          }}
        >
          <IconUsers size={20} />
          <span>Group</span>
        </button>
        <button
          type="button"
          className={`mobile-nav-btn ${tab === "orders" && !showCartSheet ? "active" : ""}`}
          aria-current={tab === "orders" && !showCartSheet ? "page" : undefined}
          onClick={() => {
            setShowCartSheet(false);
            setShowGenieDrawer(false);
            setTab("orders");
          }}
        >
          <IconReceipt size={20} />
          <span>Orders</span>
          {orders.length > 0 && <span className="mobile-nav-badge">{orders.length}</span>}
        </button>
        <button
          type="button"
          className={`mobile-nav-btn ${showCartSheet ? "active" : ""}`}
          onClick={() => {
            setShowGenieDrawer(false);
            setShowCartSheet(true);
          }}
          aria-label={`Open cart (${cartCount} ${cartCount === 1 ? "item" : "items"})`}
        >
          <IconBag size={20} />
          <span>Cart</span>
          {cartCount > 0 && <span className="mobile-nav-badge">{cartCount}</span>}
        </button>
      </nav>

      {showCartSheet && (
        <div
          className="drawer-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label="Your cart"
          onClick={(e) => {
            if (e.target === e.currentTarget) setShowCartSheet(false);
          }}
        >
          <div ref={cartSheetRef} className="drawer-sheet">
            <div className="drawer-header">
              <h2>Your cart</h2>
              <button
                type="button"
                className="icon-btn icon-btn-ghost"
                onClick={() => setShowCartSheet(false)}
                aria-label="Close cart"
              >
                <IconX size={18} />
              </button>
            </div>
            <div className="drawer-body">
              <CartDrawer
                token={token}
                cart={cart}
                busy={previewBusy}
                onRefreshCart={refreshCart}
                onCartUpdated={setCart}
                onOpenPreview={handleOpenPreview}
                onGoToGenie={() => {
                  setShowCartSheet(false);
                  setTab("chat");
                }}
                onGoToMenu={() => {
                  setShowCartSheet(false);
                  setTab("menu");
                }}
                onEditProfile={() => {
                  setShowCartSheet(false);
                  setShowProfile(true);
                }}
              />
            </div>
          </div>
        </div>
      )}

      {showGenieDrawer && (
        <GenieDrawer
          token={token}
          profile={profile}
          session={agentSession}
          prefillPrompt={prefillPrompt}
          onPrefillConsumed={clearPrefill}
          onSessionChange={handleSessionChange}
          onRefreshCart={refreshCart}
          onOrderPlaced={handleChatOrderPlaced}
          onNewSession={handleNewSession}
          onGoToMenu={() => setTab("menu")}
          onClose={() => setShowGenieDrawer(false)}
          resolvedTheme={resolvedTheme}
          trackedOrders={trackedChatOrders}
          orderStreamState={orderStreamState}
          onViewOrder={handleViewOrder}
          cartDishCounts={cartDishCounts}
        />
      )}

      {showProfile && (
        <ProfileModal
          token={token}
          profile={profile}
          onClose={() => setShowProfile(false)}
          onSaved={async (updated) => {
            setProfile(updated);
            await Promise.all([refreshCart(), refreshRecommendations()]);
          }}
        />
      )}

      {preview && (
        <QuoteModal
          token={token}
          preview={preview}
          onClose={() => setPreview(null)}
          onRefreshQuote={handleOpenPreview}
          onOrderPlaced={handleOrderPlaced}
          onPreviewUpdated={setPreview}
        />
      )}
    </div>
  );
}
