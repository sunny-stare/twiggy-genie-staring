import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api, ApiError } from "../lib/api";
import { CITY_OPTIONS, formatINR } from "../lib/events";
import type {
  CartResponse,
  MenuResponse,
  ProfileResponse,
  SearchRestaurantsResponse,
} from "../types/api";

interface DiscoveryPanelProps {
  token: string;
  profile: ProfileResponse;
  cart: CartResponse | null;
  onAddDish: (dishId: string, replaceRestaurant?: boolean) => Promise<void>;
}

export function DiscoveryPanel({ token, profile, cart, onAddDish }: DiscoveryPanelProps) {
  const [city, setCity] = useState(profile.city);
  const [query, setQuery] = useState("");
  const [maxPrice, setMaxPrice] = useState("");
  const [maxEta, setMaxEta] = useState("");
  const [spicy, setSpicy] = useState(false);
  const [results, setResults] = useState<SearchRestaurantsResponse | null>(null);
  const [selectedMenu, setSelectedMenu] = useState<MenuResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [addingId, setAddingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setCity(profile.city);
  }, [profile.city]);

  const runSearch = useCallback(async () => {
    setBusy(true);
    setError(null);
    try {
      const res = await api.searchRestaurants(token, {
        city,
        query: query.trim() || undefined,
        max_price: maxPrice.trim() ? Number(maxPrice) : undefined,
        max_eta: maxEta.trim() ? Number(maxEta) : undefined,
        spicy: spicy || undefined,
        limit: 20,
      });
      setResults(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load restaurants.");
    } finally {
      setBusy(false);
    }
  }, [token, city, query, maxPrice, maxEta, spicy]);

  useEffect(() => {
    void runSearch();
  }, [runSearch]);

  async function openMenu(restaurantId: string) {
    setError(null);
    try {
      const menu = await api.getMenu(token, restaurantId);
      setSelectedMenu(menu);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load menu.");
    }
  }

  async function handleAdd(dishId: string, restaurantId: string) {
    setAddingId(dishId);
    setError(null);
    const conflictRestaurant =
      cart && cart.items.length > 0 && cart.restaurant_id && cart.restaurant_id !== restaurantId;
    try {
      await onAddDish(dishId, false);
    } catch (err) {
      if (
        conflictRestaurant &&
        err instanceof ApiError &&
        (err.code === "DIFFERENT_RESTAURANT" || err.status === 409)
      ) {
        if (window.confirm("Your cart has items from another restaurant. Replace your cart?")) {
          await onAddDish(dishId, true);
        }
      } else {
        setError(err instanceof ApiError ? err.message : "Could not add dish.");
      }
    } finally {
      setAddingId(null);
    }
  }

  function handleFormSubmit(e: FormEvent) {
    e.preventDefault();
    void runSearch();
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "0.85rem" }}>
      <form className="card filters-bar" onSubmit={handleFormSubmit}>
        <div className="field">
          <label htmlFor="disc-query">Search dish or cuisine</label>
          <input
            id="disc-query"
            className="input"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Dosa, biryani, paneer…"
          />
        </div>
        <div className="field">
          <label htmlFor="disc-city">City</label>
          <select
            id="disc-city"
            className="select"
            value={city}
            onChange={(e) => setCity(e.target.value)}
          >
            {CITY_OPTIONS.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="disc-price">Max price (₹)</label>
          <input
            id="disc-price"
            className="input"
            type="number"
            min={0}
            value={maxPrice}
            onChange={(e) => setMaxPrice(e.target.value)}
            placeholder="e.g. 350"
          />
        </div>
        <div className="field">
          <label htmlFor="disc-eta">Max ETA (min)</label>
          <input
            id="disc-eta"
            className="input"
            type="number"
            min={0}
            value={maxEta}
            onChange={(e) => setMaxEta(e.target.value)}
            placeholder="e.g. 35"
          />
        </div>
        <div className="row">
          <label className="chip" style={{ cursor: "pointer", display: "inline-flex", gap: "0.35rem" }}>
            <input
              type="checkbox"
              checked={spicy}
              onChange={(e) => setSpicy(e.target.checked)}
            />
            Spicy
          </label>
          <button type="submit" className="btn btn-primary" disabled={busy}>
            {busy ? "Loading…" : "Filter"}
          </button>
        </div>
      </form>

      {error && (
        <div className="banner banner-error" role="alert">
          <span>{error}</span>
        </div>
      )}

      {selectedMenu && (
        <div className="card">
          <div className="between" style={{ marginBottom: "0.5rem" }}>
            <div>
              <h2 style={{ margin: 0, fontSize: "1.15rem" }}>{selectedMenu.restaurant.name}</h2>
              <p className="muted" style={{ margin: 0 }}>
                {selectedMenu.restaurant.cuisine} · {selectedMenu.restaurant.city} · ⭐{" "}
                {selectedMenu.restaurant.rating.toFixed(1)} ·{" "}
                {selectedMenu.restaurant.is_open ? "Open now" : "Closed"}
              </p>
            </div>
            <button type="button" className="btn btn-sm" onClick={() => setSelectedMenu(null)}>
              Back to list
            </button>
          </div>
          <div className="dish-grid">
            {selectedMenu.dishes.map((dish) => (
              <div
                key={dish.id}
                className={`dish-card ${dish.eligible ? "" : "blocked"}`}
              >
                <div className="between">
                  <strong style={{ fontSize: "0.92rem" }}>{dish.name}</strong>
                  <span className={`badge ${dish.eligible ? "badge-ok" : "badge-danger"}`}>
                    {dish.eligible ? "Safe" : dish.error_code ?? "Blocked"}
                  </span>
                </div>
                <div className="row">
                  <span className="badge badge-neutral">{dish.veg_type}</span>
                  {dish.jain_friendly && <span className="badge badge-accent">Jain</span>}
                  <span className="badge badge-neutral">Spice {dish.spice_level}/5</span>
                </div>
                {dish.allergens.length > 0 && (
                  <p className="muted" style={{ margin: 0 }}>
                    Allergens: {dish.allergens.join(", ")}
                  </p>
                )}
                {!dish.eligible && dish.reason && (
                  <p style={{ margin: 0, fontSize: "0.8rem", color: "var(--danger)" }}>
                    {dish.reason}
                  </p>
                )}
                <div className="dish-footer">
                  <strong>{formatINR(dish.price)}</strong>
                  <button
                    type="button"
                    className={`btn btn-sm ${dish.eligible ? "btn-primary" : ""}`}
                    disabled={!dish.eligible || addingId === dish.id}
                    onClick={() => handleAdd(dish.id, dish.restaurant_id)}
                  >
                    {addingId === dish.id ? "Adding…" : dish.eligible ? "Add" : "Blocked"}
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {!selectedMenu && results && (
        <>
          <div className="row">
            <span className="badge badge-ok">Diet: {results.effective_diet}</span>
            {results.effective_allergens.length > 0 && (
              <span className="badge badge-warn">
                Excluding: {results.effective_allergens.join(", ")}
              </span>
            )}
            <span className="muted">
              {results.total_restaurants} restaurants · {results.total_dishes} matching safe dishes
              {results.is_eta_estimated ? " · Estimated ETA" : ""}
            </span>
          </div>

          {results.conflict && (
            <div className="banner banner-warn">
              <span>{results.message ?? results.conflict}</span>
            </div>
          )}

          {results.restaurants.length === 0 ? (
            <div className="card">
              <p style={{ margin: 0 }}>No restaurants match the current safe filters.</p>
            </div>
          ) : (
            <div className="restaurant-list">
              {results.restaurants.map((r) => (
                <div key={r.id} className="card">
                  <div className="restaurant-head">
                    <div>
                      <h3 style={{ margin: 0, fontSize: "1.05rem" }}>{r.name}</h3>
                      <p className="muted" style={{ margin: 0 }}>
                        {r.cuisine} · {r.city} · ⭐ {r.rating.toFixed(1)} · ~{r.min_eta_minutes} min
                        ({r.distance_km.toFixed(1)} km)
                      </p>
                    </div>
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => openMenu(r.id)}
                    >
                      View full menu
                    </button>
                  </div>
                  <div className="dish-grid">
                    {r.matching_dishes.slice(0, 4).map((d) => (
                      <div key={d.id} className="dish-card">
                        <div className="between">
                          <strong style={{ fontSize: "0.9rem" }}>{d.name}</strong>
                          <span className="badge badge-neutral">Spice {d.spice_level}</span>
                        </div>
                        <span className="muted">
                          {d.veg_type}
                          {d.jain_friendly ? " · Jain" : ""} · ~{d.eta_minutes} min
                        </span>
                        <div className="dish-footer">
                          <strong>{formatINR(d.price)}</strong>
                          <button
                            type="button"
                            className="btn btn-primary btn-sm"
                            disabled={addingId === d.id}
                            onClick={() => handleAdd(d.id, d.restaurant_id)}
                          >
                            {addingId === d.id ? "Adding…" : "Add"}
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          )}
        </>
      )}
    </div>
  );
}
