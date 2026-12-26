import type { CartResponse, DietType } from "../types/api";
import { ALLERGEN_OPTIONS, DIET_OPTIONS, formatINR } from "./events";

const DIET_LABELS = new Map<string, string>(DIET_OPTIONS.map((o) => [o.value, o.label]));
const ALLERGEN_LABELS = new Map<string, string>(ALLERGEN_OPTIONS.map((o) => [o.value, o.label]));

const BLOCK_CODE_LABELS: Record<string, string> = {
  INELIGIBLE_DIET: "Diet excluded",
  DIET_MISMATCH: "Diet excluded",
  ALLERGEN_CONFLICT: "Allergen blocked",
  ALLERGEN_UNKNOWN: "Allergen unverified",
  METADATA_CONFLICT: "Unverified metadata",
  RESTAURANT_CLOSED: "Restaurant closed",
  BUDGET_EXCEEDED: "Over budget",
  SPENDING_LIMIT_EXCEEDED: "Over budget",
  DIFFERENT_RESTAURANT: "Different restaurant",
};

export function humanizeDiet(diet: DietType | string): string {
  return DIET_LABELS.get(diet) ?? diet.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

export function humanizeAllergen(code: string): string {
  return (
    ALLERGEN_LABELS.get(code.toLowerCase()) ??
    code.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase())
  );
}

export function humanizeBlockCode(code: string | null | undefined): string {
  if (!code) return "Blocked";
  return BLOCK_CODE_LABELS[code] ?? code.replace(/_/g, " ").toLowerCase().replace(/^\w/, (c) => c.toUpperCase());
}

export function formatSpice(level: number): string {
  return `Spice ${level}/5`;
}

export function formatCallCount(count: number): string {
  return `${count} ${count === 1 ? "call" : "calls"}`;
}

export function formatEtaLabel(etaMinutes: number | null | undefined, isEstimated = false): string {
  if (etaMinutes === null || etaMinutes === undefined) return "ETA unavailable";
  return `~${etaMinutes} min${isEstimated ? " (est.)" : ""}`;
}

export function formatElapsedSeconds(totalSeconds: number): string {
  const safe = Math.max(0, Math.floor(totalSeconds));
  if (safe < 60) return `${safe}s`;
  const mins = Math.floor(safe / 60);
  const secs = safe % 60;
  return `${mins}m ${String(secs).padStart(2, "0")}s`;
}

export function buildConstraintSummary(params: {
  diet: DietType | string;
  allergens: string[];
  budget: number | null;
  city?: string;
}): string {
  const parts: string[] = [params.diet.toLowerCase()];
  for (const a of params.allergens) {
    parts.push(`no ${humanizeAllergen(a).toLowerCase()}`);
  }
  if (params.budget !== null && Number.isFinite(params.budget)) {
    parts.push(`cap ${formatINR(params.budget)}`);
  }
  if (params.city) {
    parts.push(params.city);
  }
  return parts.join(" · ");
}

/**
 * Produce a concise 1-line description of the most recent cart mutation
 * for the mobile/compact floating cart preview. Returns null when unchanged
 * or on initial hydration.
 */
export function summarizeCartChange(
  prev: CartResponse | null,
  next: CartResponse,
): string | null {
  if (!prev || prev.version === next.version || next.items.length === 0) {
    return null;
  }

  const prevMap = new Map<string, { name: string; qty: number }>();
  for (const item of prev.items) {
    const existing = prevMap.get(item.dish_id);
    prevMap.set(item.dish_id, {
      name: item.name,
      qty: (existing?.qty ?? 0) + item.quantity,
    });
  }
  const nextMap = new Map<string, { name: string; qty: number }>();
  for (const item of next.items) {
    const existing = nextMap.get(item.dish_id);
    nextMap.set(item.dish_id, {
      name: item.name,
      qty: (existing?.qty ?? 0) + item.quantity,
    });
  }

  const added: Array<{ name: string; delta: number; qty: number }> = [];
  const removed: Array<{ name: string; delta: number }> = [];
  const changed: Array<{ name: string; prevQty: number; nextQty: number }> = [];

  for (const [id, n] of nextMap) {
    const p = prevMap.get(id);
    if (!p) {
      added.push({ name: n.name, delta: n.qty, qty: n.qty });
    } else if (n.qty > p.qty) {
      changed.push({ name: n.name, prevQty: p.qty, nextQty: n.qty });
    } else if (n.qty < p.qty) {
      changed.push({ name: n.name, prevQty: p.qty, nextQty: n.qty });
    }
  }
  for (const [id, p] of prevMap) {
    if (!nextMap.has(id)) {
      removed.push({ name: p.name, delta: p.qty });
    }
  }

  if (added.length === 1 && removed.length === 1 && changed.length === 0) {
    return `Swapped to ${added[0].name}`;
  }
  if (added.length === 1 && removed.length === 0 && changed.length === 0) {
    return `Added ${added[0].qty} × ${added[0].name}`;
  }
  if (added.length > 1) {
    const target = next.restaurant_name ? ` from ${next.restaurant_name}` : "";
    return `Added ${added.length} items${target}`;
  }
  if (changed.length === 1 && added.length === 0 && removed.length === 0) {
    const c = changed[0];
    return c.nextQty > c.prevQty
      ? `Added +${c.nextQty - c.prevQty} ${c.name}`
      : `Updated ${c.name} to ${c.nextQty}×`;
  }
  if (removed.length === 1 && added.length === 0 && changed.length === 0) {
    return `Removed ${removed[0].name}`;
  }
  return `Updated cart · ${next.item_count} ${next.item_count === 1 ? "item" : "items"}`;
}
