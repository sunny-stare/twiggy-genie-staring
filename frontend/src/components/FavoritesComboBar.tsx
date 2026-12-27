import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "../lib/api";
import { formatINR } from "../lib/events";
import { formatEtaLabel, humanizeAllergen } from "../lib/format";
import type { FavoriteDishView, MealComboView, ProfileResponse } from "../types/api";
import { ConfirmDialog } from "./ConfirmDialog";
import { IconHeart, IconPlus, IconSparkles, IconTrash } from "./Icons";

interface FavoritesComboBarProps {
  token: string;
  profile: ProfileResponse;
  onAddDish: (dishId: string, replaceRestaurant?: boolean) => Promise<void>;
  onAskGenie: (prompt: string) => void;
  /** Increment to force refresh after toggling heart on a menu item. */
  favoritesVersion?: number;
  onFavoritesLoaded?: (dishIds: Set<string>) => void;
}

export function FavoritesComboBar({
  token,
  profile,
  onAddDish,
  onAskGenie,
  favoritesVersion = 0,
  onFavoritesLoaded,
}: FavoritesComboBarProps) {
  const [favorites, setFavorites] = useState<FavoriteDishView[]>([]);
  const [combos, setCombos] = useState<MealComboView[]>([]);
  const [comboOpen, setComboOpen] = useState(false);
  const [comboLoading, setComboLoading] = useState(false);
  const [spicyOnly, setSpicyOnly] = useState(false);
  const [addingKey, setAddingKey] = useState<string | null>(null);
  const [confirmReplaceCombo, setConfirmReplaceCombo] = useState<MealComboView | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadFavorites = useCallback(async () => {
    try {
      const list = await api.listFavorites(token);
      setFavorites(list);
      onFavoritesLoaded?.(new Set(list.map((f) => f.dish_id)));
    } catch {
      // keep silent if offline
    }
  }, [token, onFavoritesLoaded]);

  useEffect(() => {
    void loadFavorites();
  }, [loadFavorites, favoritesVersion, profile.version]);

  async function handleRemoveFav(dishId: string) {
    try {
      await api.removeFavorite(token, dishId);
      setFavorites((prev) => {
        const next = prev.filter((f) => f.dish_id !== dishId);
        onFavoritesLoaded?.(new Set(next.map((f) => f.dish_id)));
        return next;
      });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not remove favorite.");
    }
  }

  async function loadCombos(spicyFlag = spicyOnly) {
    setComboLoading(true);
    setError(null);
    try {
      const resp = await api.getMealCombos(token, {
        max_budget: profile.budget ?? 500,
        spicy: spicyFlag,
        limit: 3,
      });
      setCombos(resp.combos);
      setComboOpen(true);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not build meal combos.");
    } finally {
      setComboLoading(false);
    }
  }

  async function handleAddCombo(combo: MealComboView, replaceFirst = false) {
    setAddingKey(combo.restaurant_id);
    setError(null);
    try {
      for (let i = 0; i < combo.items.length; i += 1) {
        await onAddDish(combo.items[i].dish_id, replaceFirst && i === 0);
      }
      setConfirmReplaceCombo(null);
    } catch (err) {
      if (
        !replaceFirst &&
        err instanceof ApiError &&
        err.status === 409 &&
        err.detail &&
        "restaurant_conflict" in err.detail
      ) {
        setConfirmReplaceCombo(combo);
      } else {
        setError(err instanceof ApiError ? err.message : "Could not add combo to cart.");
      }
    } finally {
      setAddingKey(null);
    }
  }

  async function handleAddFavorite(dishId: string) {
    setAddingKey(dishId);
    setError(null);
    try {
      await onAddDish(dishId);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not add favorite to cart.");
    } finally {
      setAddingKey(null);
    }
  }

  return (
    <div className="fav-combo-wrap">
      <div className="fav-combo-actions">
        <button
          type="button"
          className={`btn btn-sm ${comboOpen ? "btn-primary" : ""}`}
          disabled={comboLoading}
          onClick={() => {
            if (comboOpen) {
              setComboOpen(false);
            } else {
              void loadCombos(spicyOnly);
            }
          }}
        >
          <IconSparkles size={14} />
          {comboLoading
            ? "Building combos…"
            : `Complete meal under ${formatINR(profile.budget ?? 500)}`}
        </button>
        {comboOpen && (
          <button
            type="button"
            className={`swap-goal-pill${spicyOnly ? " active" : ""}`}
            aria-pressed={spicyOnly}
            onClick={() => {
              const next = !spicyOnly;
              setSpicyOnly(next);
              void loadCombos(next);
            }}
          >
            Spicy mains
          </button>
        )}
      </div>

      {error && (
        <div className="banner banner-warn" role="alert">
          <span>{error}</span>
        </div>
      )}

      {favorites.length > 0 && (
        <section className="fav-strip" aria-label="Saved favorite dishes">
          <div className="fav-strip-head">
            <IconHeart size={13} filled className="text-accent" />
            <span>Saved favorites ({favorites.length})</span>
          </div>
          <div className="fav-grid">
            {favorites.slice(0, 6).map((fav) => (
              <article
                key={fav.dish_id}
                className={`fav-card${fav.eligible ? "" : " fav-card-blocked"}`}
              >
                <div className="between" style={{ gap: "0.35rem" }}>
                  <strong className="fav-name">{fav.name}</strong>
                  <span className="tabular fav-price">{formatINR(fav.price)}</span>
                </div>
                <div className="fav-sub">
                  <span>{fav.restaurant_name}</span>
                  {fav.eta_minutes !== null && <span>· {formatEtaLabel(fav.eta_minutes)}</span>}
                </div>
                {!fav.eligible && fav.block_reason && (
                  <span className="badge badge-danger">{fav.block_reason}</span>
                )}
                <div className="row" style={{ gap: "0.3rem", marginTop: "0.15rem" }}>
                  {fav.eligible ? (
                    <button
                      type="button"
                      className="btn btn-primary btn-sm"
                      disabled={addingKey === fav.dish_id}
                      onClick={() => void handleAddFavorite(fav.dish_id)}
                    >
                      <IconPlus size={12} />
                      {addingKey === fav.dish_id ? "Adding…" : "Add"}
                    </button>
                  ) : (
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() =>
                        onAskGenie(`Suggest a safe alternative to ${fav.name} within my profile.`)
                      }
                    >
                      Find safe alt
                    </button>
                  )}
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm"
                    aria-label={`Remove ${fav.name} from favorites`}
                    onClick={() => void handleRemoveFav(fav.dish_id)}
                  >
                    <IconTrash size={12} />
                  </button>
                </div>
              </article>
            ))}
          </div>
        </section>
      )}

      {comboOpen && (
        <section className="combo-panel" aria-label="Complete meal combos">
          {combos.length === 0 ? (
            <p className="muted" style={{ margin: 0, fontSize: "0.82rem" }}>
              No two-item safe combos fit {formatINR(profile.budget ?? 500)} right now. Try raising
              budget or turning off Spicy mains.
            </p>
          ) : (
            <div className="combo-grid">
              {combos.map((combo) => (
                <article key={combo.restaurant_id} className="combo-card">
                  <div className="between" style={{ gap: "0.4rem" }}>
                    <strong>{combo.restaurant_name}</strong>
                    <span className="tabular combo-total">{formatINR(combo.total)}</span>
                  </div>
                  <div className="fav-sub">
                    <span>{combo.cuisine}</span>
                    {combo.eta_minutes !== null && (
                      <span>· {formatEtaLabel(combo.eta_minutes)}</span>
                    )}
                    <span className="swap-save-pill tabular">
                      {formatINR(combo.budget_remaining)} left
                    </span>
                  </div>
                  <ul className="combo-items">
                    {combo.items.map((it) => (
                      <li key={it.dish_id}>
                        <span>
                          <strong>{it.role}:</strong> {it.name}
                        </span>
                        <span className="tabular">{formatINR(it.price)}</span>
                        {it.allergens.length > 0 && (
                          <span className="badge badge-warn combo-allergen">
                            {it.allergens.map(humanizeAllergen).join(", ")}
                          </span>
                        )}
                      </li>
                    ))}
                  </ul>
                  <div className="row" style={{ gap: "0.35rem" }}>
                    <button
                      type="button"
                      className="btn btn-primary btn-sm"
                      disabled={addingKey === combo.restaurant_id}
                      onClick={() => void handleAddCombo(combo)}
                    >
                      {addingKey === combo.restaurant_id ? "Adding…" : "Add combo"}
                    </button>
                    <button
                      type="button"
                      className="btn btn-ghost btn-sm"
                      onClick={() =>
                        onAskGenie(
                          `Preview this combo from ${combo.restaurant_name}: ${combo.items
                            .map((i) => i.name)
                            .join(" + ")}`,
                        )
                      }
                    >
                      Ask Genie
                    </button>
                  </div>
                </article>
              ))}
            </div>
          )}
        </section>
      )}
      {confirmReplaceCombo && (
        <ConfirmDialog
          title="Replace your current cart?"
          description={`Your cart has items from another restaurant. Replace it with the combo from ${confirmReplaceCombo.restaurant_name}?`}
          confirmLabel="Replace & add combo"
          cancelLabel="Keep cart"
          danger
          busy={addingKey === confirmReplaceCombo.restaurant_id}
          onConfirm={() => void handleAddCombo(confirmReplaceCombo, true)}
          onCancel={() => setConfirmReplaceCombo(null)}
        />
      )}
    </div>
  );
}
