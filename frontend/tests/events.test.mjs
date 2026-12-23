import assert from "node:assert/strict";
import test from "node:test";
import { build } from "esbuild";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const entry = join(here, "..", "src", "lib", "events.ts");
const outDir = mkdtempSync(join(tmpdir(), "twiggy-fe-test-"));
const outFile = join(outDir, "events.mjs");

await build({
  entryPoints: [entry],
  bundle: true,
  format: "esm",
  platform: "node",
  outfile: outFile,
});

const mod = await import(pathToFileURL(outFile).href);
const {
  formatAgentError,
  formatINR,
  isStaleConfirmationCode,
  mergeOrderEvents,
  parseSseChunk,
  reconcileOrderSnapshot,
} = mod;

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

test.after(() => {
  rmSync(outDir, { recursive: true, force: true });
});
