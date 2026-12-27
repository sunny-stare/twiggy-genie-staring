import { useEffect, useRef, useState, type FormEvent } from "react";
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

interface GoogleCredentialResponse {
  credential?: string;
}

interface GoogleAccountsId {
  initialize: (options: {
    client_id: string;
    callback: (response: GoogleCredentialResponse) => void;
    auto_select?: boolean;
  }) => void;
  renderButton: (
    parent: HTMLElement,
    options: { theme?: string; size?: string; width?: number; text?: string },
  ) => void;
}

declare global {
  interface Window {
    google?: { accounts?: { id?: GoogleAccountsId } };
  }
}

const GIS_SCRIPT_ID = "google-identity-services";

function loadGsiScript(): Promise<void> {
  if (window.google?.accounts?.id) return Promise.resolve();
  return new Promise((resolve, reject) => {
    const existing = document.getElementById(GIS_SCRIPT_ID) as HTMLScriptElement | null;
    if (existing) {
      if (existing.dataset.loaded === "1") {
        resolve();
        return;
      }
      existing.addEventListener("load", () => resolve(), { once: true });
      existing.addEventListener("error", () => reject(new Error("GSI load failed")), { once: true });
      return;
    }
    const script = document.createElement("script");
    script.id = GIS_SCRIPT_ID;
    script.src = "https://accounts.google.com/gsi/client";
    script.async = true;
    script.defer = true;
    script.addEventListener("load", () => {
      script.dataset.loaded = "1";
      resolve();
    });
    script.addEventListener("error", () => reject(new Error("GSI load failed")));
    document.head.appendChild(script);
  });
}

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
  const [info, setInfo] = useState<string | null>(null);
  const [googleClientId, setGoogleClientId] = useState<string | null>(null);
  const [pendingGoogleCredential, setPendingGoogleCredential] = useState<string | null>(null);
  const [pendingGoogleEmail, setPendingGoogleEmail] = useState<string | null>(null);
  const googleBtnRef = useRef<HTMLDivElement | null>(null);
  const onAuthenticatedRef = useRef(onAuthenticated);
  onAuthenticatedRef.current = onAuthenticated;

  useEffect(() => {
    let active = true;
    api
      .getAuthConfig()
      .then((cfg) => {
        if (active && cfg.google_enabled && cfg.google_client_id) {
          setGoogleClientId(cfg.google_client_id);
        }
      })
      .catch(() => {
        // Google sign-in stays hidden when config endpoint fails
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!googleClientId || !googleBtnRef.current) return;
    let active = true;
    loadGsiScript()
      .then(() => {
        if (!active || !googleBtnRef.current || !window.google?.accounts?.id) return;
        const gsi = window.google.accounts.id;
        gsi.initialize({
          client_id: googleClientId,
          callback: (resp) => {
            if (!resp.credential) {
              setError("Google sign-in did not return a credential.");
              return;
            }
            void handleGoogleCredential(resp.credential);
          },
        });
        googleBtnRef.current.innerHTML = "";
        gsi.renderButton(googleBtnRef.current, {
          theme: resolvedTheme === "night" ? "filled_black" : "outline",
          size: "large",
          text: mode === "login" ? "signin_with" : "signup_with",
          width: 320,
        });
      })
      .catch(() => {
        // Keep password auth usable if Google script cannot load
      });
    return () => {
      active = false;
    };
  }, [googleClientId, mode, resolvedTheme]);

  async function handleGoogleCredential(credential: string) {
    setError(null);
    setInfo(null);
    setBusy(true);
    try {
      const res = await api.googleAuth(credential);
      setPendingGoogleCredential(null);
      setPendingGoogleEmail(null);
      await onAuthenticatedRef.current(res.token);
    } catch (err) {
      if (err instanceof ApiError && err.code === "GOOGLE_LINK_REQUIRED") {
        const linkedEmail =
          typeof err.detail?.email === "string" ? err.detail.email : email.trim();
        setMode("login");
        if (linkedEmail) setEmail(linkedEmail);
        setPendingGoogleCredential(credential);
        setPendingGoogleEmail(linkedEmail || null);
        setInfo(
          err.message ||
            "Sign in with your password to link Google and keep your cart, profile, and orders.",
        );
      } else {
        setError(
          err instanceof ApiError ? err.message : "Google sign-in failed. Please try again.",
        );
      }
    } finally {
      setBusy(false);
    }
  }

  function toggleAllergen(value: string) {
    setAllergens((prev) =>
      prev.includes(value) ? prev.filter((a) => a !== value) : [...prev, value],
    );
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setInfo(null);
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
      if (
        mode === "login" &&
        pendingGoogleCredential &&
        (!pendingGoogleEmail ||
          email.trim().toLowerCase() === pendingGoogleEmail.toLowerCase())
      ) {
        try {
          await api.linkGoogle(res.token, pendingGoogleCredential);
        } catch (linkErr) {
          setError(
            linkErr instanceof ApiError
              ? `Signed in, but could not link Google: ${linkErr.message}`
              : "Signed in, but could not link Google.",
          );
        } finally {
          setPendingGoogleCredential(null);
          setPendingGoogleEmail(null);
        }
      }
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

          {info && (
            <div className="banner banner-info" role="status">
              <div className="between" style={{ gap: "0.5rem", width: "100%" }}>
                <span>{info}</span>
                {pendingGoogleCredential && (
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm"
                    onClick={() => {
                      setPendingGoogleCredential(null);
                      setPendingGoogleEmail(null);
                      setInfo(null);
                    }}
                  >
                    Cancel
                  </button>
                )}
              </div>
            </div>
          )}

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

          {googleClientId && (
            <>
              <div className="auth-divider">or</div>
              <div
                ref={googleBtnRef}
                data-testid="google-signin-button"
                style={{ display: "flex", justifyContent: "center", minHeight: 40 }}
              />
            </>
          )}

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
