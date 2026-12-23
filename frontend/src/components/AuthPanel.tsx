import { useState, type FormEvent } from "react";
import { api, ApiError } from "../lib/api";
import { ALLERGEN_OPTIONS, CITY_OPTIONS, DIET_OPTIONS } from "../lib/events";
import type { DietType } from "../types/api";

interface AuthPanelProps {
  onAuthenticated: (token: string) => Promise<void>;
}

export function AuthPanel({ onAuthenticated }: AuthPanelProps) {
  const [mode, setMode] = useState<"login" | "signup">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [diet, setDiet] = useState<DietType>("veg");
  const [allergens, setAllergens] = useState<string[]>([]);
  const [city, setCity] = useState("Bengaluru");
  const [budget, setBudget] = useState("500");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function toggleAllergen(value: string) {
    setAllergens((prev) =>
      prev.includes(value) ? prev.filter((a) => a !== value) : [...prev, value],
    );
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const numericBudget = budget.trim() === "" ? null : Number(budget);
      const res =
        mode === "login"
          ? await api.login(email.trim(), password)
          : await api.signup({
              email: email.trim(),
              password,
              display_name: displayName.trim(),
              diet,
              allergens,
              city,
              budget: Number.isFinite(numericBudget) ? numericBudget : 500,
            });
      await onAuthenticated(res.token);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Authentication failed. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  async function handleDemoSession() {
    setError(null);
    setBusy(true);
    try {
      const numericBudget = budget.trim() === "" ? 500 : Number(budget);
      const res = await api.evalToken({
        diet,
        allergens,
        city,
        budget: Number.isFinite(numericBudget) ? numericBudget : 500,
      });
      await onAuthenticated(res.token);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not start demo session.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="auth-page">
      <div className="auth-card">
        <div className="row" style={{ gap: "0.65rem" }}>
          <span className="brand-mark">T</span>
          <div>
            <h1 style={{ margin: 0, fontSize: "1.35rem" }}>Twiggy Genie</h1>
            <p className="muted" style={{ margin: 0 }}>
              Policy-checked food ordering with explicit checkout approval.
            </p>
          </div>
        </div>

        <div className="auth-tabs" role="tablist" aria-label="Account mode">
          <button
            type="button"
            role="tab"
            aria-selected={mode === "login"}
            className={`nav-tab ${mode === "login" ? "active" : ""}`}
            onClick={() => {
              setMode("login");
              setError(null);
            }}
          >
            Sign in
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={mode === "signup"}
            className={`nav-tab ${mode === "signup" ? "active" : ""}`}
            onClick={() => {
              setMode("signup");
              setError(null);
            }}
          >
            Create account
          </button>
        </div>

        {error && (
          <div className="banner banner-error" role="alert">
            <span>{error}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} style={{ display: "flex", flexDirection: "column", gap: "0.75rem" }}>
          {mode === "signup" && (
            <div className="field">
              <label htmlFor="auth-name">Display name</label>
              <input
                id="auth-name"
                className="input"
                type="text"
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                placeholder="Aarav Sharma"
              />
            </div>
          )}

          <div className="field">
            <label htmlFor="auth-email">Email</label>
            <input
              id="auth-email"
              className="input"
              type="email"
              required
              autoComplete="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="you@example.com"
            />
          </div>

          <div className="field">
            <label htmlFor="auth-password">Password</label>
            <input
              id="auth-password"
              className="input"
              type="password"
              required
              minLength={mode === "signup" ? 8 : 1}
              autoComplete={mode === "login" ? "current-password" : "new-password"}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder={mode === "signup" ? "At least 8 characters" : "Your password"}
            />
          </div>

          {mode === "signup" && (
            <>
              <div className="auth-grid">
                <div className="field">
                  <label htmlFor="auth-diet">Diet</label>
                  <select
                    id="auth-diet"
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
                  <label htmlFor="auth-city">City</label>
                  <select
                    id="auth-city"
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
                <label htmlFor="auth-budget">Budget (₹)</label>
                <input
                  id="auth-budget"
                  className="input"
                  type="number"
                  min={0}
                  step={10}
                  value={budget}
                  onChange={(e) => setBudget(e.target.value)}
                />
              </div>

              <div className="field">
                <label>Allergens to strictly exclude</label>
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
            </>
          )}

          <button type="submit" className="btn btn-primary btn-block" disabled={busy}>
            {busy ? "Please wait…" : mode === "login" ? "Sign in" : "Create account"}
          </button>
        </form>

        <div style={{ borderTop: "1px solid var(--border)", paddingTop: "0.75rem" }}>
          <button
            type="button"
            className="btn btn-block"
            disabled={busy}
            onClick={handleDemoSession}
          >
            Try instant disposable demo session
          </button>
          <p className="muted" style={{ margin: "0.4rem 0 0", textAlign: "center" }}>
            Creates an isolated user via <code>POST /api/eval/token</code>. Revoke on Sign out.
          </p>
        </div>
      </div>
    </div>
  );
}
