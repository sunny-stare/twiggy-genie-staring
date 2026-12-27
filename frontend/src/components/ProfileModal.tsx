import { useEffect, useState, type FormEvent } from "react";
import { useDialogFocus } from "../hooks/useDialogFocus";
import { api, ApiError } from "../lib/api";
import { ALLERGEN_OPTIONS, CITY_OPTIONS, DIET_OPTIONS } from "../lib/events";
import type { DietType, ProfileResponse, SavedAddressResponse } from "../types/api";
import { IconPlus, IconShield, IconTrash, IconX } from "./Icons";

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
  const [addresses, setAddresses] = useState<SavedAddressResponse[]>([]);
  const [selectedAddressId, setSelectedAddressId] = useState<string>(
    profile.delivery_address_id ?? "",
  );
  const [showAddAddress, setShowAddAddress] = useState(false);
  const [newAddrLabel, setNewAddrLabel] = useState("");
  const [newAddrLine, setNewAddrLine] = useState("");
  const [addrBusy, setAddrBusy] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const dialogRef = useDialogFocus<HTMLDivElement>({
    disabled: busy,
    onEscape: onClose,
  });

  useEffect(() => {
    let active = true;
    void api
      .listAddresses(token)
      .then((list) => {
        if (!active) return;
        setAddresses(list);
        const def = list.find((a) => a.is_default) ?? list[0];
        if (def) setSelectedAddressId(def.id);
      })
      .catch(() => {
        // non-blocking
      });
    return () => {
      active = false;
    };
  }, [token]);

  async function handleSelectAddress(addrId: string) {
    setSelectedAddressId(addrId);
    if (!addrId) return;
    setAddrBusy(true);
    setError(null);
    try {
      await api.selectDefaultAddress(token, addrId);
      const fresh = await api.getProfile(token);
      setAddresses((prev) => prev.map((a) => ({ ...a, is_default: a.id === addrId })));
      await onSaved(fresh);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not switch address.");
    } finally {
      setAddrBusy(false);
    }
  }

  async function handleAddAddress() {
    const label = newAddrLabel.trim();
    const line = newAddrLine.trim();
    if (!label || !line) {
      setError("Enter both an address label and street address.");
      return;
    }
    setAddrBusy(true);
    setError(null);
    try {
      const created = await api.createAddress(token, {
        label,
        address_line: line,
        set_default: true,
      });
      const updatedList = [
        created,
        ...addresses.map((a) => ({ ...a, is_default: false })),
      ];
      setAddresses(updatedList);
      setSelectedAddressId(created.id);
      setNewAddrLabel("");
      setNewAddrLine("");
      setShowAddAddress(false);
      const fresh = await api.getProfile(token);
      await onSaved(fresh);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not add address.");
    } finally {
      setAddrBusy(false);
    }
  }

  async function handleDeleteAddress(addrId: string) {
    setAddrBusy(true);
    setError(null);
    try {
      const remaining = await api.deleteAddress(token, addrId);
      setAddresses(remaining);
      const def = remaining.find((a) => a.is_default) ?? remaining[0];
      setSelectedAddressId(def ? def.id : "");
      const fresh = await api.getProfile(token);
      await onSaved(fresh);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not delete address.");
    } finally {
      setAddrBusy(false);
    }
  }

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
        try {
          const fresh = await api.getProfile(token);
          await onSaved(fresh);
          setError(
            "Your profile changed in another tab and was synced to the latest version. Review and save again.",
          );
        } catch {
          setError("Your profile changed in another tab. Please reopen and try again.");
        }
      } else {
        setError(err instanceof ApiError ? err.message : "Could not save profile.");
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby="profile-modal-title"
      onClick={(e) => {
        if (e.target === e.currentTarget && !busy) onClose();
      }}
    >
      <div ref={dialogRef} className="modal">
        <div className="modal-header">
          <div className="row" style={{ gap: "0.45rem" }}>
            <IconShield size={18} className="text-accent" />
            <h2 id="profile-modal-title">Dietary preferences</h2>
          </div>
          <button
            type="button"
            className="icon-btn icon-btn-ghost"
            onClick={onClose}
            disabled={busy}
            aria-label="Close preferences"
          >
            <IconX size={18} />
          </button>
        </div>

        <div className="profile-meta-row">
          <span className="profile-email-truncate" title={profile.email}>
            {profile.email}
          </span>
          <div className="row" style={{ gap: "0.35rem" }}>
            {profile.google_linked && (
              <span className="badge badge-ok">Google linked</span>
            )}
            <span className="badge badge-neutral mono">v{profile.version}</span>
          </div>
        </div>
        <p className="muted" style={{ margin: 0, fontSize: "0.82rem" }}>
          Changes immediately update deterministic policy checks across Genie, Menu, and Cart, and
          invalidate stale checkout previews.
        </p>

        {error && (
          <div className="banner banner-warn" role="alert">
            <span>{error}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} className="profile-form">
          <div className="field">
            <label htmlFor="prof-name">Display name (optional)</label>
            <input
              id="prof-name"
              className="input"
              maxLength={120}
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
            <label htmlFor="prof-address">Delivery address ({city})</label>
            <div className="row" style={{ gap: "0.4rem", alignItems: "stretch" }}>
              <select
                id="prof-address"
                className="select"
                style={{ flex: 1, minWidth: 0 }}
                value={selectedAddressId}
                disabled={
                  busy || addrBusy || addresses.length === 0 || city !== profile.city
                }
                onChange={(e) => void handleSelectAddress(e.target.value)}
                aria-label="Delivery address"
              >
                {addresses.length === 0 ? (
                  <option value="">
                    {profile.delivery_address
                      ? profile.delivery_address
                      : `No saved address in ${city} — tap + to add`}
                  </option>
                ) : (
                  addresses.map((addr) => (
                    <option key={addr.id} value={addr.id}>
                      {addr.label}
                      {addr.address_line ? ` — ${addr.address_line}` : ""}
                    </option>
                  ))
                )}
              </select>
              <button
                type="button"
                className="btn btn-sm"
                aria-label="Add new delivery address"
                title={city !== profile.city ? "Save city change first" : "Add new address"}
                disabled={busy || addrBusy || city !== profile.city}
                onClick={() => setShowAddAddress((v) => !v)}
              >
                <IconPlus size={15} />
              </button>
              {selectedAddressId && addresses.length > 0 && (
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  aria-label="Delete selected address"
                  title="Delete selected address"
                  disabled={busy || addrBusy}
                  onClick={() => void handleDeleteAddress(selectedAddressId)}
                >
                  <IconTrash size={14} />
                </button>
              )}
            </div>
            {showAddAddress && (
              <div
                className="card"
                style={{
                  marginTop: "0.45rem",
                  padding: "0.65rem",
                  display: "flex",
                  flexDirection: "column",
                  gap: "0.45rem",
                }}
              >
                <input
                  className="input"
                  type="text"
                  maxLength={64}
                  placeholder="Label (e.g. Home, Office, Gym)"
                  aria-label="New address label"
                  value={newAddrLabel}
                  onChange={(e) => setNewAddrLabel(e.target.value)}
                />
                <input
                  className="input"
                  type="text"
                  maxLength={255}
                  placeholder="Flat 4B, 100 Feet Rd, Indiranagar"
                  aria-label="New address line"
                  value={newAddrLine}
                  onChange={(e) => setNewAddrLine(e.target.value)}
                />
                <div className="row" style={{ gap: "0.4rem", justifyContent: "flex-end" }}>
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm"
                    disabled={addrBusy}
                    onClick={() => setShowAddAddress(false)}
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    className="btn btn-primary btn-sm"
                    disabled={addrBusy}
                    onClick={() => void handleAddAddress()}
                  >
                    {addrBusy ? "Saving…" : "Save address"}
                  </button>
                </div>
              </div>
            )}
          </div>

          <div className="field">
            <label>Allergens strictly excluded</label>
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
