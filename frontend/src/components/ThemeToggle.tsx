import { getThemeLabel, nextThemeMode, type ResolvedTheme, type ThemeMode } from "../lib/theme";
import { IconCloudSun, IconMoon, IconSun } from "./Icons";

interface ThemeToggleProps {
  mode: ThemeMode;
  resolved: ResolvedTheme;
  onChange: (mode: ThemeMode) => void;
  compact?: boolean;
}

export function ThemeToggle({ mode, resolved, onChange, compact = false }: ThemeToggleProps) {
  function renderIcon(theme: ResolvedTheme, size = 15) {
    if (theme === "morning") return <IconSun size={size} />;
    if (theme === "afternoon") return <IconCloudSun size={size} />;
    return <IconMoon size={size} />;
  }

  if (compact) {
    const label = `Theme: ${mode === "auto" ? `Auto (${getThemeLabel(resolved)})` : getThemeLabel(resolved)}. Click to switch.`;
    return (
      <button
        type="button"
        className="icon-btn theme-cycle-btn"
        aria-label={label}
        title={label}
        onClick={() => onChange(nextThemeMode(mode))}
      >
        {renderIcon(resolved, 15)}
        <span className="theme-cycle-label">
          {mode === "auto" ? "Auto" : getThemeLabel(resolved)}
        </span>
      </button>
    );
  }

  return (
    <div className="theme-switcher" role="group" aria-label="Time-of-day theme">
      <button
        type="button"
        className={`theme-btn ${resolved === "morning" ? "active" : ""}`}
        aria-pressed={resolved === "morning"}
        aria-label={`Morning lavender theme${mode === "auto" && resolved === "morning" ? " (auto)" : ""}`}
        title={mode === "morning" ? "Click to return to Auto" : "Morning (5am–12pm)"}
        onClick={() => onChange(mode === "morning" ? "auto" : "morning")}
      >
        <IconSun size={14} />
        <span>Morning</span>
      </button>
      <button
        type="button"
        className={`theme-btn ${resolved === "afternoon" ? "active" : ""}`}
        aria-pressed={resolved === "afternoon"}
        aria-label={`Afternoon purple theme${mode === "auto" && resolved === "afternoon" ? " (auto)" : ""}`}
        title={mode === "afternoon" ? "Click to return to Auto" : "Afternoon (12pm–6pm)"}
        onClick={() => onChange(mode === "afternoon" ? "auto" : "afternoon")}
      >
        <IconCloudSun size={14} />
        <span>Afternoon</span>
      </button>
      <button
        type="button"
        className={`theme-btn ${resolved === "night" ? "active" : ""}`}
        aria-pressed={resolved === "night"}
        aria-label={`Night violet dark theme${mode === "auto" && resolved === "night" ? " (auto)" : ""}`}
        title={mode === "night" ? "Click to return to Auto" : "Night (6pm–5am)"}
        onClick={() => onChange(mode === "night" ? "auto" : "night")}
      >
        <IconMoon size={14} />
        <span>Night</span>
      </button>
    </div>
  );
}
