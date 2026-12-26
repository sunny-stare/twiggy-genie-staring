import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api, ApiError } from "../lib/api";
import { formatINR } from "../lib/events";
import type {
  GroupCheckoutPreviewResponse,
  GroupOrderView,
  OrderResponse,
  ProfileResponse,
  RestaurantDiscoveryItem,
} from "../types/api";
import { IconCopy, IconRefresh, IconShield, IconUsers, IconX } from "./Icons";

interface GroupOrderPanelProps {
  token: string;
  profile: ProfileResponse;
  pendingInviteToken?: string | null;
  extraShareTokens?: Record<string, string>;
  onInviteConsumed?: () => void;
  onOrderPlaced: (order: OrderResponse) => Promise<void>;
}

/**
 * Real shared-link collaborative group ordering.
 * - Each friend joins with their OWN account (never shared bearer tokens).
 * - Each member's added dish is validated against their OWN diet/allergen profile.
 * - Other members see only display labels, dishes, quantities, and prices (zero allergy leaks).
 * - Host is single payer; orders > ₹2,000 require explicit second approval checkbox.
 */
export function GroupOrderPanel({
  token,
  profile,
  pendingInviteToken,
  extraShareTokens,
  onInviteConsumed,
  onOrderPlaced,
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
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);

  const selected = groups.find((g) => g.id === selectedId) ?? groups[0] ?? null;

  const refreshGroups = useCallback(async () => {
    try {
      const list = await api.listGroups(token);
      setGroups(list);
      if (list.length > 0) {
        setSelectedId((prev) => prev ?? list[0].id);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load group orders.");
    }
  }, [token]);

  useEffect(() => {
    void refreshGroups();
  }, [refreshGroups]);

  // Lightweight 10s poll while viewing an OPEN group order so friends' items appear live.
  useEffect(() => {
    if (!selected || selected.status !== "OPEN") return;
    const id = window.setInterval(() => {
      void api
        .getGroup(token, selected.id)
        .then((fresh) => {
          setGroups((prev) => prev.map((g) => (g.id === fresh.id ? fresh : g)));
        })
        .catch(() => {
          // ignore transient poll error
        });
    }, 10_000);
    return () => window.clearInterval(id);
  }, [token, selected?.id, selected?.status]);

  const handleJoinToken = useCallback(
    async (raw: string) => {
      const cleaned = raw.trim();
      if (!cleaned) return;
      // Accept full URL (`?group=xyz`) or bare invite token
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
      setBusy(true);
      setError(null);
      setInfo(null);
      try {
        const joined = await api.joinGroup(token, invite);
        setGroups((prev) => [joined, ...prev.filter((g) => g.id !== joined.id)]);
        setSelectedId(joined.id);
        setJoinInput("");
        setInfo(`Joined "${joined.title}" in ${joined.city}. Add items safe for your own profile.`);
      } catch (err) {
        setError(err instanceof ApiError ? err.message : "Could not join group order.");
      } finally {
        setBusy(false);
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
    setBusy(true);
    setError(null);
    setInfo(null);
    try {
      const created = await api.createGroup(token, title.trim() || "Team lunch");
      setGroups((prev) => [created, ...prev]);
      setSelectedId(created.id);
      if (created.invite_token) {
        setShareTokens((prev) => ({ ...prev, [created.id]: created.invite_token! }));
      }
      setInfo("Group created! Share the invite link so friends can add their own safe dishes.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not create group order.");
    } finally {
      setBusy(false);
    }
  }

  async function handleSearchDishes(e: FormEvent) {
    e.preventDefault();
    setError(null);
    const needle = dishQuery.trim().toLowerCase();
    const lockedRest = selected?.restaurant_id;
    try {
      if (lockedRest) {
        const menu = await api.getMenu(token, lockedRest);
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

  async function handleRemoveItem(itemId: string) {
    if (!selected) return;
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

  async function handlePreviewCheckout() {
    if (!selected) return;
    setBusy(true);
    setError(null);
    setHvConfirmed(false);
    try {
      const p = await api.previewGroupCheckout(token, selected.id);
      setPreview(p);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not preview group checkout.");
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
      );
      setPreview(null);
      setHvConfirmed(false);
      await refreshGroups();
      await onOrderPlaced(order);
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

  return (
    <section className="group-panel" aria-label="Shared-link group ordering">
      <div className="card group-header-card">
        <div className="row" style={{ gap: "0.45rem" }}>
          <IconUsers size={18} className="text-accent" />
          <h2>Group Orders (Shared Link)</h2>
        </div>
        <p className="muted group-sub">
          Friends join with their own account. Each item is validated against that member&apos;s own
          diet &amp; allergen profile — other members never see your allergies or email.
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
            <button type="submit" className="btn btn-primary btn-sm" disabled={busy}>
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
              disabled={busy || !joinInput.trim()}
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
              }}
            >
              {g.title} ({g.status})
            </button>
          ))}
        </div>
      )}

      {selected && (
        <div className="card group-detail-card">
          <div className="between">
            <div>
              <h3>{selected.title}</h3>
              <span className="muted group-sub">
                {selected.city}
                {selected.restaurant_name ? ` · Locked to ${selected.restaurant_name}` : " · Pick first item to lock restaurant"}
                {" · "}v{selected.version}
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

          {shareUrl && selected.status === "OPEN" && (
            <div className="group-share-box">
              <span className="mono group-share-url">{shareUrl}</span>
              <button type="button" className="btn btn-sm" onClick={() => void handleCopy()}>
                <IconCopy size={13} />
                {copied ? "Copied!" : "Copy invite link"}
              </button>
            </div>
          )}

          <div className="group-members">
            <strong className="group-label">Members ({selected.members.length})</strong>
            <div className="row" style={{ gap: "0.35rem", flexWrap: "wrap" }}>
              {selected.members.map((m) => (
                <span key={m.id} className="badge badge-neutral">
                  {m.display_label}
                  {m.is_host ? " (Host)" : ""}
                  {m.is_me ? " · You" : ""}
                </span>
              ))}
            </div>
          </div>

          <div className="group-items">
            <strong className="group-label">
              Items ({selected.items.length}) · Total {formatINR(selected.total)}
            </strong>
            {selected.items.length === 0 ? (
              <p className="muted group-sub">No items yet. Search dishes safe for your profile below.</p>
            ) : (
              <ul className="group-item-list">
                {selected.items.map((it) => (
                  <li key={it.id} className="group-item-row">
                    <div>
                      <strong>
                        {it.quantity}× {it.dish_name}
                      </strong>
                      <span className="muted group-sub"> · added by {it.member_label}</span>
                    </div>
                    <div className="row" style={{ gap: "0.45rem" }}>
                      <span className="tabular">{formatINR(it.line_total)}</span>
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

          {selected.status === "OPEN" && (
            <div className="group-picker">
              <strong className="group-label">Add dishes safe for your profile</strong>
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
                  {searchResults.slice(0, 4).map((r) => (
                    <div key={r.id} className="group-rest-block">
                      <span className="muted group-sub">
                        <strong>{r.name}</strong> · {r.cuisine}
                      </span>
                      <div className="row" style={{ gap: "0.35rem", flexWrap: "wrap" }}>
                        {r.matching_dishes.slice(0, 3).map((d) => (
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
          )}

          {selected.is_host && selected.status === "OPEN" && (
            <div className="group-actions">
              <button
                type="button"
                className="btn btn-primary btn-sm"
                disabled={busy || selected.items.length === 0}
                onClick={() => void handlePreviewCheckout()}
              >
                <IconShield size={14} />
                Preview host checkout
              </button>
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                disabled={busy}
                onClick={() => void handleCancel()}
              >
                Cancel group
              </button>
            </div>
          )}

          {preview && selected.is_host && selected.status === "OPEN" && (
            <div className="approval-card" role="region" aria-label="Group checkout preview">
              <div className="between">
                <strong>Host checkout · {preview.restaurant_name}</strong>
                <strong className="tabular">{formatINR(preview.total)}</strong>
              </div>
              <p className="muted group-sub">
                {preview.item_count} item(s) · ETA ~{preview.eta_minutes} min · Each member&apos;s
                items checked against their own diet/allergen profile.
              </p>
              {!preview.within_host_budget && (
                <p className="text-danger">
                  Exceeds your host budget ({formatINR(preview.host_budget ?? 0)}).
                </p>
              )}
              {preview.high_value_required && !preview.high_value_approved && (
                <div className="row" style={{ gap: "0.5rem", flexWrap: "wrap" }}>
                  <label className="group-hv-check">
                    <input
                      type="checkbox"
                      checked={hvConfirmed}
                      onChange={(e) => setHvConfirmed(e.target.checked)}
                    />
                    I approve this high-value group order (&gt; ₹2,000) as host payer.
                  </label>
                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={busy || !hvConfirmed || !preview.within_host_budget}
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
                  busy ||
                  !preview.within_host_budget ||
                  (preview.high_value_required && !preview.high_value_approved)
                }
                onClick={() => void handleCheckout()}
              >
                Place group order ({formatINR(preview.total)})
              </button>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
