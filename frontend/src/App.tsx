import { useCallback, useEffect, useState } from "react";
import { AuthPanel } from "./components/AuthPanel";
import { CartDrawer } from "./components/CartDrawer";
import { ChatPanel } from "./components/ChatPanel";
import { DiscoveryPanel } from "./components/DiscoveryPanel";
import { OrdersPanel } from "./components/OrdersPanel";
import { ProfileModal } from "./components/ProfileModal";
import { QuoteModal } from "./components/QuoteModal";
import { api, ApiError } from "./lib/api";
import { reconcileOrderSnapshot } from "./lib/events";
import type {
  AgentSessionResponse,
  CartResponse,
  OrderResponse,
  PreviewOrderResponse,
  ProfileResponse,
} from "./types/api";

const TOKEN_STORAGE_KEY = "twiggy_genie_token";
const SESSION_STORAGE_KEY = "twiggy_genie_agent_session";

type Tab = "chat" | "menu" | "orders";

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
  const [selectedOrderId, setSelectedOrderId] = useState<string | null>(null);
  const [agentSession, setAgentSession] = useState<AgentSessionResponse | null>(null);
  const [preview, setPreview] = useState<PreviewOrderResponse | null>(null);
  const [tab, setTab] = useState<Tab>("chat");
  const [showProfile, setShowProfile] = useState(false);
  const [hydrating, setHydrating] = useState(false);
  const [previewBusy, setPreviewBusy] = useState(false);
  const [globalError, setGlobalError] = useState<string | null>(null);

  const clearSession = useCallback(() => {
    try {
      localStorage.removeItem(TOKEN_STORAGE_KEY);
      localStorage.removeItem(SESSION_STORAGE_KEY);
    } catch {
      // ignore storage failure
    }
    setToken(null);
    setProfile(null);
    setCart(null);
    setOrders([]);
    setSelectedOrderId(null);
    setAgentSession(null);
    setPreview(null);
  }, []);

  const hydrateAll = useCallback(
    async (activeToken: string) => {
      setHydrating(true);
      setGlobalError(null);
      try {
        const [prof, cartData, orderList] = await Promise.all([
          api.getProfile(activeToken),
          api.getCart(activeToken),
          api.listOrders(activeToken),
        ]);
        setProfile(prof);
        setCart(cartData);
        setOrders(orderList);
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

  const handleOrderPlaced = useCallback(
    async (order: OrderResponse) => {
      setPreview(null);
      handleOrderUpdated(order);
      setSelectedOrderId(order.id);
      setTab("orders");
      await refreshCart();
    },
    [handleOrderUpdated, refreshCart],
  );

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

  if (!token) {
    return <AuthPanel onAuthenticated={handleAuthenticated} />;
  }

  if (hydrating || !profile) {
    return (
      <div className="auth-page">
        <div className="auth-card" style={{ textAlign: "center" }}>
          <h2 style={{ margin: 0 }}>Loading Twiggy Genie…</h2>
          <p className="muted" style={{ margin: 0 }}>
            Syncing your authoritative profile, cart, and order history.
          </p>
        </div>
      </div>
    );
  }

  const showCartSidebar = tab !== "orders";

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="topbar-inner">
          <div className="brand">
            <span className="brand-mark">T</span>
            <span>Twiggy Genie</span>
          </div>

          <nav className="nav-tabs" aria-label="Main navigation">
            <button
              type="button"
              className={`nav-tab ${tab === "chat" ? "active" : ""}`}
              onClick={() => setTab("chat")}
            >
              Genie Chat
            </button>
            <button
              type="button"
              className={`nav-tab ${tab === "menu" ? "active" : ""}`}
              onClick={() => setTab("menu")}
            >
              Browse Menu
            </button>
            <button
              type="button"
              className={`nav-tab ${tab === "orders" ? "active" : ""}`}
              onClick={() => setTab("orders")}
            >
              Orders{orders.length > 0 ? ` (${orders.length})` : ""}
            </button>
          </nav>

          <div className="topbar-actions">
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => setShowProfile(true)}
            >
              {profile.diet} · {profile.city}
            </button>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={handleLogout}
            >
              Sign out
            </button>
          </div>
        </div>
      </header>

      <main className={`workspace ${showCartSidebar ? "" : "no-cart"}`}>
        <div style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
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
              onOrderPlaced={handleOrderPlaced}
              onNewSession={handleNewSession}
              onGoToMenu={() => setTab("menu")}
            />
          )}

          {tab === "menu" && (
            <DiscoveryPanel
              token={token}
              profile={profile}
              cart={cart}
              onAddDish={handleAddDish}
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
            />
          )}
        </div>

        {showCartSidebar && (
          <CartDrawer
            token={token}
            cart={cart}
            busy={previewBusy}
            onRefreshCart={refreshCart}
            onCartUpdated={setCart}
            onOpenPreview={handleOpenPreview}
          />
        )}
      </main>

      {showProfile && (
        <ProfileModal
          token={token}
          profile={profile}
          onClose={() => setShowProfile(false)}
          onSaved={async (updated) => {
            setProfile(updated);
            await refreshCart();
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
