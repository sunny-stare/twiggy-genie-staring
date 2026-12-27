import { useState } from "react";
import { formatINR } from "../lib/events";
import { humanizeAllergen, humanizeDiet } from "../lib/format";
import type { AgentSessionResponse, AgentToolRunItem, ProfileResponse } from "../types/api";
import { IconChevronDown, IconChevronUp, IconShield } from "./Icons";

interface SafetyShieldProps {
  profile: ProfileResponse;
  session: AgentSessionResponse | null;
  toolRuns: AgentToolRunItem[];
}

export function SafetyShield({ profile }: SafetyShieldProps) {
  const [open, setOpen] = useState(false);

  return (
    <div className="safety-shield-wrap">
      <button
        type="button"
        className="safety-shield-pill"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        <IconShield size={13} />
        <span>Safety Shield</span>
        {open ? <IconChevronUp size={13} /> : <IconChevronDown size={13} />}
      </button>

      {open && (
        <div className="safety-shield-panel" role="region" aria-label="Active safety policy">
          <div className="safety-shield-grid">
            <div className="safety-shield-cell">
              <span className="safety-shield-label">Diet lock</span>
              <strong>{humanizeDiet(profile.diet)}</strong>
            </div>
            <div className="safety-shield-cell">
              <span className="safety-shield-label">Allergens excluded</span>
              <strong>
                {profile.allergens.length > 0
                  ? profile.allergens.map(humanizeAllergen).join(", ")
                  : "None set"}
              </strong>
            </div>
            <div className="safety-shield-cell">
              <span className="safety-shield-label">Budget cap</span>
              <strong className="tabular">
                {profile.budget !== null ? formatINR(profile.budget) : "Unbounded"}
              </strong>
            </div>
            <div className="safety-shield-cell">
              <span className="safety-shield-label">City isolation</span>
              <strong>{profile.city}</strong>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
