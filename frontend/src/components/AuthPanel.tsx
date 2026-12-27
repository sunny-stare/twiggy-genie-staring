import { useState, type FormEvent } from "react";
import { api, ApiError } from "../lib/api";
import { ALLERGEN_OPTIONS, CITY_OPTIONS, DIET_OPTIONS } from "../lib/events";
import type { DietType } from "../types/api";
import {
  BrandMark,
  IconAlert,
  IconLock,
  IconShield,
  IconSparkles,
  IconZap,
} from "./Icons";
import { ThemeToggle } from "./ThemeToggle";
import { getMealGreeting, type ResolvedTheme, type ThemeMode } from "../lib/theme";

interface AuthPanelProps {
  onAuthenticated: (token: string) => Promise<void>;
  themeMode: ThemeMode;
  resolvedTheme: ResolvedTheme;
  onThemeModeChange: (mode: ThemeMode) => void;
}

export function AuthPanel({
  onAuthenticated,
  themeMode,
  resolvedTheme,
  onThemeModeChange,
}: AuthPanelProps) {
  const [mode, setMode] = useState<"login" | "signup">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [diet, setDiet] = useState<DietType>("veg");
  const [allergens, setAllergens] = useState<string[]>([]);
  const [city, setCity] = useState("Bengaluru");
  const [budget, setBudget] = useState("500");
  const [deliveryAddress, setDeliveryAddress] = useState("");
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
              budget:
                numericBudget === null
                  ? null
                  : Number.isFinite(numericBudget)
                    ? numericBudget
                    : null,
              delivery_address: deliveryAddress.trim() || null,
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
      <div className="auth-theme-slot">
        <ThemeToggle
          mode={themeMode}
          resolved={resolvedTheme}
          onChange={onThemeModeChange}
        />
      </div>
      <div className="auth-shell">
        <section className="auth-hero" aria-label="About Twiggy Genie">
          <div className="auth-brand-row">
            <BrandMark size={38} />
            <span className="auth-brand-name">Twiggy Genie</span>
          </div>

          <span className="auth-eyebrow">
            <IconSparkles size={14} />
            <span>{getMealGreeting(resolvedTheme)} · policy-enforced AI ordering</span>
          </span>

          <h1 className="auth-title">
            Order food your way. Every dish checked before checkout.
          </h1>

          <p className="auth-subtitle">
            Chat in English or Hinglish with Genie, or browse restaurants directly. Your diet,
            allergens, and budget cap are enforced on every search, cart change, and order quote.
          </p>

          <div className="auth-pillars">
            <div className="auth-pillar">
              <span className="auth-pillar-icon">
                <IconShield size={18} />
              </span>
              <div>
                <strong>Deterministic diet & allergen checks</strong>
                <span>Mismatches and unverified dishes are blocked before entering your cart.</span>
              </div>
            </div>

            <div className="auth-pillar">
              <span className="auth-pillar-icon">
                <IconLock size={18} />
              </span>
              <div>
                <strong>Explicit approval before you spend</strong>
                <span>Version-locked quotes and two-step checks above ₹2,000 stop surprise orders.</span>
              </div>
            </div>

            <div className="auth-pillar auth-pillar-desktop-hide">
              <span className="auth-pillar-icon">
                <IconZap size={18} />
              </span>
              <div>
                <strong>Live tracking & policy-checked reorder</strong>
                <span>Follow real-time order updates and re-verify past favorites against today&apos;s rules.</span>
              </div>
            </div>
          </div>
        </section>

        <section className="auth-card" aria-label="Account access">
          <div className="auth-card-head">
            <h2>{mode === "login" ? "Welcome back" : "Create your profile"}</h2>
            <p className="muted" style={{ margin: 0 }}>
              {mode === "login"
                ? "Sign in to load your saved preferences, cart, and orders."
                : "Set dietary rules once — Genie applies them automatically."}
            </p>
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
            {mode === "signup" && (
              <div className="field">
                <label htmlFor="auth-name">Display name (optional)</label>
                <input
                  id="auth-name"
                  className="input"
                  type="text"
                  maxLength={120}
                  autoComplete="name"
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
                maxLength={255}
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
                maxLength={mode === "signup" ? 128 : undefined}
                autoComplete={mode === "login" ? "current-password" : "new-password"}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder={mode === "signup" ? "8–128 characters" : "Your password"}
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
                  <label htmlFor="auth-budget">Budget cap (₹)</label>
                  <input
                    id="auth-budget"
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
                  <label htmlFor="auth-address">Delivery address</label>
                  <input
                    id="auth-address"
                    className="input"
                    type="text"
                    maxLength={255}
                    autoComplete="street-address"
                    value={deliveryAddress}
                    onChange={(e) => setDeliveryAddress(e.target.value)}
                    placeholder="Flat 4B, 100 Feet Rd, Indiranagar"
                  />
                </div>

                <div className="field">
                  <label>Allergens to strictly exclude</label>
                  <div className="chip-grid">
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
              </>
            )}

            <button type="submit" className="btn btn-primary btn-block" disabled={busy}>
              {busy ? "Please wait…" : mode === "login" ? "Sign in" : "Create account"}
            </button>
          </form>

          {import.meta.env.DEV && (
            <>
              <div className="auth-divider">or explore instantly</div>

              <div>
                <button
                  type="button"
                  className="btn btn-block demo-btn"
                  disabled={busy}
                  onClick={handleDemoSession}
                >
                  <IconZap size={16} />
                  <span>Try instant demo session</span>
                </button>
                <p className="auth-footnote">
                  Creates a private temporary account
                  {mode === "signup"
                    ? " using the preferences above."
                    : " (Vegetarian · Bengaluru · ₹500 cap — editable inside)."}
                  {" "}Cleared when you sign out.
                </p>
              </div>
            </>
          )}
        </section>
      </div>
    </div>
  );
}
