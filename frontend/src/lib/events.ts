import type { DietType, OrderEventResponse, OrderResponse } from "../types/api";

export const DIET_OPTIONS: { value: DietType; label: string }[] = [
  { value: "veg", label: "Vegetarian" },
  { value: "jain", label: "Jain" },
  { value: "eggetarian", label: "Eggetarian" },
  { value: "nonveg", label: "Non-Veg" },
];

export const ALLERGEN_OPTIONS: { value: string; label: string }[] = [
  { value: "dairy", label: "Dairy" },
  { value: "peanut", label: "Peanut" },
  { value: "tree_nut", label: "Tree Nut" },
  { value: "gluten", label: "Gluten" },
  { value: "soy", label: "Soy" },
  { value: "egg", label: "Egg" },
  { value: "shellfish", label: "Shellfish" },
];

export const CITY_OPTIONS: string[] = ["Bengaluru", "Mumbai", "Pune", "Delhi", "Hyderabad", "Chennai"];

export const ORDER_STEPS: string[] = [
  "PLACED",
  "ACCEPTED",
  "PREPARING",
  "OUT_FOR_DELIVERY",
  "DELIVERED",
];

export const TERMINAL_ORDER_STATUSES = new Set<string>(["DELIVERED", "CANCELLED"]);

export const QUICK_PROMPTS: { label: string; text: string }[] = [
  { label: "Under ₹350 safe", text: "Find safe veg food under ₹350 with quick delivery" },
  { label: "Hinglish spicy", text: "Kuch spicy veg khaana dikhao budget ke andar, confirm karne se pehle batana" },
  { label: "View cart", text: "Show what is in my cart right now" },
  { label: "Preview checkout", text: "Preview my order so I can review the total before placing" },
];

export function formatINR(amount: number | null | undefined): string {
  if (amount === null || amount === undefined || Number.isNaN(amount)) {
    return "₹0";
  }
  const hasFraction = Math.abs(amount % 1) > 0.001;
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    minimumFractionDigits: hasFraction ? 2 : 0,
    maximumFractionDigits: 2,
  }).format(amount);
}

/**
 * Deduplicate order events by monotonic `seq` (falling back to `id`) and return sorted ascending.
 * Ensures replayed or duplicated SSE events produce exactly one UI update.
 */
export function mergeOrderEvents(
  existing: OrderEventResponse[],
  incoming: OrderEventResponse[],
): OrderEventResponse[] {
  const bySeq = new Map<number, OrderEventResponse>();
  for (const ev of existing) {
    bySeq.set(ev.seq, ev);
  }
  for (const ev of incoming) {
    if (!bySeq.has(ev.seq)) {
      bySeq.set(ev.seq, ev);
    }
  }
  return Array.from(bySeq.values()).sort((a, b) => a.seq - b.seq);
}

/**
 * Reconcile an authoritative snapshot against current UI order state.
 * Never lets an older version overwrite a newer state, while always merging events monotonically.
 */
export function reconcileOrderSnapshot(
  current: OrderResponse | null,
  snapshot: OrderResponse,
): OrderResponse {
  if (!current || current.id !== snapshot.id) {
    return {
      ...snapshot,
      events: mergeOrderEvents([], snapshot.events),
    };
  }
  const events = mergeOrderEvents(current.events, snapshot.events);
  if (snapshot.version < current.version) {
    return {
      ...current,
      events,
    };
  }
  return {
    ...snapshot,
    events,
  };
}

export interface ParsedSseEvent {
  id: string | null;
  event: string;
  data: string;
}

/**
 * Incrementally parse SSE wire text into complete event records plus trailing buffer remainder.
 */
export function parseSseChunk(
  buffer: string,
  chunk: string,
): { events: ParsedSseEvent[]; rest: string } {
  const combined = (buffer + chunk).replace(/\r\n/g, "\n");
  const blocks = combined.split("\n\n");
  const rest = blocks.pop() ?? "";
  const events: ParsedSseEvent[] = [];

  for (const block of blocks) {
    if (!block.trim()) continue;
    let id: string | null = null;
    let event = "message";
    const dataLines: string[] = [];

    for (const line of block.split("\n")) {
      if (line.startsWith(":")) continue;
      if (line.startsWith("id:")) {
        id = line.slice(3).trim();
      } else if (line.startsWith("event:")) {
        event = line.slice(6).trim() || "message";
      } else if (line.startsWith("data:")) {
        dataLines.push(line.slice(5).trimStart());
      }
    }

    if (dataLines.length > 0) {
      events.push({ id, event, data: dataLines.join("\n") });
    }
  }

  return { events, rest };
}

export function isStaleConfirmationCode(code: string | null | undefined): boolean {
  if (!code) return false;
  return new Set([
    "CONFIRMATION_INVALID",
    "CONFIRMATION_EXPIRED",
    "CONFIRMATION_USED",
    "CONFIRMATION_CONSUMED",
    "CONFIRMATION_MISMATCH",
    "STALE_PREVIEW",
    "CART_VERSION_CONFLICT",
    "STALE_CART_VERSION",
    "PROFILE_VERSION_CONFLICT",
    "STALE_PROFILE_VERSION",
    "PREVIEW_STALE",
  ]).has(code);
}

export function statusLabel(status: string): string {
  return status
    .toLowerCase()
    .split("_")
    .map((part) => (part ? part[0].toUpperCase() + part.slice(1) : ""))
    .join(" ");
}

/**
 * Safely convert an agent turn `error` (string or structured provider error object)
 * into a human-readable message so React never attempts to render an object child.
 */
export function formatAgentError(error: unknown): string | null {
  if (!error) return null;
  if (typeof error === "string") return error;
  if (typeof error === "object") {
    const rec = error as Record<string, unknown>;
    const msg = typeof rec.message === "string" && rec.message.trim() ? rec.message.trim() : null;
    const kind = typeof rec.error_kind === "string" ? rec.error_kind : null;
    if (msg && kind === "missing_key") {
      return `${msg}. You can still order safely via Browse Menu.`;
    }
    if (msg) return msg;
    if (kind) return `Assistant unavailable (${kind}).`;
  }
  return "Genie is temporarily unavailable. You can still order safely via Browse Menu.";
}
