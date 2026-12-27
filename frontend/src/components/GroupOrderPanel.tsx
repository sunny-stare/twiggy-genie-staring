import { ConfirmDialog } from "./ConfirmDialog";
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { api, ApiError } from "../lib/api";
import { formatINR } from "../lib/events";
import type {
  GroupCheckoutPreviewResponse,
  GroupDeliveryMode,
  GroupOrderView,
  OrderResponse,
  ProfileResponse,
  RestaurantDiscoveryItem,
} from "../types/api";
import { IconCheck, IconCopy, IconReceipt, IconRefresh, IconShield, IconUsers, IconX } from "./Icons";

interface GroupOrderPanelProps {
  token: string;
  profile: ProfileResponse;
  pendingInviteToken?: string | null;
  extraShareTokens?: Record<string, string>;
  onShareTokenCreated?: (groupId: string, rawToken: string) => void;
  onInviteConsumed?: () => void;
  onOrderPlaced: (order: OrderResponse) => Promise<void>;
  onRefreshOrders?: () => Promise<void>;
  onGoToOrders?: () => void;
}

/**
 * Shared-link collaborative group ordering (final revision):
 * - Each member joins with their own account and picks items from ONE restaurant
 *   (unlimited items/qty; budget restrictions do not apply).
 * - Different members may order from different restaurants at different ETAs.
 * - Payment method is strictly Pay on Delivery only.
 * - Strict privacy isolation: only the host sees member IDs, count, and checkmarks
 *   (shown after the host confirms their own order). Non-host members see only
 *   "Your order is saved" after confirming.
 * - Host chooses Joint (host's address) or Solo (each member's address) before placing.
 * - Place order unlocks only after every member (including host) confirms.
 * - Checkout happens in this tab; placed orders appear in every member's Orders tab.
 */
export function GroupOrderPanel({
  token,
  profile,
  pendingInviteToken,
  extraShareTokens,
  onShareTokenCreated,
  onInviteConsumed,
  onOrderPlaced,
  onRefreshOrders,
  onGoToOrders,
}: GroupOrderPanelProps) {
  const [groups, setGroups] = useState<GroupOrderView[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [shareTokens, setShareTokens] = useState<Record<string, string>>({});
  const [title, setTitle] = useState("Team lunch");
  const [joinInput, setJoinInput] = useState("");
  const [dishQuery, setDishQuery] = useState("");
  const [searchResults, setSearchResults] = useState<RestaurantDiscoveryItem[]>([]);
  const [preview, setPreview] = useState<GroupCheckoutPreviewResponse | null>(null);
  const [hvConfirmed, setHvConfirmed] = useState(false);
  const [cancelTarget, setCancelTarget] = useState<string | null>(null);
  const [joining, setJoining] = useState(false);
  const [creating, setCreating] = useState(false);
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const mutationSeqRef = useRef(0);

  const selected = groups.find((g) => g.id === selectedId) ?? groups[0] ?? null;

  const refreshGroups = useCallback(async () => {
    const seq = ++mutationSeqRef.current;
    try {
      const list = await api.listGroups(token);
      if (seq !== mutationSeqRef.current) return;
      setGroups(list);
      if (list.length > 0) {
        setSelectedId((prev) => prev ?? list[0].id);
      }
    } catch (err) {
      if (seq === mutationSeqRef.current) {
        setError(err instanceof ApiError ? err.message : "Could not load group orders.");
      }
    }
  }, [token]);

  useEffect(() => {
    void refreshGroups();
  }, [refreshGroups]);

  // Clear stale checkout preview whenever selected group version/status changes.
  useEffect(() => {
    if (!selected) return;
    if (selected.status === "CHECKED_OUT" && info && info.toLowerCase().includes("waiting for all members")) {
      setInfo(null);
    }
    if (!preview) return;
    if (
      selected.id !== preview.group_id ||
      selected.status !== "OPEN" ||
      selected.version !== preview.version
    ) {
      setPreview(null);
      setHvConfirmed(false);
    }
  }, [selected?.id, selected?.status, selected?.version, preview, info]);

  // Lightweight 4s poll while viewing an OPEN group order so confirmations update live.
  useEffect(() => {
    if (!selected || selected.status !== "OPEN") return;
    let cancelled = false;
    const targetId = selected.id;
    const wasOpen = selected.status === "OPEN";
    const id = window.setInterval(() => {
      const seqAtStart = mutationSeqRef.current;
      void api
        .getGroup(token, targetId)
        .then((fresh) => {
          if (cancelled || seqAtStart !== mutationSeqRef.current) return;
          setGroups((prev) =>
            prev.map((g) => {
              if (g.id !== fresh.id) return g;
              if (fresh.is_host && g.is_host && fresh.version < g.version) return g;
              return fresh;
            }),
          );
          if (wasOpen && fresh.status === "CHECKED_OUT") {
            void onRefreshOrders?.();
          }
        })
        .catch(() => {
          // ignore transient poll error
        });
    }, 4_000);
    return () => {
      cancelled = true;
      window.clearInterval(id);
    };
  }, [token, selected?.id, selected?.status, onRefreshOrders]);

  const handleJoinToken = useCallback(
    async (raw: string) => {
      const cleaned = raw.trim();
      if (!cleaned) return;
      let invite = cleaned;
      try {
        if (cleaned.includes("group=")) {
          const u = new URL(cleaned, window.location.origin);
          invite = u.searchParams.get("group") ?? cleaned;
        }
      } catch {
        const m = cleaned.match(/group=([^&\s]+)/);
        if (m) invite = m[1];
      }
      setJoining(true);
      setError(null);
      setInfo(null);
      try {
        const joined = await api.joinGroup(token, invite);
        setGroups((prev) => [joined, ...prev.filter((g) => g.id !== joined.id)]);
        setSelectedId(joined.id);
        setJoinInput("");
        setPreview(null);
        setInfo(`Joined "${joined.title}" in ${joined.city}. Pick your restaurant and confirm your order.`);
      } catch (err) {
        setError(err instanceof ApiError ? err.message : "Could not join group order.");
      } finally {
        setJoining(false);
      }
    },
    [token],
  );

  useEffect(() => {
    if (pendingInviteToken) {
      void handleJoinToken(pendingInviteToken);
      onInviteConsumed?.();
    }
  }, [pendingInviteToken, handleJoinToken, onInviteConsumed]);

  async function handleCreate(e: FormEvent) {
    e.preventDefault();
    setCreating(true);
    setError(null);
    setInfo(null);
    try {
      const created = await api.createGroup(token, title.trim() || "Team lunch");
      setGroups((prev) => [created, ...prev]);
      setSelectedId(created.id);
      setPreview(null);
      if (created.invite_token) {
        setShareTokens((prev) => ({ ...prev, [created.id]: created.invite_token! }));
        onShareTokenCreated?.(created.id, created.invite_token);
      }
      setInfo("Group created! Share the invite link, add your items, and confirm your order.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not create group order.");
    } finally {
      setCreating(false);
    }
  }

  async function handleSearchDishes(e: FormEvent) {
    e.preventDefault();
    setError(null);
    const needle = dishQuery.trim().toLowerCase();
    // Lock search strictly to THIS member's chosen restaurant (not group-wide).
    const myLockedRest = selected?.restaurant_id;
    try {
      if (myLockedRest) {
        const menu = await api.getMenu(token, myLockedRest);
        const matching = menu.dishes
          .filter((d) => d.eligible && (!needle || d.name.toLowerCase().includes(needle)))
          .map((d) => ({
            id: d.id,
            restaurant_id: d.restaurant_id,
            name: d.name,
            veg_type: d.veg_type,
            jain_friendly: d.jain_friendly,
            spice_level: d.spice_level,
            price: d.price,
            prep_minutes: d.prep_minutes,
            eta_minutes: d.eta_minutes ?? d.prep_minutes,
            rating: d.rating,
            allergens: d.allergens,
            allergens_known: d.allergens_known,
            eligible: d.eligible,
            metadata_warning: d.metadata_warning,
          }));
        setSearchResults(
          matching.length > 0
            ? [
                {
                  id: menu.restaurant.id,
                  name: menu.restaurant.name,
                  city: menu.restaurant.city,
                  cuisine: menu.restaurant.cuisine,
                  rating: menu.restaurant.rating,
                  open_hours: menu.restaurant.open_hours,
                  is_open: menu.restaurant.is_open,
                  price_band: menu.restaurant.price_band,
                  distance_km: menu.restaurant.distance_km ?? 0,
                  travel_minutes: menu.restaurant.travel_minutes ?? 0,
                  min_eta_minutes: Math.min(...matching.map((m) => m.eta_minutes)),
                  is_eta_estimated: menu.restaurant.is_eta_estimated,
                  score: menu.restaurant.rating * 20,
                  matching_dishes: matching,
                },
              ]
            : [],
        );
        return;
      }
      const res = await api.searchRestaurants(token, {
        city: profile.city,
        query: dishQuery.trim() || undefined,
        limit: 8,
      });
      setSearchResults(res.restaurants);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not search dishes.");
    }
  }

  async function handleAddDish(dishId: string) {
    if (!selected) return;
    setBusy(true);
    setError(null);
    setInfo(null);
    try {
      const updated = await api.addGroupItem(token, selected.id, dishId, 1);
      setGroups((prev) => prev.map((g) => (g.id === updated.id ? updated : g)));
      setPreview(null);
      setHvConfirmed(false);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not add dish to group.");
    } finally {
      setBusy(false);
    }
  }

  async function handleUpdateItemQty(itemId: string, nextQty: number) {
    if (!selected) return;
    mutationSeqRef.current += 1;
    setBusy(true);
    setError(null);
    try {
      const updated = await api.updateGroupItem(token, selected.id, itemId, nextQty);
      setGroups((prev) => prev.map((g) => (g.id === updated.id ? updated : g)));
      setPreview(null);
      setHvConfirmed(false);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not update item quantity.");
    } finally {
      setBusy(false);
    }
  }

  async function handleRemoveItem(itemId: string) {
    if (!selected) return;
    mutationSeqRef.current += 1;
    setBusy(true);
    setError(null);
    try {
      const updated = await api.removeGroupItem(token, selected.id, itemId);
      setGroups((prev) => prev.map((g) => (g.id === updated.id ? updated : g)));
      setPreview(null);
      setHvConfirmed(false);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not remove item.");
    } finally {
      setBusy(false);
    }
  }

  async function handleConfirmMyOrder() {
    if (!selected) return;
    setBusy(true);
    setError(null);
    setInfo(null);
    try {
      const updated = await api.confirmGroupOrder(token, selected.id);
      setGroups((prev) => prev.map((g) => (g.id === updated.id ? updated : g)));
      setPreview(null);
      setHvConfirmed(false);
      setSearchResults([]);
      if (updated.is_host) {
        setInfo("Your order is confirmed! Waiting for all members to confirm before placing.");
      } else {
        setInfo("Your order is saved.");
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not confirm your order.");
    } finally {
      setBusy(false);
    }
  }

  async function handleUnconfirmMyOrder() {
    if (!selected) return;
    setBusy(true);
    setError(null);
    setInfo(null);
    try {
      const updated = await api.unconfirmGroupOrder(token, selected.id);
      setGroups((prev) => prev.map((g) => (g.id === updated.id ? updated : g)));
      setPreview(null);
      setHvConfirmed(false);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not reopen your order.");
    } finally {
      setBusy(false);
    }
  }

  async function handleDeliveryModeChange(mode: GroupDeliveryMode) {
    if (!selected || !selected.is_host || selected.delivery_mode === mode) return;
    setBusy(true);
    setError(null);
    try {
      const updated = await api.updateGroupDeliveryMode(token, selected.id, mode);
      setGroups((prev) => prev.map((g) => (g.id === updated.id ? updated : g)));
      setPreview(null);
      setHvConfirmed(false);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not update delivery mode.");
    } finally {
      setBusy(false);
    }
  }

  async function handlePreviewCheckout() {
    if (!selected) return;
    setBusy(true);
    setError(null);
    setHvConfirmed(false);
    try {
      const p = await api.previewGroupCheckout(
        token,
        selected.id,
        selected.delivery_mode ?? "JOINT",
      );
      setPreview(p);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not review group checkout.");
    } finally {
      setBusy(false);
    }
  }

  async function handleApproveHighValue() {
    if (!selected || !preview) return;
    setBusy(true);
    setError(null);
    try {
      const approved = await api.approveGroupCheckout(token, selected.id, preview.confirmation_id);
      setPreview(approved);
      setHvConfirmed(approved.high_value_approved);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not approve high-value group order.");
    } finally {
      setBusy(false);
    }
  }

  async function handleCheckout() {
    if (!selected || !preview) return;
    setBusy(true);
    setError(null);
    try {
      const order = await api.checkoutGroup(
        token,
        selected.id,
        preview.confirmation_id,
        preview.version,
        preview.delivery_mode ?? selected.delivery_mode ?? "JOINT",
      );
      setPreview(null);
      setHvConfirmed(false);
      setInfo(null);
      await refreshGroups();
      await onOrderPlaced(order);
      setInfo(
        `Group order placed (${preview.delivery_mode === "SOLO" ? "Solo" : "Joint"} · Pay on Delivery)! Saved to every member's Orders history.`,
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Group checkout failed.");
      await refreshGroups();
    } finally {
      setBusy(false);
    }
  }

  async function handleCancel() {
    if (!selected) return;
    setBusy(true);
    setError(null);
    try {
      const cancelled = await api.cancelGroup(token, selected.id);
      setGroups((prev) => prev.map((g) => (g.id === cancelled.id ? cancelled : g)));
      setPreview(null);
      setInfo("Group order cancelled.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not cancel group order.");
    } finally {
      setBusy(false);
    }
  }

  const shareToken = selected
    ? shareTokens[selected.id] ?? extraShareTokens?.[selected.id] ?? selected.invite_token
    : null;
  const shareUrl =
    shareToken && typeof window !== "undefined"
      ? `${window.location.origin}/?group=${encodeURIComponent(shareToken)}`
      : null;

  async function handleCopy() {
    if (!shareUrl) return;
    try {
      await navigator.clipboard.writeText(shareUrl);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      setInfo(`Share link: ${shareUrl}`);
    }
  }

  const myMember = selected?.members.find((m) => m.is_me) ?? null;
  const myItems = selected
    ? selected.items.filter((it) => (myMember ? it.member_id === myMember.id : !selected.is_host))
    : [];
  const mySubtotal =
    selected?.my_total ?? myItems.reduce((sum, it) => sum + it.line_total, 0);
  const myConfirmed = Boolean(selected?.my_confirmed);
  const activeMode: GroupDeliveryMode = selected?.delivery_mode === "SOLO" ? "SOLO" : "JOINT";
  const allConfirmed = Boolean(selected?.all_confirmed);

  return (
    <section className="group-panel" aria-label="Shared-link group ordering">
      <div className="card group-header-card">
        <div className="between" style={{ gap: "0.5rem", flexWrap: "wrap" }}>
          <div className="row" style={{ gap: "0.45rem" }}>
            <IconUsers size={18} className="text-accent" />
            <h2>Group Orders (Shared Link)</h2>
          </div>
          <span className="badge badge-accent">Pay on Delivery only</span>
        </div>
        <p className="muted group-sub">
          Each person picks from one restaurant (no item limit, budget restrictions don&apos;t apply).
          Different people can order from different restaurants at different ETAs. Only the host
          can place the group order after everyone confirms.
        </p>

        <div className="group-forms">
          <form className="group-inline-form" onSubmit={(e) => void handleCreate(e)}>
            <input
              className="input"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="Group title (e.g. Friday biryani)"
              aria-label="Group order title"
            />
            <button type="submit" className="btn btn-primary btn-sm" disabled={creating || joining}>
              Create link
            </button>
          </form>

          <form
            className="group-inline-form"
            onSubmit={(e) => {
              e.preventDefault();
              void handleJoinToken(joinInput);
            }}
          >
            <input
              className="input"
              value={joinInput}
              onChange={(e) => setJoinInput(e.target.value)}
              placeholder="Paste invite link or code"
              aria-label="Join group invite code"
            />
            <button
              type="submit"
              className="btn btn-sm"
              disabled={joining || creating || !joinInput.trim()}
            >
              Join
            </button>
          </form>
        </div>
      </div>

      {error && (
        <div className="banner banner-error" role="alert">
          <span>{error}</span>
        </div>
      )}
      {info && <div className="banner banner-ok">{info}</div>}

      {groups.length > 0 && (
        <div className="group-tabs">
          {groups.map((g) => (
            <button
              key={g.id}
              type="button"
              className={`chip${selected?.id === g.id ? " active" : ""}`}
              onClick={() => {
                setSelectedId(g.id);
                setPreview(null);
                setHvConfirmed(false);
                setSearchResults([]);
                setDishQuery("");
                setError(null);
                setInfo(null);
                setCopied(false);
              }}
            >
              {g.title} ({g.status})
            </button>
          ))}
        </div>
      )}

      {selected && (
        <div className="card group-detail-card">
          <div className="between" style={{ gap: "0.5rem", flexWrap: "wrap" }}>
            <div>
              <h3>{selected.title}</h3>
              <span className="muted group-sub">
                {selected.city}
                {" · "}Pay on Delivery
                {selected.status === "OPEN" && !myConfirmed
                  ? selected.restaurant_name
                    ? ` · Your restaurant: ${selected.restaurant_name}`
                    : " · Pick your first item to lock your restaurant"
                  : ""}
                {selected.is_host ? ` · v${selected.version}` : ""}
              </span>
            </div>
            <div className="row" style={{ gap: "0.4rem" }}>
              <span
                className={`badge ${
                  selected.status === "OPEN"
                    ? "badge-ok"
                    : selected.status === "CHECKED_OUT"
                      ? "badge-accent"
                      : "badge-danger"
                }`}
              >
                {selected.status}
              </span>
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                onClick={() => void refreshGroups()}
                aria-label="Refresh group order"
              >
                <IconRefresh size={14} />
              </button>
            </div>
          </div>

          {shareUrl && selected.status === "OPEN" && selected.is_host && (
            <div className="group-share-box">
              <span className="mono group-share-url">{shareUrl}</span>
              <button type="button" className="btn btn-sm" onClick={() => void handleCopy()}>
                <IconCopy size={13} />
                {copied ? "Copied!" : "Copy invite link"}
              </button>
            </div>
          )}

          {/* STATE A: Group order already placed */}
          {selected.status === "CHECKED_OUT" && (
            <div className="group-saved-card" role="status">
              <div className="between" style={{ gap: "0.5rem", flexWrap: "wrap" }}>
                <div className="row" style={{ gap: "0.45rem" }}>
                  <IconCheck size={16} className="text-ok" />
                  <strong>
                    {selected.is_host ? "Group order placed!" : "Order placed by host!"}
                  </strong>
                </div>
                <span className="badge badge-neutral">
                  {activeMode === "SOLO" ? "Solo delivery" : "Joint delivery"} · Pay on Delivery
                </span>
              </div>
              <p className="muted group-sub">
                {selected.is_host
                  ? "Every member's order has been saved to their Orders tab with live tracking."
                  : "Your order has been saved to your Orders tab with live tracking."}
              </p>
              {selected.is_host && (
                <ul className="group-status-list">
                  {selected.members.map((m) => (
                    <li key={m.id} className="group-status-row confirmed">
                      <div className="row" style={{ gap: "0.45rem" }}>
                        <span className="group-check-icon" aria-label="Confirmed">
                          <IconCheck size={13} />
                        </span>
                        <code className="mono group-member-id">{m.user_id ?? m.id}</code>
                        {m.is_me && <span className="badge badge-neutral">Host</span>}
                      </div>
                      <span className="muted group-sub">
                        {m.restaurant_name ?? "—"}
                        {m.eta_minutes != null ? ` · ~${m.eta_minutes} min` : ""}
                        {m.subtotal != null ? ` · ${formatINR(m.subtotal)}` : ""}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
              {!selected.is_host && (
                <div className="group-own-summary">
                  <strong className="group-label">
                    {selected.restaurant_name ?? "Your order"} · {formatINR(mySubtotal)}
                  </strong>
                  <ul className="group-item-list">
                    {myItems.map((it) => (
                      <li key={it.id} className="group-item-row">
                        <span>
                          {it.quantity}× {it.dish_name}
                        </span>
                        <span className="tabular">{formatINR(it.line_total)}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {onGoToOrders && (
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  style={{ alignSelf: "flex-start" }}
                  onClick={onGoToOrders}
                >
                  <IconReceipt size={14} />
                  View in Orders tab
                </button>
              )}
            </div>
          )}

          {/* STATE B: Cancelled */}
          {selected.status === "CANCELLED" && (
            <div className="banner banner-error">
              <span>This group order was cancelled by the host.</span>
            </div>
          )}

          {/* STATE C: OPEN & user has NOT confirmed yet (normal screen for both host and member) */}
          {selected.status === "OPEN" && !myConfirmed && (
            <>
              <div className="group-items">
                <div className="between">
                  <strong className="group-label">
                    Your order ({myItems.reduce((s, it) => s + it.quantity, 0)} items) ·{" "}
                    {formatINR(mySubtotal)}
                  </strong>
                  <span className="muted group-sub">No budget limit · Pay on Delivery</span>
                </div>
                {myItems.length === 0 ? (
                  <p className="muted group-sub">
                    No items yet. Search dishes safe for your profile below — pick any one restaurant.
                  </p>
                ) : (
                  <ul className="group-item-list">
                    {myItems.map((it) => (
                      <li key={it.id} className="group-item-row">
                        <div>
                          <strong>
                            {it.quantity}× {it.dish_name}
                          </strong>
                          {it.restaurant_name && (
                            <span className="muted group-sub"> · {it.restaurant_name}</span>
                          )}
                        </div>
                        <div className="row" style={{ gap: "0.4rem" }}>
                          <span className="tabular">{formatINR(it.line_total)}</span>
                          <button
                            type="button"
                            className="btn btn-ghost btn-sm"
                            aria-label={`Remove one ${it.dish_name}`}
                            onClick={() => void handleUpdateItemQty(it.id, it.quantity - 1)}
                            disabled={busy}
                          >
                            -1
                          </button>
                          <button
                            type="button"
                            className="btn btn-ghost btn-sm"
                            aria-label={`Add one more ${it.dish_name}`}
                            onClick={() => void handleAddDish(it.dish_id)}
                            disabled={busy}
                          >
                            +1
                          </button>
                          {it.can_remove && (
                            <button
                              type="button"
                              className="icon-btn icon-btn-ghost"
                              aria-label={`Remove ${it.dish_name}`}
                              onClick={() => void handleRemoveItem(it.id)}
                              disabled={busy}
                            >
                              <IconX size={14} />
                            </button>
                          )}
                        </div>
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              <div className="group-picker">
                <strong className="group-label">
                  Add dishes safe for your profile
                  {selected.restaurant_name ? ` (locked to ${selected.restaurant_name})` : ""}
                </strong>
                <form className="group-inline-form" onSubmit={(e) => void handleSearchDishes(e)}>
                  <input
                    className="input"
                    value={dishQuery}
                    onChange={(e) => setDishQuery(e.target.value)}
                    placeholder="Search safe dishes (e.g. biryani, dosa)"
                    aria-label="Search dishes for group order"
                  />
                  <button type="submit" className="btn btn-sm">
                    Search
                  </button>
                </form>
                {searchResults.length > 0 && (
                  <div className="group-results">
                    {searchResults.slice(0, 6).map((r) => (
                      <div key={r.id} className="group-rest-block">
                        <span className="muted group-sub">
                          <strong>{r.name}</strong> · {r.cuisine} · ETA ~{r.min_eta_minutes} min
                        </span>
                        <div className="row" style={{ gap: "0.35rem", flexWrap: "wrap" }}>
                          {r.matching_dishes.map((d) => (
                            <button
                              key={d.id}
                              type="button"
                              className="btn btn-sm"
                              disabled={busy}
                              onClick={() => void handleAddDish(d.id)}
                            >
                              + {d.name} ({formatINR(d.price)})
                            </button>
                          ))}
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              <div className="group-actions">
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  disabled={busy || myItems.length === 0}
                  onClick={() => void handleConfirmMyOrder()}
                >
                  <IconCheck size={14} />
                  Confirm order ({formatINR(mySubtotal)})
                </button>
                {selected.is_host && (
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm"
                    disabled={busy}
                    onClick={() => setCancelTarget(selected.id)}
                  >
                    Cancel group
                  </button>
                )}
              </div>
            </>
          )}

          {/* STATE D: OPEN & NON-HOST confirmed -> ONLY "Your order is saved" */}
          {selected.status === "OPEN" && !selected.is_host && myConfirmed && (
            <div className="group-saved-card" role="status">
              <div className="row" style={{ gap: "0.45rem" }}>
                <span className="group-check-icon" aria-hidden="true">
                  <IconCheck size={14} />
                </span>
                <strong>Your order is saved</strong>
              </div>
              <p className="muted group-sub">
                Pay on Delivery · Your order will appear in your Orders tab once the host places the
                group order.
              </p>
              <div className="group-own-summary">
                <strong className="group-label">
                  {selected.restaurant_name ?? "Your restaurant"} · {formatINR(mySubtotal)}
                </strong>
                <ul className="group-item-list">
                  {myItems.map((it) => (
                    <li key={it.id} className="group-item-row">
                      <span>
                        {it.quantity}× {it.dish_name}
                      </span>
                      <span className="tabular">{formatINR(it.line_total)}</span>
                    </li>
                  ))}
                </ul>
              </div>
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                style={{ alignSelf: "flex-start" }}
                disabled={busy}
                onClick={() => void handleUnconfirmMyOrder()}
              >
                Edit order
              </button>
            </div>
          )}

          {/* STATE E: OPEN & HOST confirmed -> Member IDs + Checkmarks + Joint/Solo + Place Order */}
          {selected.status === "OPEN" && selected.is_host && myConfirmed && (
            <div className="group-host-board" aria-label="Host confirmation status">
              <div className="between" style={{ gap: "0.5rem", flexWrap: "wrap" }}>
                <div>
                  <strong className="group-label" style={{ marginBottom: 0 }}>
                    {allConfirmed
                      ? "All members confirmed — ready to place order"
                      : "Waiting for members to confirm"}
                  </strong>
                  <span className="muted group-sub">
                    {selected.confirmed_count ?? 0} / {selected.member_count ?? selected.members.length}{" "}
                    confirmed
                  </span>
                </div>
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  disabled={busy}
                  onClick={() => void handleUnconfirmMyOrder()}
                >
                  Edit my order
                </button>
              </div>

              <ul className="group-status-list">
                {selected.members.map((m) => (
                  <li
                    key={m.id}
                    className={`group-status-row${m.is_confirmed ? " confirmed" : " pending"}`}
                  >
                    <div className="row" style={{ gap: "0.45rem" }}>
                      {m.is_confirmed ? (
                        <span className="group-check-icon" aria-label="Confirmed">
                          <IconCheck size={13} />
                        </span>
                      ) : (
                        <span className="group-pending-spacer" aria-hidden="true" />
                      )}
                      <code className="mono group-member-id">{m.user_id ?? m.id}</code>
                      {m.is_me && <span className="badge badge-neutral">Host</span>}
                    </div>
                    {m.is_confirmed ? (
                      <span className="muted group-sub">
                        {m.restaurant_name ?? "Confirmed"}
                        {m.eta_minutes != null ? ` · ~${m.eta_minutes} min` : ""}
                        {m.subtotal != null ? ` · ${formatINR(m.subtotal)}` : ""}
                      </span>
                    ) : (
                      <span className="muted group-sub">Not confirmed</span>
                    )}
                  </li>
                ))}
              </ul>

              <div className="group-mode-box" role="radiogroup" aria-label="Delivery mode">
                <strong className="group-label">Delivery mode (before placing)</strong>
                <div className="group-mode-options">
                  <button
                    type="button"
                    role="radio"
                    aria-checked={activeMode === "JOINT"}
                    className={`group-mode-btn${activeMode === "JOINT" ? " active" : ""}`}
                    disabled={busy}
                    onClick={() => void handleDeliveryModeChange("JOINT")}
                  >
                    <strong>Joint</strong>
                    <span className="muted group-sub">Send all orders to host&apos;s address</span>
                  </button>
                  <button
                    type="button"
                    role="radio"
                    aria-checked={activeMode === "SOLO"}
                    className={`group-mode-btn${activeMode === "SOLO" ? " active" : ""}`}
                    disabled={busy}
                    onClick={() => void handleDeliveryModeChange("SOLO")}
                  >
                    <strong>Solo</strong>
                    <span className="muted group-sub">
                      Send each order to each person&apos;s address
                    </span>
                  </button>
                </div>
              </div>

              <div className="group-actions">
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  disabled={busy || !allConfirmed}
                  onClick={() => void handlePreviewCheckout()}
                >
                  <IconShield size={14} />
                  {allConfirmed
                    ? "Place order"
                    : "Place order (waiting for everyone to confirm)"}
                </button>
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  disabled={busy}
                  onClick={() => setCancelTarget(selected.id)}
                >
                  Cancel group
                </button>
              </div>

              {preview && (
                <div className="approval-card" role="region" aria-label="Group checkout preview">
                  <div className="between">
                    <strong>
                      Final checkout · {preview.restaurant_name} ·{" "}
                      {preview.delivery_mode === "SOLO" ? "Solo" : "Joint"}
                    </strong>
                    <strong className="tabular">{formatINR(preview.total)}</strong>
                  </div>
                  <p className="muted group-sub">
                    {preview.item_count} item(s) · No added fees or taxes · Pay on Delivery only · ETA{" "}
                    {preview.min_eta_minutes !== undefined &&
                    preview.max_eta_minutes !== undefined &&
                    preview.min_eta_minutes !== preview.max_eta_minutes
                      ? `${preview.min_eta_minutes}–${preview.max_eta_minutes} min`
                      : `~${preview.eta_minutes} min`}
                  </p>
                  {preview.member_orders && preview.member_orders.length > 0 && (
                    <ul className="group-item-list">
                      {preview.member_orders.map((mo) => (
                        <li key={mo.member_id} className="group-item-row">
                          <div>
                            <code className="mono group-member-id">{mo.user_id}</code>
                            <span className="muted group-sub">
                              {" "}
                              · {mo.restaurant_name} · ~{mo.eta_minutes} min · {mo.delivery_target}
                            </span>
                          </div>
                          <span className="tabular">{formatINR(mo.subtotal)}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                  {preview.high_value_required && !preview.high_value_approved && (
                    <div className="row" style={{ gap: "0.5rem", flexWrap: "wrap" }}>
                      <label className="group-hv-check">
                        <input
                          type="checkbox"
                          checked={hvConfirmed}
                          onChange={(e) => setHvConfirmed(e.target.checked)}
                        />
                        I approve this high-value group order (&gt; ₹2,000) as host.
                      </label>
                      <button
                        type="button"
                        className="btn btn-sm"
                        disabled={busy || !hvConfirmed}
                        onClick={() => void handleApproveHighValue()}
                      >
                        Approve above ₹2,000
                      </button>
                    </div>
                  )}
                  {preview.high_value_required && preview.high_value_approved && (
                    <p className="banner banner-ok" style={{ margin: "0.25rem 0" }}>
                      High-value approval recorded on server.
                    </p>
                  )}
                  <button
                    type="button"
                    className="btn btn-primary btn-sm"
                    disabled={
                      busy || (preview.high_value_required && !preview.high_value_approved)
                    }
                    onClick={() => void handleCheckout()}
                  >
                    Place group order ({formatINR(preview.total)})
                  </button>
                </div>
              )}
            </div>
          )}
        </div>
      )}
      {cancelTarget && selected?.id === cancelTarget && (
        <ConfirmDialog
          title="Cancel group order?"
          description={`Cancel "${selected.title}" for everyone in the group?`}
          confirmLabel="Cancel group"
          cancelLabel="Keep group"
          danger
          busy={busy}
          onCancel={() => setCancelTarget(null)}
          onConfirm={async () => {
            await handleCancel();
            setCancelTarget(null);
          }}
        />
      )}
    </section>
  );
}
