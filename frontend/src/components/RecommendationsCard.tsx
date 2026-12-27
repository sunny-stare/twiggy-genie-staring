import { useState } from "react";
import { ApiError } from "../lib/api";
import type { RecommendationsResponse, TimeBucket } from "../types/api";
import { formatINR } from "../lib/events";
import { DaypartPoster } from "./DaypartPoster";
import { IconRepeat, IconSparkles, IconX } from "./Icons";

interface RecommendationsCardProps {
  data: RecommendationsResponse | null;
  memoryHidden: boolean;
  onToggleMemory: () => void;
  onSelectBucket: (bucket: TimeBucket) => void;
  onAskGenie: (prompt: string) => void;
  onAddDish: (dishId: string) => Promise<void>;
}

/**
 * G2 past-order preference memory ("Your usual from X?") + 6-daypart poster & weather picks.
 * Strictly read-only: never auto-adds or overrides diet, allergen, or budget policy.
 */
export function RecommendationsCard({
  data,
  memoryHidden,
  onToggleMemory,
  onSelectBucket,
  onAskGenie,
  onAddDish,
}: RecommendationsCardProps) {
  const [addingId, setAddingId] = useState<string | null>(null);
  const [addError, setAddError] = useState<string | null>(null);

  async function safeAdd(dishId: string) {
    setAddingId(dishId);
    setAddError(null);
    try {
      await onAddDish(dishId);
    } catch (err) {
      setAddError(err instanceof ApiError ? err.message : "Could not add dish to cart.");
    } finally {
      setAddingId(null);
    }
  }

  if (!data) return null;
  const showUsuals = !memoryHidden && data.usual_orders.length > 0;

  return (
    <section className="recs-panel" aria-label="Personalized safe picks">
      <DaypartPoster
        data={data}
        onSelectBucket={onSelectBucket}
        onAskGenie={onAskGenie}
        onAddDish={onAddDish}
      />

      {data.has_order_history && (
        <div className="recs-block">
          <div className="between">
            <div className="row" style={{ gap: "0.4rem" }}>
              <IconRepeat size={15} className="text-accent" />
              <strong>From your past orders</strong>
              <span className="muted recs-sub">Soft memory · policy always rechecked</span>
            </div>
            <button type="button" className="btn btn-ghost btn-sm" onClick={onToggleMemory}>
              {memoryHidden ? (
                "Show memory"
              ) : (
                <>
                  <IconX size={13} />
                  Hide memory
                </>
              )}
            </button>
          </div>

          {!memoryHidden && data.filtered_out_count > 0 && (
            <p className="muted recs-note">
              {data.filtered_out_count} past item{data.filtered_out_count === 1 ? "" : "s"} hidden
              because of your current diet, allergen, budget, or restaurant hours.
            </p>
          )}

          {addError && (
            <div className="banner banner-warn" role="alert">
              <span>{addError}</span>
            </div>
          )}

          {showUsuals && (
            <div className="recs-grid">
              {data.usual_orders.map((u) => (
                <article key={`${u.restaurant_id}-${u.dish_id}`} className="recs-card">
                  <div className="between">
                    <span className="badge badge-accent">{u.prompt_hint}</span>
                    <span className="badge badge-ok">Safe</span>
                  </div>
                  <strong>{u.dish_name}</strong>
                  <span className="muted tabular recs-meta">
                    {formatINR(u.current_price)} · ~{u.eta_minutes} min · ordered {u.order_count}×
                  </span>
                  <div className="row">
                    <button
                      type="button"
                      className="btn btn-sm"
                      disabled={addingId === u.dish_id}
                      onClick={() => void safeAdd(u.dish_id)}
                    >
                      {addingId === u.dish_id ? "Adding…" : "Add usual"}
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm btn-genie-soft"
                      onClick={() =>
                        onAskGenie(
                          `Check my usual ${u.dish_name} (${u.dish_id}) from ${u.restaurant_name} and preview if safe`,
                        )
                      }
                    >
                      <IconSparkles size={13} />
                      Ask Genie
                    </button>
                  </div>
                </article>
              ))}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
