export type ThemeMode = "auto" | "morning" | "afternoon" | "night";
export type ResolvedTheme = "morning" | "afternoon" | "night";

export const THEME_STORAGE_KEY = "twiggy_genie_theme_mode";

export function resolveThemeByHour(hour: number): ResolvedTheme {
  const normalized = ((Math.floor(hour) % 24) + 24) % 24;
  if (normalized >= 5 && normalized < 12) return "morning";
  if (normalized >= 12 && normalized < 18) return "afternoon";
  return "night";
}

export function resolveTheme(mode: ThemeMode, now: Date = new Date()): ResolvedTheme {
  if (mode === "auto") return resolveThemeByHour(now.getHours());
  return mode;
}

export function getThemeLabel(theme: ResolvedTheme): string {
  if (theme === "morning") return "Morning";
  if (theme === "afternoon") return "Afternoon";
  return "Night";
}

export function getMealGreeting(theme: ResolvedTheme): string {
  if (theme === "morning") return "Good morning";
  if (theme === "afternoon") return "Good afternoon";
  return "Good evening";
}

export function nextThemeMode(mode: ThemeMode): ThemeMode {
  if (mode === "auto") return "morning";
  if (mode === "morning") return "afternoon";
  if (mode === "afternoon") return "night";
  return "auto";
}

export function getInitialThemeMode(): ThemeMode {
  try {
    const raw = localStorage.getItem(THEME_STORAGE_KEY);
    if (raw === "auto" || raw === "morning" || raw === "afternoon" || raw === "night") {
      return raw;
    }
  } catch {
    // ignore storage errors
  }
  return "auto";
}

export function saveThemeMode(mode: ThemeMode): void {
  try {
    localStorage.setItem(THEME_STORAGE_KEY, mode);
  } catch {
    // ignore storage errors
  }
}

export function applyResolvedTheme(theme: ResolvedTheme): void {
  if (typeof document !== "undefined") {
    document.documentElement.dataset.theme = theme;
  }
}
