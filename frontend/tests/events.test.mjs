import assert from "node:assert/strict";
import test from "node:test";
import { build } from "esbuild";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const eventsEntry = join(here, "..", "src", "lib", "events.ts");
const formatEntry = join(here, "..", "src", "lib", "format.ts");
const markdownEntry = join(here, "..", "src", "lib", "markdown.ts");
const themeEntry = join(here, "..", "src", "lib", "theme.ts");
const outDir = mkdtempSync(join(tmpdir(), "twiggy-fe-test-"));
const eventsOut = join(outDir, "events.mjs");
const formatOut = join(outDir, "format.mjs");
const markdownOut = join(outDir, "markdown.mjs");
const themeOut = join(outDir, "theme.mjs");

await Promise.all([
  build({
    entryPoints: [eventsEntry],
    bundle: true,
    format: "esm",
    platform: "node",
    outfile: eventsOut,
  }),
  build({
    entryPoints: [formatEntry],
    bundle: true,
    format: "esm",
    platform: "node",
    outfile: formatOut,
  }),
  build({
    entryPoints: [markdownEntry],
    bundle: true,
    format: "esm",
    platform: "node",
    outfile: markdownOut,
  }),
  build({
    entryPoints: [themeEntry],
    bundle: true,
    format: "esm",
    platform: "node",
    outfile: themeOut,
  }),
]);

const [mod, fmt, md, th] = await Promise.all([
  import(pathToFileURL(eventsOut).href),
  import(pathToFileURL(formatOut).href),
  import(pathToFileURL(markdownOut).href),
  import(pathToFileURL(themeOut).href),
]);
const {
  formatAgentError,
  formatINR,
  isStaleConfirmationCode,
  mergeOrderEvents,
  parseSseChunk,
  reconcileOrderSnapshot,
} = mod;
const {
  buildConstraintSummary,
  formatCallCount,
  formatElapsedSeconds,
  formatEtaLabel,
  formatSpice,
  humanizeAllergen,
  humanizeBlockCode,
  humanizeDiet,
} = fmt;
const { parseInlineMarkdown, parseMarkdownBlocks } = md;
const { getMealGreeting, getThemeLabel, nextThemeMode, resolveThemeByHour } = th;

test("mergeOrderEvents deduplicates replayed events by seq and keeps ascending order", () => {
  const e1 = { id: "a", seq: 1, event_type: "status", status: "PLACED", message: "Placed", created_at: "2026-12-23T00:00:00Z" };
  const e2 = { id: "b", seq: 2, event_type: "status", status: "ACCEPTED", message: "Accepted", created_at: "2026-12-23T00:00:30Z" };
  const merged = mergeOrderEvents([e1, e2], [e2, e1]);
  assert.equal(merged.length, 2);
  assert.deepEqual(
    merged.map((e) => e.seq),
    [1, 2],
  );
});

test("reconcileOrderSnapshot never lets stale version overwrite newer order state", () => {
  const current = {
    id: "ord_1",
    version: 3,
    status: "PREPARING",
    events: [
      { id: "1", seq: 1, event_type: "status", status: "PLACED", message: "Placed", created_at: "t1" },
      { id: "2", seq: 2, event_type: "status", status: "ACCEPTED", message: "Accepted", created_at: "t2" },
    ],
  };
  const stale = {
    id: "ord_1",
    version: 2,
    status: "ACCEPTED",
    events: [
      { id: "1", seq: 1, event_type: "status", status: "PLACED", message: "Placed", created_at: "t1" },
    ],
  };
  const result = reconcileOrderSnapshot(current, stale);
  assert.equal(result.version, 3);
  assert.equal(result.status, "PREPARING");
  assert.equal(result.events.length, 2);
});

test("parseSseChunk handles partial chunks and multiple events", () => {
  const first = parseSseChunk("", 'id: 1\nevent: order_event\ndata: {"seq":1}\n\npartial');
  assert.equal(first.events.length, 1);
  assert.equal(first.events[0].id, "1");
  assert.equal(first.events[0].event, "order_event");
  assert.equal(first.events[0].data, '{"seq":1}');
  assert.equal(first.rest, "partial");

  const second = parseSseChunk(first.rest, '\nevent: done\ndata: {"reason":"terminal"}\n\n');
  assert.equal(second.events.length, 1);
  assert.equal(second.events[0].event, "done");
  assert.equal(second.rest, "");
});

test("isStaleConfirmationCode identifies stale/version conflict errors", () => {
  assert.equal(isStaleConfirmationCode("CONFIRMATION_INVALID"), true);
  assert.equal(isStaleConfirmationCode("CART_VERSION_CONFLICT"), true);
  assert.equal(isStaleConfirmationCode("STALE_PREVIEW"), true);
  assert.equal(isStaleConfirmationCode("ALLERGEN_CONFLICT"), false);
  assert.equal(formatINR(343), "₹343");
});

test("formatAgentError safely formats structured provider error objects", () => {
  assert.equal(formatAgentError(null), null);
  assert.equal(formatAgentError("Timeout"), "Timeout");
  assert.equal(
    formatAgentError({
      error_kind: "missing_key",
      provider: "unconfigured",
      model: "none",
      message: "LLM provider is not configured",
    }),
    "LLM provider is not configured. You can still order safely via Browse Menu.",
  );
  assert.equal(
    formatAgentError({ error_kind: "rate_limit" }),
    "Assistant unavailable (rate_limit).",
  );
});

test("format helpers humanize codes, allergens, counts, elapsed time, and constraints", () => {
  assert.equal(humanizeDiet("veg"), "Vegetarian");
  assert.equal(humanizeDiet("jain"), "Jain");
  assert.equal(humanizeAllergen("tree_nut"), "Tree Nut");
  assert.equal(humanizeAllergen("peanut"), "Peanut");
  assert.equal(humanizeBlockCode("INELIGIBLE_DIET"), "Diet excluded");
  assert.equal(humanizeBlockCode("ALLERGEN_UNKNOWN"), "Allergen unverified");
  assert.equal(humanizeBlockCode(null), "Blocked");
  assert.equal(formatSpice(2), "Spice 2/5");
  assert.equal(formatCallCount(1), "1 call");
  assert.equal(formatCallCount(3), "3 calls");
  assert.equal(formatEtaLabel(22, true), "~22 min (est.)");
  assert.equal(formatEtaLabel(null), "ETA unavailable");
  assert.equal(formatElapsedSeconds(0), "0s");
  assert.equal(formatElapsedSeconds(65), "1m 05s");
  assert.equal(
    buildConstraintSummary({ diet: "veg", allergens: ["peanut", "tree_nut"], budget: 500, city: "Bengaluru" }),
    "veg · no peanut · no tree nut · cap ₹500 · Bengaluru",
  );
});

test("markdown parser safely tokenizes bold, italic, code, and lists", () => {
  const inline = parseInlineMarkdown("Try **Masala Dosa** (*spicy*) with `R085` — 2 * 3 ok");
  assert.deepEqual(inline, [
    { type: "text", value: "Try " },
    { type: "bold", value: "Masala Dosa" },
    { type: "text", value: " (" },
    { type: "italic", value: "spicy" },
    { type: "text", value: ") with " },
    { type: "code", value: "R085" },
    { type: "text", value: " — 2 * 3 ok" },
  ]);

  const blocks = parseMarkdownBlocks(
    "### Safe picks\n- **Idli** (₹120)\n- **Dosa** (₹180)\n\n1. Add\n2. Confirm",
  );
  assert.equal(blocks.length, 3);
  assert.equal(blocks[0].type, "heading");
  assert.equal(blocks[0].level, 4);
  assert.equal(blocks[1].type, "ul");
  assert.equal(blocks[1].items.length, 2);
  assert.equal(blocks[2].type, "ol");
  assert.equal(blocks[2].items.length, 2);
  assert.equal(blocks[2].start, undefined);

  const interrupted = parseMarkdownBlocks(
    "1. **Kadai Paneer**\n- Price: Rs 272\n2. **Schezwan Fried Rice**\n- Price: Rs 286",
  );
  assert.equal(interrupted.length, 4);
  assert.equal(interrupted[0].type, "ol");
  assert.equal(interrupted[0].start, undefined);
  assert.equal(interrupted[1].type, "ul");
  assert.equal(interrupted[2].type, "ol");
  assert.equal(interrupted[2].start, 2);
});

test("theme helpers map morning/afternoon/night hours, greetings, and cycle order", () => {
  assert.equal(resolveThemeByHour(5), "morning");
  assert.equal(resolveThemeByHour(11), "morning");
  assert.equal(resolveThemeByHour(12), "afternoon");
  assert.equal(resolveThemeByHour(17), "afternoon");
  assert.equal(resolveThemeByHour(18), "night");
  assert.equal(resolveThemeByHour(2), "night");
  assert.equal(getThemeLabel("morning"), "Morning");
  assert.equal(getMealGreeting("afternoon"), "Good afternoon");
  assert.equal(getMealGreeting("night"), "Good evening");
  assert.equal(nextThemeMode("auto"), "morning");
  assert.equal(nextThemeMode("morning"), "afternoon");
  assert.equal(nextThemeMode("afternoon"), "night");
  assert.equal(nextThemeMode("night"), "auto");
});

test.after(() => {
  rmSync(outDir, { recursive: true, force: true });
});
