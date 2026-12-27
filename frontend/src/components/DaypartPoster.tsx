import type { RecommendationsResponse, TimeBucket } from "../types/api";
import { formatINR } from "../lib/events";
import { IconCloudRain, IconSparkles } from "./Icons";

const SHORT_LABELS: Record<TimeBucket, string> = {
  late_night: "Late night",
  early_morning: "Early AM",
  morning: "Morning",
  afternoon: "Afternoon",
  evening: "Evening",
  night: "Night",
};

const ALL_BUCKETS: TimeBucket[] = [
  "late_night",
  "early_morning",
  "morning",
  "afternoon",
  "evening",
  "night",
];

function PosterArtwork({ bucket }: { bucket: TimeBucket }) {
  if (bucket === "late_night") {
    return (
      <svg viewBox="0 0 220 90" className="poster-art" aria-hidden="true">
        <circle cx="172" cy="24" r="14" fill="currentColor" opacity="0.22" />
        <path d="M170 12a12 12 0 1 0 14 17 10 10 0 1 1-14-17z" fill="currentColor" opacity="0.85" />
        <circle cx="48" cy="18" r="1.8" fill="currentColor" opacity="0.7" />
        <circle cx="88" cy="30" r="1.4" fill="currentColor" opacity="0.6" />
        <circle cx="122" cy="15" r="2" fill="currentColor" opacity="0.75" />
        <path d="M0 78 L34 58 L62 66 L96 48 L134 62 L166 50 L220 72 L220 90 L0 90Z" fill="currentColor" opacity="0.18" />
      </svg>
    );
  }
  if (bucket === "early_morning") {
    return (
      <svg viewBox="0 0 220 90" className="poster-art" aria-hidden="true">
        <circle cx="110" cy="64" r="26" fill="currentColor" opacity="0.25" />
        <circle cx="110" cy="64" r="16" fill="currentColor" opacity="0.65" />
        <path d="M0 68 Q55 52 110 64 T220 62 L220 90 L0 90Z" fill="currentColor" opacity="0.22" />
      </svg>
    );
  }
  if (bucket === "morning") {
    return (
      <svg viewBox="0 0 220 90" className="poster-art" aria-hidden="true">
        <circle cx="168" cy="28" r="18" fill="currentColor" opacity="0.32" />
        <circle cx="168" cy="28" r="10" fill="currentColor" opacity="0.75" />
        <rect x="34" y="42" width="38" height="24" rx="5" fill="currentColor" opacity="0.28" />
        <path d="M44 36 C44 30, 48 30, 48 24 M54 36 C54 30, 58 30, 58 24" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" fill="none" opacity="0.55" />
      </svg>
    );
  }
  if (bucket === "afternoon") {
    return (
      <svg viewBox="0 0 220 90" className="poster-art" aria-hidden="true">
        <circle cx="110" cy="24" r="20" fill="currentColor" opacity="0.25" />
        <circle cx="110" cy="24" r="11" fill="currentColor" opacity="0.7" />
        <path d="M20 82 Q110 38 200 82" stroke="currentColor" strokeWidth="3" fill="none" opacity="0.28" />
      </svg>
    );
  }
  if (bucket === "evening") {
    return (
      <svg viewBox="0 0 220 90" className="poster-art" aria-hidden="true">
        <circle cx="66" cy="54" r="22" fill="currentColor" opacity="0.28" />
        <circle cx="144" cy="24" r="5" fill="currentColor" opacity="0.65" />
        <circle cx="176" cy="34" r="4" fill="currentColor" opacity="0.55" />
        <path d="M0 70 Q70 50 140 66 T220 60 L220 90 L0 90Z" fill="currentColor" opacity="0.2" />
      </svg>
    );
  }
  return (
    <svg viewBox="0 0 220 90" className="poster-art" aria-hidden="true">
      <circle cx="178" cy="26" r="13" fill="currentColor" opacity="0.26" />
      <circle cx="42" cy="22" r="2" fill="currentColor" opacity="0.75" />
      <circle cx="76" cy="14" r="1.5" fill="currentColor" opacity="0.6" />
      <circle cx="116" cy="28" r="2" fill="currentColor" opacity="0.7" />
      <rect x="0" y="66" width="220" height="24" fill="currentColor" opacity="0.14" />
    </svg>
  );
}

interface DaypartPosterProps {
  data: RecommendationsResponse;
  onSelectBucket: (bucket: TimeBucket) => void;
  onAskGenie: (prompt: string) => void;
  onAddDish?: (dishId: string) => Promise<void>;
  compact?: boolean;
}

/**
 * 6-period IST Daypart Recommendation Poster + live Open-Meteo weather strip.
 * Strictly read-only: never auto-adds or bypasses diet/allergen/budget policy.
 */
export function DaypartPoster({
  data,
  onSelectBucket,
  onAskGenie,
  onAddDish,
  compact = false,
}: DaypartPosterProps) {
  const weather = data.weather ?? null;
  const weatherPicks = data.weather_picks ?? [];

  return (
    <section
      className={`daypart-poster poster-${data.time_bucket}${compact ? " compact" : ""}`}
      aria-label={`${data.time_label} recommendation poster`}
    >
      <div className="poster-top">
        <div className="poster-copy">
          <div className="row" style={{ gap: "0.4rem", flexWrap: "wrap" }}>
            <span className="poster-pill">{SHORT_LABELS[data.time_bucket]}</span>
            {weather && (
              <span
                className={`poster-weather-pill${weather.available ? " live" : ""}`}
                title={
                  weather.available && weather.fetched_at
                    ? `Source: ${weather.source} · ${weather.fetched_at}`
                    : "Open-Meteo weather unavailable — fallback mode"
                }
              >
                <IconCloudRain size={13} />
                {weather.label}
              </span>
            )}
          </div>
          <h3 className="poster-title">{data.time_label}</h3>
          <p className="poster-tagline">{data.time_tagline}</p>
        </div>
        <PosterArtwork bucket={data.time_bucket} />
      </div>

      <div className="poster-tabs" role="tablist" aria-label="Switch daypart poster">
        {ALL_BUCKETS.map((b) => (
          <button
            key={b}
            type="button"
            role="tab"
            aria-selected={data.time_bucket === b}
            className={`poster-tab${data.time_bucket === b ? " active" : ""}`}
            onClick={() => onSelectBucket(b)}
          >
            {SHORT_LABELS[b]}
          </button>
        ))}
      </div>

      {!compact && data.time_of_day_picks.length > 0 && (
        <div className="poster-picks">
          {data.time_of_day_picks.map((p) => (
            <article key={p.dish_id} className="poster-pick-card">
              <div className="between">
                <strong className="poster-pick-name">{p.dish_name}</strong>
                <span className="tabular poster-pick-price">{formatINR(p.current_price)}</span>
              </div>
              <span className="poster-pick-meta">
                {p.restaurant_name} · ~{p.eta_minutes}m
              </span>
              <div className="row" style={{ gap: "0.35rem" }}>
                {onAddDish && (
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => {
                      void onAddDish(p.dish_id).catch(() => {
                        // parent surfaces error banner via callback
                      });
                    }}
                  >
                    Add
                  </button>
                )}
                <button
                  type="button"
                  className="btn btn-sm btn-genie-soft"
                  onClick={() =>
                    onAskGenie(
                      `Recommend ${p.dish_name} (${p.dish_id}) from ${p.restaurant_name} for ${SHORT_LABELS[data.time_bucket].toLowerCase()}`,
                    )
                  }
                >
                  <IconSparkles size={12} />
                  Ask Genie
                </button>
              </div>
            </article>
          ))}
        </div>
      )}

      {!compact && weather?.available && weatherPicks.length > 0 && (
        <div className="poster-weather-box">
          <div className="poster-weather-head">
            <IconCloudRain size={14} />
            <strong>{data.weather_tagline ?? `Picks for ${weather.label}`}</strong>
            <span className="poster-weather-src">({weather.source}, live city weather)</span>
          </div>
          <div className="poster-weather-chips">
            {weatherPicks.map((wp) => (
              <button
                key={wp.dish_id}
                type="button"
                className="poster-weather-chip"
                onClick={() =>
                  onAskGenie(
                    `It is ${weather.label} in ${weather.city}. Show details for ${wp.dish_name} (${wp.dish_id}) from ${wp.restaurant_name}`,
                  )
                }
              >
                {wp.dish_name} · {formatINR(wp.current_price)}
              </button>
            ))}
          </div>
        </div>
      )}
    </section>
  );
}
