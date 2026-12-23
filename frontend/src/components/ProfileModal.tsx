import { useState, type FormEvent } from "react";
import { api, ApiError } from "../lib/api";
import { ALLERGEN_OPTIONS, CITY_OPTIONS, DIET_OPTIONS } from "../lib/events";
import type { DietType, ProfileResponse } from "../types/api";

interface ProfileModalProps {
  token: string;
  profile: ProfileResponse;
  onClose: () => void;
  onSaved: (updated: ProfileResponse) => Promise<void>;
}

export function ProfileModal({ token, profile, onClose, onSaved }: ProfileModalProps) {
  const [displayName, setDisplayName] = useState(profile.display_name);
  const [diet, setDiet] = useState<DietType>(profile.diet);
  const [allergens, setAllergens] = useState<string[]>(profile.allergens);
  const [city, setCity] = useState(profile.city);
  const [budget, setBudget] = useState(profile.budget !== null ? String(profile.budget) : "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function toggleAllergen(value: string) {
    setAllergens((prev) =>
      prev.includes(value) ? prev.filter((a) => a !== value) : [...prev, value],
    );
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const updated = await api.updateProfile(token, {
        display_name: displayName.trim(),
        diet,
        allergens,
        city,
        budget: budget.trim() === "" ? null : Number(budget),
        expected_version: profile.version,
      });
      await onSaved(updated);
      onClose();
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        setError(
          "Your profile changed in another tab. Refreshing latest preferences…",
        );
        try {
          const fresh = await api.getProfile(token);
          await onSaved(fresh);
          setDisplayName(fresh.display_name);
          setDiet(fresh.diet);
          setAllergens(fresh.allergens);
          setCity(fresh.city);
          setBudget(fresh.budget !== null ? String(fresh.budget) : "");
        } catch {
          // keep conflict message
        }
      } else {
        setError(err instanceof ApiError ? err.message : "Could not save profile.");
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label="Edit preferences">
      <div className="modal">
        <div className="modal-header">
          <h2>Dietary preferences</h2>
          <button type="button" className="btn btn-ghost btn-sm" onClick={onClose}>
            Close
          </button>
        </div>

        <p className="muted" style={{ margin: 0 }}>
          Account: <strong>{profile.email}</strong> · Profile version{" "}
          <span className="mono">v{profile.version}</span>. Changes immediately affect policy checks
          and invalidate stale checkout previews.
        </p>

        {error && (
          <div className="banner banner-warn" role="alert">
            <span>{error}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
          <div className="field">
            <label htmlFor="prof-name">Display name</label>
            <input
              id="prof-name"
              className="input"
              value={displayName}
              onChange={(e) => setDisplayName(e.target.value)}
            />
          </div>

          <div className="auth-grid">
            <div className="field">
              <label htmlFor="prof-diet">Diet</label>
              <select
                id="prof-diet"
                className="select"
                value={diet}
                onChange={(e) => setDiet(e.target.value as DietType)}
              >
                {DIET_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>

            <div className="field">
              <label htmlFor="prof-city">City</label>
              <select
                id="prof-city"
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
          </div>

          <div className="field">
            <label htmlFor="prof-budget">Budget cap (₹)</label>
            <input
              id="prof-budget"
              className="input"
              type="number"
              min={0}
              step={10}
              value={budget}
              onChange={(e) => setBudget(e.target.value)}
              placeholder="Leave blank for no cap"
            />
          </div>

          <div className="field">
            <label>Allergens strictly excluded</label>
            <div className="chip-grid">
              {ALLERGEN_OPTIONS.map((a) => (
                <button
                  key={a.value}
                  type="button"
                  className={`chip ${allergens.includes(a.value) ? "selected" : ""}`}
                  onClick={() => toggleAllergen(a.value)}
                >
                  {a.label}
                </button>
              ))}
            </div>
          </div>

          <div className="row" style={{ justifyContent: "flex-end", marginTop: "0.25rem" }}>
            <button type="button" className="btn" onClick={onClose} disabled={busy}>
              Cancel
            </button>
            <button type="submit" className="btn btn-primary" disabled={busy}>
              {busy ? "Saving…" : "Save preferences"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
