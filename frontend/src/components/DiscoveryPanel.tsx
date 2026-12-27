import { useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { api, ApiError } from "../lib/api";
import { CITY_OPTIONS, formatINR } from "../lib/events";
import {
  formatEtaLabel,
  formatSpice,
  humanizeAllergen,
  humanizeBlockCode,
  humanizeDiet,
} from "../lib/format";
import type {
  CartResponse,
  MenuDishItem,
  MenuResponse,
  ProfileResponse,
  SearchRestaurantsResponse,
} from "../types/api";
import { ConfirmDialog } from "./ConfirmDialog";
import { FavoritesComboBar } from "./FavoritesComboBar";
import {
  IconArrowLeft,
  IconChevronDown,
  IconChevronUp,
  IconHeart,
  IconSearch,
  IconSliders,
  IconSparkles,
  IconStar,
} from "./Icons";

interface DiscoveryPanelProps {
  token: string;
  profile: ProfileResponse;
  cart: CartResponse | null;
  onAddDish: (dishId: string, replaceRestaurant?: boolean) => Promise<void>;
  onAskGenie: (prompt: string) => void;
  /** E2 extension slot: personalized safe recommendations above filtered list. */
  recommendationsSlot?: ReactNode;
  /** E2 extension slot: AI-suggested alternatives when zero restaurants match. */
  zeroMatchAlternativesSlot?: ReactNode;
}

interface PendingReplace {
  dishId: string;
  dishName: string;
  restaurantName: string;
}

function humanizeDishBlockReason(dish: MenuDishItem, profileDiet: string): string {
  if (dish.error_code === "INELIGIBLE_DIET" || dish.error_code === "DIET_MISMATCH") {
    return `Not eligible for your ${humanizeDiet(profileDiet).toLowerCase()} diet (${dish.veg_type}${dish.jain_friendly ? ", Jain" : ""}).`;
  }
  if (dish.error_code === "ALLERGEN_CONFLICT" && dish.allergens.length > 0) {
    return `Contains excluded allergen: ${dish.allergens.map(humanizeAllergen).join(", ")}.`;
  }
  if (dish.error_code === "ALLERGEN_UNKNOWN" || dish.error_code === "METADATA_CONFLICT") {
    return "Blocked until allergen metadata is verified.";
  }
  if (dish.error_code === "RESTAURANT_CLOSED") {
    return "Restaurant is currently closed.";
  }
  return dish.reason ?? "Blocked by your active safety policy.";
}

export function DiscoveryPanel({
  token,
  profile,
  cart,
  onAddDish,
  onAskGenie,
  recommendationsSlot,
  zeroMatchAlternativesSlot,
}: DiscoveryPanelProps) {
  const [city, setCity] = useState(profile.city);
  const [query, setQuery] = useState("");
  const [maxPrice, setMaxPrice] = useState("");
  const [maxEta, setMaxEta] = useState("");
  const [spicy, setSpicy] = useState(false);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [results, setResults] = useState<SearchRestaurantsResponse | null>(null);
  const [selectedMenu, setSelectedMenu] = useState<MenuResponse | null>(null);
  const [menuLoading, setMenuLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [addingId, setAddingId] = useState<string | null>(null);
  const [pendingReplace, setPendingReplace] = useState<PendingReplace | null>(null);
  const [favoriteIds, setFavoriteIds] = useState<Set<string>>(new Set());
  const [favoritesVersion, setFavoritesVersion] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const searchSeqRef = useRef(0);
  const menuSeqRef = useRef(0);
  const lastProfileVersionRef = useRef(profile.version);

  const handleFavoritesLoaded = useCallback((ids: Set<string>) => {
    setFavoriteIds(ids);
  }, []);

  async function toggleFavorite(dishId: string) {
    const isFav = favoriteIds.has(dishId);
    try {
      if (isFav) {
        await api.removeFavorite(token, dishId);
        setFavoriteIds((prev) => {
          const next = new Set(prev);
          next.delete(dishId);
          return next;
        });
      } else {
        const list = await api.addFavorite(token, dishId);
        setFavoriteIds(new Set(list.map((f) => f.dish_id)));
      }
      setFavoritesVersion((v) => v + 1);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not update favorite.");
    }
  }

  useEffect(() => {
    setCity(profile.city);
  }, [profile.city]);

  const activeFilterCount =
    (city !== profile.city ? 1 : 0) +
    (maxPrice.trim() ? 1 : 0) +
    (maxEta.trim() ? 1 : 0) +
    (spicy ? 1 : 0);

  const runSearch = useCallback(async () => {
    const seq = ++searchSeqRef.current;
    setBusy(true);
    setError(null);
    try {
      const res = await api.searchRestaurants(token, {
        city,
        query: query.trim() || undefined,
        max_price: maxPrice.trim() ? Number(maxPrice) : undefined,
        max_eta: maxEta.trim() ? Number(maxEta) : undefined,
        spicy: spicy || undefined,
        include_closed: true,
        limit: 20,
      });
      if (seq !== searchSeqRef.current) return;
      setResults(res);
    } catch (err) {
      if (seq !== searchSeqRef.current) return;
      setError(err instanceof ApiError ? err.message : "Could not load restaurants.");
    } finally {
      if (seq === searchSeqRef.current) {
        setBusy(false);
      }
    }
  }, [token, city, query, maxPrice, maxEta, spicy, profile.version]);

  const hasSearchedOnceRef = useRef(false);
  useEffect(() => {
    if (!hasSearchedOnceRef.current) {
      hasSearchedOnceRef.current = true;
      void runSearch();
      return;
    }
    const timer = window.setTimeout(() => {
      void runSearch();
    }, 200);
    return () => window.clearTimeout(timer);
  }, [runSearch]);

  async function openMenu(restaurantId: string) {
    const seq = ++menuSeqRef.current;
    setMenuLoading(true);
    setError(null);
    try {
      const menu = await api.getMenu(token, restaurantId);
      if (seq !== menuSeqRef.current) return;
      setSelectedMenu(menu);
    } catch (err) {
      if (seq !== menuSeqRef.current) return;
      setError(err instanceof ApiError ? err.message : "Could not load menu.");
    } finally {
      if (seq === menuSeqRef.current) {
        setMenuLoading(false);
      }
    }
  }

  useEffect(() => {
    if (lastProfileVersionRef.current !== profile.version) {
      lastProfileVersionRef.current = profile.version;
      if (selectedMenu) {
        void openMenu(selectedMenu.restaurant.id);
      }
    }
  }, [profile.version]);

  async function handleAdd(
    dishId: string,
    dishName: string,
    restaurantId: string,
    restaurantName: string,
  ) {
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
        err.status === 409 &&
        (err.code === "DIFFERENT_RESTAURANT" ||
          Boolean(err.detail && "restaurant_conflict" in err.detail))
      ) {
        setPendingReplace({ dishId, dishName, restaurantName });
      } else {
        setError(err instanceof ApiError ? err.message : "Could not add dish.");
      }
    } finally {
      setAddingId(null);
    }
  }

  async function confirmReplaceCart() {
    if (!pendingReplace) return;
    setAddingId(pendingReplace.dishId);
    setError(null);
    try {
      await onAddDish(pendingReplace.dishId, true);
      setPendingReplace(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not replace cart.");
    } finally {
      setAddingId(null);
    }
  }

  function handleFormSubmit(e: FormEvent) {
    e.preventDefault();
    void runSearch();
  }

  function handleResetFilters() {
    setQuery("");
    setCity(profile.city);
    setMaxPrice("");
    setMaxEta("");
    setSpicy(false);
  }

  const budgetText = profile.budget !== null ? ` under ${formatINR(profile.budget)}` : "";

  return (
    <div className="discovery-stack">
      <form className="card discovery-filters" onSubmit={handleFormSubmit}>
        <div className="discovery-search-row">
          <div className="search-input-wrap">
            <IconSearch size={16} className="search-input-icon" />
            <input
              id="disc-query"
              className="input search-input"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search dosa, biryani, paneer…"
              aria-label="Search dish or cuisine"
            />
          </div>
          <button
            type="button"
            className="btn filter-toggle-btn"
            aria-expanded={filtersOpen}
            aria-controls="disc-extra-filters"
            onClick={() => setFiltersOpen((prev) => !prev)}
          >
            <IconSliders size={15} />
            <span>Filters{activeFilterCount > 0 ? ` (${activeFilterCount})` : ""}</span>
            {filtersOpen ? <IconChevronUp size={15} /> : <IconChevronDown size={15} />}
          </button>
          <button type="submit" className="btn btn-primary" disabled={busy}>
            {busy ? "Loading…" : "Search"}
          </button>
        </div>

        <div
          id="disc-extra-filters"
          className={`discovery-extra-filters ${filtersOpen ? "open" : ""}`}
        >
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
            <label htmlFor="disc-price">Max checkout total (₹)</label>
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
          <div className="row filter-chips-row">
            <button
              type="button"
              className={`chip ${spicy ? "selected" : ""}`}
              aria-pressed={spicy}
              onClick={() => setSpicy((prev) => !prev)}
            >
              Spicy only
            </button>
            {(activeFilterCount > 0 || query.trim()) && (
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                onClick={handleResetFilters}
              >
                Reset
              </button>
            )}
          </div>
        </div>
      </form>

      {error && (
        <div className="banner banner-error" role="alert">
          <span>{error}</span>
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => void runSearch()}>
            Retry
          </button>
        </div>
      )}

      {menuLoading && !selectedMenu && (
        <div className="card">
          <div className="skeleton skeleton-title" />
          <div className="dish-grid">
            {[0, 1, 2].map((i) => (
              <div key={i} className="skeleton skeleton-card" />
            ))}
          </div>
        </div>
      )}

      {selectedMenu && (
        <div className="card">
          <div className="restaurant-head menu-detail-head">
            <div>
              <h2 className="restaurant-title">{selectedMenu.restaurant.name}</h2>
              <p className="muted restaurant-meta">
                <span>{selectedMenu.restaurant.cuisine}</span>
                <span>·</span>
                <span>{selectedMenu.restaurant.city}</span>
                <span>·</span>
                <span className="inline-rating">
                  <IconStar size={13} />
                  {selectedMenu.restaurant.rating.toFixed(1)}
                </span>
                <span>·</span>
                <span className={selectedMenu.restaurant.is_open ? "text-ok" : "text-danger"}>
                  {selectedMenu.restaurant.is_open ? "Open now" : "Closed"}
                </span>
              </p>
            </div>
            <div className="row">
              <button
                type="button"
                className="btn btn-sm btn-genie-soft"
                onClick={() =>
                  onAskGenie(
                    `Recommend safe ${humanizeDiet(profile.diet).toLowerCase()} dishes from ${selectedMenu.restaurant.name}${budgetText}`,
                  )
                }
              >
                <IconSparkles size={14} />
                Ask Genie
              </button>
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => setSelectedMenu(null)}
              >
                <IconArrowLeft size={14} />
                Back
              </button>
            </div>
          </div>

          <div className="dish-grid">
            {selectedMenu.dishes.map((dish) => {
              const safeLabel = dish.eligible ? "Safe" : humanizeBlockCode(dish.error_code);
              const reasonText = !dish.eligible
                ? humanizeDishBlockReason(dish, profile.diet)
                : null;
              return (
                <article
                  key={dish.id}
                  className={`dish-card ${dish.eligible ? "" : "blocked"}`}
                >
                  <div className="dish-card-head">
                    <strong className="dish-name">{dish.name}</strong>
                    <span
                      className={`badge ${dish.eligible ? "badge-ok" : "badge-danger"}`}
                      title={dish.error_code ?? undefined}
                    >
                      {safeLabel}
                    </span>
                  </div>
                  <div className="row dish-badges">
                    <span className="badge badge-neutral">{humanizeDiet(dish.veg_type)}</span>
                    {dish.jain_friendly && <span className="badge badge-accent">Jain</span>}
                    <span className="badge badge-neutral">{formatSpice(dish.spice_level)}</span>
                  </div>
                  {dish.allergens.length > 0 && (
                    <p className="muted dish-allergens">
                      Allergens: {dish.allergens.map(humanizeAllergen).join(", ")}
                    </p>
                  )}
                  {reasonText && (
                    <p className="dish-reason" title={dish.reason ?? undefined}>
                      {reasonText}
                    </p>
                  )}
                  <div className="dish-footer">
                    <strong className="tabular dish-price">{formatINR(dish.price)}</strong>
                    <div className="row" style={{ gap: "0.35rem" }}>
                      <button
                        type="button"
                        className={`icon-btn fav-heart-btn${favoriteIds.has(dish.id) ? " active" : ""}`}
                        aria-pressed={favoriteIds.has(dish.id)}
                        aria-label={
                          favoriteIds.has(dish.id)
                            ? `Remove ${dish.name} from favorites`
                            : `Save ${dish.name} to favorites`
                        }
                        onClick={() => void toggleFavorite(dish.id)}
                      >
                        <IconHeart size={14} filled={favoriteIds.has(dish.id)} />
                      </button>
                      <button
                        type="button"
                        className="icon-btn icon-btn-genie-sm"
                        title={
                          dish.eligible
                            ? `Ask Genie to build a meal around ${dish.name}`
                            : `Ask Genie for a safe alternative to ${dish.name}`
                        }
                        aria-label={
                          dish.eligible
                            ? `Ask Genie about ${dish.name}`
                            : `Ask Genie for a safe alternative to ${dish.name}`
                        }
                        onClick={() =>
                          onAskGenie(
                            dish.eligible
                              ? `Build a safe meal around ${dish.name} from ${selectedMenu.restaurant.name}${budgetText}`
                              : `Find a safe alternative to ${dish.name} at ${selectedMenu.restaurant.name}${budgetText}`,
                          )
                        }
                      >
                        <IconSparkles size={14} />
                      </button>
                      <button
                        type="button"
                        className={`btn btn-sm ${dish.eligible ? "btn-primary" : ""}`}
                        disabled={!dish.eligible || addingId === dish.id}
                        onClick={() =>
                          handleAdd(
                            dish.id,
                            dish.name,
                            dish.restaurant_id,
                            selectedMenu.restaurant.name,
                          )
                        }
                      >
                        {addingId === dish.id ? "Adding…" : dish.eligible ? "Add" : "Blocked"}
                      </button>
                    </div>
                  </div>
                </article>
              );
            })}
          </div>
        </div>
      )}

      {!selectedMenu && !results && busy && (
        <div className="restaurant-list">
          {[0, 1].map((i) => (
            <div key={i} className="card">
              <div className="skeleton skeleton-title" />
              <div className="skeleton skeleton-text" />
              <div className="dish-grid">
                {[0, 1, 2].map((j) => (
                  <div key={j} className="skeleton skeleton-card" />
                ))}
              </div>
            </div>
          ))}
        </div>
      )}

      {!selectedMenu && results && (
        <>
          {recommendationsSlot}
          <FavoritesComboBar
            token={token}
            profile={profile}
            onAddDish={onAddDish}
            onAskGenie={onAskGenie}
            favoritesVersion={favoritesVersion}
            onFavoritesLoaded={handleFavoritesLoaded}
          />

          <div className="discovery-summary">
            <span className="badge badge-ok">
              {humanizeDiet(results.effective_diet)}
            </span>
            {results.effective_allergens.length > 0 && (
              <span className="badge badge-warn">
                Excluding {results.effective_allergens.map(humanizeAllergen).join(", ")}
              </span>
            )}
            <span className="muted tabular">
              {results.total_restaurants} restaurants · {results.total_dishes} safe dishes
              {results.is_eta_estimated ? " · Estimated ETA" : ""}
            </span>
          </div>

          {results.conflict && (
            <div className="banner banner-warn">
              <span>{results.message ?? results.conflict}</span>
            </div>
          )}

          {results.restaurants.length === 0 && (results.closed_restaurants?.length ?? 0) === 0 ? (
            <div className="card empty-state">
              <IconSearch size={24} className="empty-state-icon" />
              <h3>No matching safe restaurants</h3>
              <p className="muted">
                No open restaurants in {city} match these filters under your active safety policy.
              </p>
              <div className="row" style={{ justifyContent: "center" }}>
                <button type="button" className="btn btn-sm" onClick={handleResetFilters}>
                  Clear filters
                </button>
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  onClick={() =>
                    onAskGenie(
                      `I couldn't find safe ${query.trim() ? `${query.trim()} ` : ""}options in ${city}${budgetText}. Suggest alternatives that match my policy.`,
                    )
                  }
                >
                  <IconSparkles size={14} />
                  Ask Genie for alternatives
                </button>
              </div>
              {results.safe_alternatives && results.safe_alternatives.length > 0 && (
                <div className="safe-alts-box" role="region" aria-label="Safe alternatives">
                  <div className="safe-alts-head">
                    <strong>Safe alternatives within your policy</strong>
                    {results.relaxed_filters && results.relaxed_filters.length > 0 && (
                      <span className="muted">
                        Relaxed only: {results.relaxed_filters.join(", ")} (all diet, allergen &
                        budget rules preserved)
                      </span>
                    )}
                  </div>
                  <div className="safe-alts-grid">
                    {results.safe_alternatives.map((alt) => (
                      <article key={alt.dish_id} className="safe-alt-card">
                        <div className="between">
                          <strong>{alt.name}</strong>
                          <span className="badge badge-ok">Safe</span>
                        </div>
                        <span className="muted">
                          {alt.restaurant_name} · {alt.cuisine} · {formatINR(alt.estimated_checkout_total ?? alt.price)} estimated total · ~
                          {alt.eta_minutes} min
                        </span>
                        <div className="row">
                          <button
                            type="button"
                            className="btn btn-sm"
                            disabled={addingId === alt.dish_id}
                            onClick={() =>
                              void handleAdd(
                                alt.dish_id,
                                alt.name,
                                alt.restaurant_id,
                                alt.restaurant_name,
                              )
                            }
                          >
                            {addingId === alt.dish_id ? "Adding…" : "Add to cart"}
                          </button>
                          <button
                            type="button"
                            className="btn btn-sm btn-genie-soft"
                            onClick={() =>
                              onAskGenie(
                                `Tell me about ${alt.name} (${alt.dish_id}) from ${alt.restaurant_name}`,
                              )
                            }
                          >
                            Ask Genie
                          </button>
                        </div>
                      </article>
                    ))}
                  </div>
                </div>
              )}
              {zeroMatchAlternativesSlot}
            </div>
          ) : (
            <div className="restaurant-list">
              {results.restaurants.map((r) => (
                <section key={r.id} className="card restaurant-card">
                  <div className="restaurant-head">
                    <div>
                      <h3 className="restaurant-title">{r.name}</h3>
                      <p className="muted restaurant-meta">
                        <span>{r.cuisine}</span>
                        <span>·</span>
                        <span className="inline-rating">
                          <IconStar size={13} />
                          {r.rating.toFixed(1)}
                        </span>
                        <span>·</span>
                        <span className="tabular">
                          {formatEtaLabel(r.min_eta_minutes, results.is_eta_estimated)}
                        </span>
                        <span>·</span>
                        <span className="tabular">{r.distance_km.toFixed(1)} km</span>
                        {r.serving_status === "CLOSING_SOON" ? (
                          <>
                            <span>·</span>
                            <span className="badge badge-warn">
                              Closes in {r.minutes_until_close ?? "?"}m
                            </span>
                          </>
                        ) : r.closes_at ? (
                          <>
                            <span>·</span>
                            <span className="tabular">Open till {r.closes_at}</span>
                          </>
                        ) : null}
                      </p>
                      {r.closing_warning && (
                        <p className="muted" style={{ margin: "0.2rem 0 0", fontSize: "0.78rem" }}>
                          {r.closing_warning}
                        </p>
                      )}
                    </div>
                    <div className="row">
                      <button
                        type="button"
                        className="btn btn-sm btn-genie-soft"
                        onClick={() =>
                          onAskGenie(
                            `Recommend safe dishes from ${r.name}${budgetText}`,
                          )
                        }
                      >
                        <IconSparkles size={14} />
                        Ask Genie
                      </button>
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => openMenu(r.id)}
                      >
                        Full menu
                      </button>
                    </div>
                  </div>
                  <div className="dish-grid dish-grid-3">
                    {r.matching_dishes.slice(0, 3).map((d) => (
                      <article key={d.id} className="dish-card">
                        <div className="dish-card-head">
                          <strong className="dish-name">{d.name}</strong>
                          <span className="badge badge-neutral">
                            {formatSpice(d.spice_level)}
                          </span>
                        </div>
                        <span className="muted dish-meta-line">
                          {humanizeDiet(d.veg_type)}
                          {d.jain_friendly ? " · Jain" : ""} ·{" "}
                          {formatEtaLabel(d.eta_minutes, results.is_eta_estimated)}
                        </span>
                        <div className="dish-footer">
                          <strong className="tabular dish-price">{formatINR(d.price)}</strong>
                          {d.estimated_checkout_total != null && (
                            <small className="muted">
                              {formatINR(d.estimated_checkout_total)} estimated checkout
                            </small>
                          )}
                          <div className="row" style={{ gap: "0.35rem" }}>
                            <button
                              type="button"
                              className={`icon-btn fav-heart-btn${favoriteIds.has(d.id) ? " active" : ""}`}
                              aria-pressed={favoriteIds.has(d.id)}
                              aria-label={
                                favoriteIds.has(d.id)
                                  ? `Remove ${d.name} from favorites`
                                  : `Save ${d.name} to favorites`
                              }
                              onClick={() => void toggleFavorite(d.id)}
                            >
                              <IconHeart size={14} filled={favoriteIds.has(d.id)} />
                            </button>
                            <button
                              type="button"
                              className="icon-btn icon-btn-genie-sm"
                              title={`Ask Genie about ${d.name}`}
                              aria-label={`Ask Genie about ${d.name}`}
                              onClick={() =>
                                onAskGenie(
                                  `Build a safe meal around ${d.name} from ${r.name}${budgetText}`,
                                )
                              }
                            >
                              <IconSparkles size={14} />
                            </button>
                            <button
                              type="button"
                              className="btn btn-primary btn-sm"
                              disabled={addingId === d.id}
                              onClick={() => handleAdd(d.id, d.name, d.restaurant_id, r.name)}
                            >
                              {addingId === d.id ? "Adding…" : "Add"}
                            </button>
                          </div>
                        </div>
                      </article>
                    ))}
                  </div>
                </section>
              ))}
              {(results.closed_restaurants ?? []).map((r) => (
                <section
                  key={r.id}
                  className="card restaurant-card restaurant-card-closed"
                  aria-label={`${r.name} (closed)`}
                >
                  <div className="restaurant-head">
                    <div>
                      <h3 className="restaurant-title">{r.name}</h3>
                      <p className="muted restaurant-meta">
                        <span>{r.cuisine}</span>
                        <span>·</span>
                        <span className="inline-rating">
                          <IconStar size={13} />
                          {r.rating.toFixed(1)}
                        </span>
                        <span>·</span>
                        <span className="tabular">{r.distance_km.toFixed(1)} km</span>
                        <span>·</span>
                        <span className="badge badge-neutral">Closed</span>
                      </p>
                    </div>
                  </div>
                  <div className="closed-opening-banner">
                    {r.opens_at ? `Opening at ${r.opens_at}` : "Currently closed"}
                  </div>
                </section>
              ))}
            </div>
          )}
        </>
      )}

      {pendingReplace && (
        <ConfirmDialog
          title="Replace your current cart?"
          description={`Your cart already contains items from ${cart?.restaurant_name ?? "another restaurant"}. Adding "${pendingReplace.dishName}" from ${pendingReplace.restaurantName} will clear your existing cart.`}
          confirmLabel="Replace cart & add"
          cancelLabel="Keep current cart"
          danger
          busy={addingId === pendingReplace.dishId}
          onConfirm={confirmReplaceCart}
          onCancel={() => setPendingReplace(null)}
        />
      )}
    </div>
  );
}
