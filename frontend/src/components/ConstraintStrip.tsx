import { formatINR } from "../lib/events";
import { humanizeAllergen, humanizeDiet } from "../lib/format";
import type { ProfileResponse } from "../types/api";
import { IconEdit, IconMapPin, IconShield } from "./Icons";

interface ConstraintStripProps {
  profile: ProfileResponse;
  onEdit: () => void;
}

export function ConstraintStrip({ profile, onEdit }: ConstraintStripProps) {
  return (
    <div className="constraint-strip" role="region" aria-label="Active dietary constraints">
      <div className="constraint-strip-inner">
        <div className="constraint-items">
          <span className="constraint-label">
            <IconShield size={14} />
            <span>Active policy</span>
          </span>
          <span className="constraint-pill constraint-pill-ok">
            {humanizeDiet(profile.diet)}
          </span>
          {profile.allergens.length > 0 ? (
            profile.allergens.map((allergen) => (
              <span key={allergen} className="constraint-pill constraint-pill-warn">
                No {humanizeAllergen(allergen)}
              </span>
            ))
          ) : (
            <span className="constraint-pill">No allergen exclusions</span>
          )}
          <span className="constraint-pill">
            {profile.budget !== null ? `Cap ${formatINR(profile.budget)}` : "No budget cap"}
          </span>
          <span className="constraint-pill constraint-pill-city">
            <IconMapPin size={13} />
            <span>
              {profile.city}
              {profile.delivery_address_label ? ` · ${profile.delivery_address_label}` : ""}
            </span>
          </span>
        </div>

        <button
          type="button"
          className="constraint-edit-btn"
          onClick={onEdit}
          aria-label={`Edit dietary preferences (profile version ${profile.version})`}
        >
          <IconEdit size={13} />
          <span>Edit</span>
        </button>
      </div>
    </div>
  );
}
