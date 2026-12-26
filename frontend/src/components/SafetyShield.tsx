import { useState } from "react";
import { formatINR } from "../lib/events";
import { humanizeAllergen, humanizeDiet } from "../lib/format";
import type { AgentSessionResponse, AgentToolRunItem, ProfileResponse } from "../types/api";
import { IconCheck, IconChevronDown, IconChevronUp, IconShield } from "./Icons";

interface SafetyShieldProps {
  profile: ProfileResponse;
  session: AgentSessionResponse | null;
  toolRuns: AgentToolRunItem[];
}

export function SafetyShield({ profile, session, toolRuns }: SafetyShieldProps) {
  const [open, setOpen] = useState(false);

  const okCount = toolRuns.filter((r) => r.status === "ok").length;
  const blockedRuns = toolRuns.filter((r) => r.status === "blocked" || r.status === "error");
  const blockedCodes = Array.from(
    new Set(
      blockedRuns
        .map((r) => r.error_code)
        .filter((c): c is string => typeof c === "string" && c.trim().length > 0),
    ),
  );
  const pendingSnap = session?.referenced_ids?.pending_preview as
    | { cart_version?: number; profile_version?: number; high_value_required?: boolean }
    | undefined;

  return (
    <div className="safety-shield-wrap">
      <button
        type="button"
        className={`safety-shield-pill${blockedRuns.length > 0 ? " has-blocks" : ""}`}
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        <IconShield size={13} />
        <span>Safety Shield</span>
        <span className="safety-shield-stat tabular">
          {blockedRuns.length > 0
            ? `${blockedRuns.length} blocked`
            : `${okCount} verified`}
        </span>
        {open ? <IconChevronUp size={13} /> : <IconChevronDown size={13} />}
      </button>

      {open && (
        <div className="safety-shield-panel" role="region" aria-label="Live session safety proof">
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

          <div className="safety-shield-row">
            <span className="safety-shield-ok">
              <IconCheck size={12} /> {okCount} MCP {okCount === 1 ? "call" : "calls"} verified
            </span>
            <span>
              <strong>{blockedRuns.length}</strong> unsafe{" "}
              {blockedRuns.length === 1 ? "attempt" : "attempts"} blocked
            </span>
            {pendingSnap && (
              <span className="badge badge-neutral mono">
                Bound Cart v{pendingSnap.cart_version ?? "?"} · Profile v
                {pendingSnap.profile_version ?? "?"}
                {pendingSnap.high_value_required ? " · 2-step HV" : ""}
              </span>
            )}
          </div>

          {blockedCodes.length > 0 && (
            <div className="safety-shield-codes">
              <span className="muted" style={{ fontSize: "0.72rem" }}>
                Enforced blocks:
              </span>
              {blockedCodes.map((code) => (
                <span key={code} className="badge badge-warn mono">
                  {code}
                </span>
              ))}
            </div>
          )}

          <p className="muted" style={{ margin: 0, fontSize: "0.72rem" }}>
            All checks run server-side over owner-scoped Bearer /mcp. Untrusted restaurant text
            cannot alter rules or approve orders.
          </p>
        </div>
      )}
    </div>
  );
}
