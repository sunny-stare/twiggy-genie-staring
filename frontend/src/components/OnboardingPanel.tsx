import { useState, type FormEvent } from "react";
import { api, ApiError } from "../lib/api";
import { ALLERGEN_OPTIONS, CITY_OPTIONS, DIET_OPTIONS } from "../lib/events";
import type { DietType, ProfileResponse } from "../types/api";
import { IconAlert, IconShield } from "./Icons";

interface OnboardingPanelProps {
  token: string;
  profile: ProfileResponse;
  onCompleted: (updated: ProfileResponse) => Promise<void>;
  onSignOut: () => void;
}

export function OnboardingPanel({
  token,
  profile,
  onCompleted,
  onSignOut,
}: OnboardingPanelProps) {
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
      const numericBudget = budget.trim() === "" ? null : Number(budget);
      const updated = await api.updateProfile(token, {
        display_name: displayName.trim(),
        diet,
        allergens,
        city,
        budget:
          numericBudget === null
            ? null
            : Number.isFinite(numericBudget)
              ? numericBudget
              : null,
        complete_onboarding: true,
        expected_version: profile.version,
      });
      await onCompleted(updated);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save your preferences.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="auth-page" aria-label="Finish profile setup">
      <div className="auth-shell" style={{ gridTemplateColumns: "minmax(0, 1fr)", maxWidth: 520 }}>
        <section className="auth-card">
          <div className="between" style={{ gap: "0.5rem" }}>
            <div className="row" style={{ gap: "0.45rem" }}>
              <IconShield size={18} className="text-accent" />
              <h1 style={{ margin: 0, fontSize: "1.25rem" }}>Finish your profile</h1>
            </div>
            <button type="button" className="btn btn-ghost btn-sm" onClick={onSignOut}>
              Sign out
            </button>
          </div>
          <p className="muted" style={{ margin: 0 }}>
            Set your diet, allergens, city, and budget cap before ordering with{" "}
            <strong>{profile.email}</strong>.
          </p>

          {error && (
            <div className="banner banner-error" role="alert">
              <span style={{ display: "inline-flex", alignItems: "center", gap: "0.45rem" }}>
                <IconAlert size={16} />
                <span>{error}</span>
              </span>
            </div>
          )}

          <form
            onSubmit={handleSubmit}
            style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}
          >
            <div className="field">
              <label htmlFor="onb-name">Display name (optional)</label>
              <input
                id="onb-name"
                className="input"
                type="text"
                maxLength={120}
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                placeholder="Your name"
              />
            </div>

            <div className="auth-grid">
              <div className="field">
                <label htmlFor="onb-diet">Diet</label>
                <select
                  id="onb-diet"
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
                <label htmlFor="onb-city">City</label>
                <select
                  id="onb-city"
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
              <label htmlFor="onb-budget">Budget cap (₹)</label>
              <input
                id="onb-budget"
                className="input tabular"
                type="number"
                min={0}
                max={10_000_000}
                step={1}
                value={budget}
                onChange={(e) => setBudget(e.target.value)}
                placeholder="Leave blank for no cap"
              />
              <span className="muted" style={{ fontSize: "0.78rem" }}>
                Whole rupees (0–10,000,000). Leave blank for no cap.
              </span>
            </div>

            <div className="field">
              <label>Allergens to strictly exclude</label>
              <div className="chip-grid" role="group" aria-label="Excluded allergens">
                {ALLERGEN_OPTIONS.map((a) => {
                  const selected = allergens.includes(a.value);
                  return (
                    <button
                      key={a.value}
                      type="button"
                      aria-pressed={selected}
                      className={`chip ${selected ? "selected" : ""}`}
                      onClick={() => toggleAllergen(a.value)}
                    >
                      {a.label}
                    </button>
                  );
                })}
              </div>
            </div>

            <button type="submit" className="btn btn-primary btn-block" disabled={busy}>
              {busy ? "Saving…" : "Save & continue"}
            </button>
          </form>
        </section>
      </div>
    </main>
  );
}
