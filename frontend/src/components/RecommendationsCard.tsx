import type { RecommendationsResponse } from "../types/api";
import { formatINR } from "../lib/events";
import { IconClock, IconRepeat, IconSparkles, IconX } from "./Icons";

interface RecommendationsCardProps {
  data: RecommendationsResponse | null;
  memoryHidden: boolean;
  onToggleMemory: () => void;
  onAskGenie: (prompt: string) => void;
  onAddDish: (dishId: string) => Promise<void>;
}

/**
 * G2 past-order preference memory ("Your usual from X?") + E2.6a IST time-of-day picks.
 * Strictly read-only: never auto-adds or overrides diet, allergen, or budget policy.
 */
export function RecommendationsCard({
  data,
  memoryHidden,
  onToggleMemory,
  onAskGenie,
  onAddDish,
}: RecommendationsCardProps) {
  if (!data) return null;
  const showUsuals = !memoryHidden && data.usual_orders.length > 0;
  const showTimePicks = data.time_of_day_picks.length > 0;
  if (!showUsuals && !showTimePicks && !data.has_order_history) return null;

  return (
    <section className="recs-panel" aria-label="Personalized safe picks">
      {data.has_order_history && (
        <div className="recs-block">
          <div className="between">
            <div className="row" style={{ gap: "0.4rem" }}>
              <IconRepeat size={15} className="text-accent" />
              <strong>From your past orders</strong>
              <span className="muted recs-sub">
                Soft memory · policy always rechecked
              </span>
            </div>
            <button type="button" className="btn btn-ghost btn-sm" onClick={onToggleMemory}>
              {memoryHidden ? "Show memory" : (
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
                      onClick={() => void onAddDish(u.dish_id)}
                    >
                      Add usual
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

      {showTimePicks && (
        <div className="recs-block">
          <div className="row" style={{ gap: "0.4rem" }}>
            <IconClock size={15} className="text-accent" />
            <strong>{data.time_label}</strong>
          </div>
          <div className="recs-grid">
            {data.time_of_day_picks.map((p) => (
              <article key={p.dish_id} className="recs-card">
                <div className="between">
                  <span className="muted recs-cuisine">{p.restaurant_name}</span>
                  <span className="badge badge-ok">Safe</span>
                </div>
                <strong>{p.dish_name}</strong>
                <span className="muted tabular recs-meta">
                  {formatINR(p.current_price)} · ~{p.eta_minutes} min · {p.cuisine}
                </span>
                <div className="row">
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => void onAddDish(p.dish_id)}
                  >
                    Add
                  </button>
                  <button
                    type="button"
                    className="btn btn-sm btn-genie-soft"
                    onClick={() =>
                      onAskGenie(`Tell me about ${p.dish_name} (${p.dish_id}) from ${p.restaurant_name}`)
                    }
                  >
                    Ask Genie
                  </button>
                </div>
              </article>
            ))}
          </div>
        </div>
      )}
    </section>
  );
}
