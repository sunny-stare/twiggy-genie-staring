import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const cssPath = join(here, "..", "src", "styles.css");
const css = readFileSync(cssPath, "utf8");

function extractVars(selectorRegex) {
  const match = css.match(selectorRegex);
  if (!match) return {};
  const body = match[1];
  const vars = {};
  const varRe = /(--[a-z0-9-]+)\s*:\s*([^;]+);/gi;
  let m;
  while ((m = varRe.exec(body)) !== null) {
    vars[m[1]] = m[2].trim();
  }
  return vars;
}

function parseHex(hex) {
  const clean = hex.replace("#", "").trim();
  if (clean.length === 3) {
    return {
      r: parseInt(clean[0] + clean[0], 16),
      g: parseInt(clean[1] + clean[1], 16),
      b: parseInt(clean[2] + clean[2], 16),
      a: 1,
    };
  }
  if (clean.length === 6) {
    return {
      r: parseInt(clean.slice(0, 2), 16),
      g: parseInt(clean.slice(2, 4), 16),
      b: parseInt(clean.slice(4, 6), 16),
      a: 1,
    };
  }
  return null;
}

function parseColor(raw) {
  if (!raw) return null;
  const s = raw.trim();
  if (s.startsWith("#")) return parseHex(s);
  const rgba = s.match(/rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)(?:\s*,\s*([\d.]+))?\s*\)/i);
  if (rgba) {
    return {
      r: Number(rgba[1]),
      g: Number(rgba[2]),
      b: Number(rgba[3]),
      a: rgba[4] !== undefined ? Number(rgba[4]) : 1,
    };
  }
  return null;
}

function extractGradientStops(raw) {
  const stops = [];
  const tokenRe = /(#[0-9a-fA-F]{3,6}|rgba?\([^)]+\))/g;
  let m;
  while ((m = tokenRe.exec(raw)) !== null) {
    const parsed = parseColor(m[1]);
    if (parsed) stops.push({ raw: m[1], color: parsed });
  }
  return stops;
}

function blendOver(fg, bg) {
  const a = fg.a;
  return {
    r: fg.r * a + bg.r * (1 - a),
    g: fg.g * a + bg.g * (1 - a),
    b: fg.b * a + bg.b * (1 - a),
    a: 1,
  };
}

function srgbToLinear(c) {
  const n = c / 255;
  return n <= 0.03928 ? n / 12.92 : Math.pow((n + 0.055) / 1.055, 2.4);
}

function luminance(rgb) {
  return (
    0.2126 * srgbToLinear(rgb.r) +
    0.7152 * srgbToLinear(rgb.g) +
    0.0722 * srgbToLinear(rgb.b)
  );
}

function contrastRatio(c1, c2) {
  const l1 = luminance(c1);
  const l2 = luminance(c2);
  const light = Math.max(l1, l2);
  const dark = Math.min(l1, l2);
  return (light + 0.05) / (dark + 0.05);
}

const morningVars = extractVars(/:root,\s*\[data-theme="morning"\]\s*\{([^}]+)\}/i);
const afternoonVars = {
  ...morningVars,
  ...extractVars(/\[data-theme="afternoon"\]\s*\{([^}]+)\}/i),
};
const nightVars = {
  ...morningVars,
  ...extractVars(/\[data-theme="night"\]\s*\{([^}]+)\}/i),
};

const themes = {
  morning: morningVars,
  afternoon: afternoonVars,
  night: nightVars,
};

const PAIRS = [
  // Normal text (WCAG AA 4.5:1)
  ["--ink", "--bg", 4.5, "text"],
  ["--ink", "--surface", 4.5, "text"],
  ["--ink", "--surface-alt", 4.5, "text"],
  ["--ink-secondary", "--bg", 4.5, "text"],
  ["--ink-secondary", "--surface", 4.5, "text"],
  ["--ink-secondary", "--surface-alt", 4.5, "text"],
  ["--muted", "--bg", 4.5, "text"],
  ["--muted", "--surface", 4.5, "text"],
  ["--muted", "--surface-alt", 4.5, "text"],
  ["--accent", "--bg", 4.5, "text"],
  ["--accent", "--surface", 4.5, "text"],
  ["--accent", "--accent-soft", 4.5, "text"],
  ["--ok", "--ok-soft", 4.5, "text"],
  ["--warn", "--warn-soft", 4.5, "text"],
  ["--danger", "--danger-soft", 4.5, "text"],
  // Large text / icons & non-text control boundaries (WCAG 1.4.3 large / 1.4.11 UI 3.0:1)
  ["--rating-color", "--surface", 3.0, "large/icon"],
  ["--accent", "--bg", 3.0, "focus-ring"],
  ["--accent", "--surface", 3.0, "focus-ring"],
  ["--border-strong", "--bg", 3.0, "control-border"],
  ["--border-strong", "--surface", 3.0, "control-border"],
  ["--border-strong", "--surface-alt", 3.0, "control-border"],
];

let totalChecks = 0;
let failures = 0;

for (const [themeName, vars] of Object.entries(themes)) {
  const surface = parseColor(vars["--surface"]);
  if (!surface) {
    console.error(`[FAIL] ${themeName}: missing --surface`);
    failures++;
    continue;
  }

  for (const [fgKey, bgKey, threshold, kind] of PAIRS) {
    const fgRaw = parseColor(vars[fgKey]);
    const bgRaw = parseColor(vars[bgKey]);
    if (!fgRaw || !bgRaw) {
      console.error(`[FAIL] ${themeName}: missing ${fgKey} or ${bgKey}`);
      failures++;
      continue;
    }
    const bgResolved = bgRaw.a < 1 ? blendOver(bgRaw, surface) : bgRaw;
    const fgResolved = fgRaw.a < 1 ? blendOver(fgRaw, bgResolved) : fgRaw;
    const ratio = contrastRatio(fgResolved, bgResolved);
    totalChecks++;
    if (ratio < threshold) {
      console.error(
        `[FAIL] ${themeName} [${kind}]: ${fgKey} (${vars[fgKey]}) on ${bgKey} (${vars[bgKey]}) = ${ratio.toFixed(2)}:1 (min ${threshold}:1)`,
      );
      failures++;
    }
  }

  // Primary gradient stops vs --accent-on (buttons, user bubble, skip-link)
  const accentOn = parseColor(vars["--accent-on"]);
  const stops = extractGradientStops(vars["--grad-primary"] || "");
  for (const stop of stops) {
    const ratio = contrastRatio(accentOn, stop.color);
    totalChecks++;
    if (ratio < 4.5) {
      console.error(
        `[FAIL] ${themeName}: --accent-on (${vars["--accent-on"]}) on --grad-primary stop ${stop.raw} = ${ratio.toFixed(2)}:1 (min 4.5:1)`,
      );
      failures++;
    }
  }

  // Solid danger button (#fff vs --danger-solid)
  const white = parseHex("#ffffff");
  const dangerSolid = parseColor(vars["--danger-solid"]);
  if (dangerSolid) {
    const ratio = contrastRatio(white, dangerSolid);
    totalChecks++;
    if (ratio < 4.5) {
      console.error(
        `[FAIL] ${themeName}: #ffffff on --danger-solid (${vars["--danger-solid"]}) = ${ratio.toFixed(2)}:1 (min 4.5:1)`,
      );
      failures++;
    }
  }
}

console.log(`Contrast validation complete: ${totalChecks - failures}/${totalChecks} checks passed across 3 themes.`);
if (failures > 0) {
  process.exit(1);
}
