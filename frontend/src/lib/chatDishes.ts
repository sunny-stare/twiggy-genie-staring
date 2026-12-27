import type { AgentToolRunItem } from "../types/api";

export interface GroundedChatDish {
  dish_id: string;
  restaurant_id: string;
  restaurant_name: string;
  name: string;
  price: number;
  eta_minutes: number | null;
  spice_level: number;
  veg_type: string;
  jain_friendly: boolean;
  allergens: string[];
  source: "match" | "safe_alternative" | "over_budget";
}

function asString(v: unknown, fallback = ""): string {
  return typeof v === "string" ? v : fallback;
}

function asNumber(v: unknown): number | null {
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

function asAllergens(v: unknown): string[] {
  if (!Array.isArray(v)) return [];
  return v.filter((x): x is string => typeof x === "string" && x.trim().length > 0);
}

/**
 * Extract verified, backend-grounded dish cards strictly from real MCP tool_runs.
 * Never parses LLM prose so prices, IDs, ETAs, and allergens cannot be hallucinated.
 */
export function extractGroundedDishes(
  toolRuns: AgentToolRunItem[],
  maxCards = 4,
): GroundedChatDish[] {
  const seen = new Set<string>();
  const out: GroundedChatDish[] = [];

  function pushDish(item: GroundedChatDish) {
    if (!item.dish_id || !item.name || seen.has(item.dish_id)) return;
    seen.add(item.dish_id);
    out.push(item);
  }

  for (let i = toolRuns.length - 1; i >= 0; i -= 1) {
    const run = toolRuns[i];
    if (run.status !== "ok" || !run.result || typeof run.result !== "object") continue;
    const res = run.result;

    if (run.tool_name === "search_restaurants") {
      const restaurants = Array.isArray(res.restaurants) ? res.restaurants : [];
      for (const rest of restaurants) {
        if (!rest || typeof rest !== "object") continue;
        const r = rest as Record<string, unknown>;
        const restId = asString(r.id);
        const restName = asString(r.name, "Restaurant");
        const dishes = Array.isArray(r.matching_dishes) ? r.matching_dishes : [];
        for (const raw of dishes) {
          if (!raw || typeof raw !== "object") continue;
          const d = raw as Record<string, unknown>;
          if (d.eligible === false) continue;
          const price = asNumber(d.price);
          if (price === null) continue;
          pushDish({
            dish_id: asString(d.id),
            restaurant_id: asString(d.restaurant_id, restId),
            restaurant_name: restName,
            name: asString(d.name),
            price,
            eta_minutes: asNumber(d.eta_minutes),
            spice_level: asNumber(d.spice_level) ?? 1,
            veg_type: asString(d.veg_type, "veg"),
            jain_friendly: Boolean(d.jain_friendly),
            allergens: asAllergens(d.allergens),
            source: "match",
          });
          if (out.length >= maxCards) return out;
        }
      }
      const overBudget = Array.isArray(res.over_budget_matches) ? res.over_budget_matches : [];
      for (const raw of overBudget) {
        if (!raw || typeof raw !== "object") continue;
        const a = raw as Record<string, unknown>;
        const price = asNumber(a.price);
        if (price === null) continue;
        pushDish({
          dish_id: asString(a.dish_id ?? a.id),
          restaurant_id: asString(a.restaurant_id),
          restaurant_name: asString(a.restaurant_name, "Restaurant"),
          name: asString(a.name),
          price,
          eta_minutes: asNumber(a.eta_minutes),
          spice_level: asNumber(a.spice_level) ?? 1,
          veg_type: asString(a.veg_type, "veg"),
          jain_friendly: Boolean(a.jain_friendly),
          allergens: asAllergens(a.allergens),
          source: "over_budget",
        });
        if (out.length >= maxCards) return out;
      }
      const alts = Array.isArray(res.safe_alternatives) ? res.safe_alternatives : [];
      for (const raw of alts) {
        if (!raw || typeof raw !== "object") continue;
        const a = raw as Record<string, unknown>;
        const price = asNumber(a.price);
        if (price === null) continue;
        pushDish({
          dish_id: asString(a.dish_id ?? a.id),
          restaurant_id: asString(a.restaurant_id),
          restaurant_name: asString(a.restaurant_name, "Restaurant"),
          name: asString(a.name),
          price,
          eta_minutes: asNumber(a.eta_minutes),
          spice_level: asNumber(a.spice_level) ?? 1,
          veg_type: asString(a.veg_type, "veg"),
          jain_friendly: Boolean(a.jain_friendly),
          allergens: asAllergens(a.allergens),
          source: "safe_alternative",
        });
        if (out.length >= maxCards) return out;
      }
    }

    if (run.tool_name === "get_menu") {
      const restObj =
        res.restaurant && typeof res.restaurant === "object"
          ? (res.restaurant as Record<string, unknown>)
          : {};
      const restId = asString(restObj.id ?? res.restaurant_id);
      const restName = asString(restObj.name ?? res.restaurant_name, "Restaurant");
      const rawItems = Array.isArray(res.dishes)
        ? res.dishes
        : Array.isArray(res.items)
          ? res.items
          : [];
      for (const raw of rawItems) {
        if (!raw || typeof raw !== "object") continue;
        const d = raw as Record<string, unknown>;
        if (d.eligible === false) continue;
        const price = asNumber(d.price);
        if (price === null) continue;
        pushDish({
          dish_id: asString(d.id),
          restaurant_id: asString(d.restaurant_id, restId),
          restaurant_name: restName,
          name: asString(d.name),
          price,
          eta_minutes: asNumber(d.eta_minutes),
          spice_level: asNumber(d.spice_level) ?? 1,
          veg_type: asString(d.veg_type, "veg"),
          jain_friendly: Boolean(d.jain_friendly),
          allergens: asAllergens(d.allergens),
          source: "match",
        });
        if (out.length >= maxCards) return out;
      }
    }
  }

  return out;
}
