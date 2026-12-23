import { useState, type FormEvent } from "react";
import { api, ApiError } from "../lib/api";
import { formatAgentError, formatINR, isStaleConfirmationCode, QUICK_PROMPTS } from "../lib/events";
import type {
  AgentSessionResponse,
  AgentToolRunItem,
  OrderResponse,
  ProfileResponse,
} from "../types/api";

interface ChatPanelProps {
  token: string;
  profile: ProfileResponse;
  session: AgentSessionResponse | null;
  onSessionChange: (session: AgentSessionResponse) => void;
  onRefreshCart: () => Promise<void>;
  onOrderPlaced: (order: OrderResponse) => Promise<void>;
  onNewSession: () => Promise<void>;
  onGoToMenu: () => void;
}

export function ChatPanel({
  token,
  profile,
  session,
  onSessionChange,
  onRefreshCart,
  onOrderPlaced,
  onNewSession,
  onGoToMenu,
}: ChatPanelProps) {
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [approving, setApproving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [lastToolRuns, setLastToolRuns] = useState<AgentToolRunItem[]>([]);

  async function sendText(text: string) {
    const trimmed = text.trim();
    if (!trimmed || busy) return;
    setError(null);
    setBusy(true);
    try {
      let activeSession = session;
      if (!activeSession) {
        activeSession = await api.createAgentSession(token);
        onSessionChange(activeSession);
      }
      const turn = await api.sendAgentMessage(token, activeSession.session_id, trimmed);
      setLastToolRuns(turn.tool_runs ?? []);
      const refreshed = await api.getAgentSession(token, activeSession.session_id);
      onSessionChange(refreshed);
      setInput("");
      await onRefreshCart();
      const formattedError = formatAgentError(turn.error);
      if (formattedError) {
        setError(formattedError);
      }
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : "Genie is temporarily unavailable. You can still order manually via Browse Menu.",
      );
    } finally {
      setBusy(false);
    }
  }

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    void sendText(input);
  }

  async function handleApprovePending() {
    if (!session || !session.pending_confirmation_id) return;
    const snap = session.referenced_ids.pending_preview as
      | {
          confirmation_id?: string;
          cart_version?: number;
          profile_version?: number;
          total?: number;
          high_value_required?: boolean;
          first_approval_granted?: boolean;
        }
      | undefined;
    if (!snap || typeof snap.cart_version !== "number" || typeof snap.profile_version !== "number") {
      setError("Missing version snapshot on preview. Ask Genie to preview again or use Cart.");
      return;
    }
    setApproving(true);
    setError(null);
    try {
      const res = await api.approveAgentPreview(token, session.session_id, {
        confirmation_id: session.pending_confirmation_id,
        cart_version: snap.cart_version,
        profile_version: snap.profile_version,
      });
      const refreshed = await api.getAgentSession(token, session.session_id);
      onSessionChange(refreshed);
      await onRefreshCart();
      if (res.order) {
        await onOrderPlaced(res.order);
      }
    } catch (err) {
      if (err instanceof ApiError && isStaleConfirmationCode(err.code)) {
        setError(
          "This confirmation is stale because your cart or profile changed. Request a fresh quote.",
        );
      } else {
        setError(err instanceof ApiError ? err.message : "Could not approve order.");
      }
    } finally {
      setApproving(false);
    }
  }

  const pendingSnap = session?.referenced_ids?.pending_preview as
    | {
        total?: number;
        restaurant_name?: string;
        cart_version?: number;
        profile_version?: number;
        high_value_required?: boolean;
        first_approval_granted?: boolean;
      }
    | undefined;

  const visibleMessages = (session?.messages ?? []).filter(
    (m) => m.role === "user" || m.role === "assistant",
  );
  const displayToolRuns = lastToolRuns.length > 0 ? lastToolRuns : session?.tool_runs ?? [];

  return (
    <section className="card chat-card" aria-label="Twiggy Genie chat">
      <div className="chat-header">
        <div>
          <h2 style={{ margin: 0, fontSize: "1.08rem" }}>Genie Assistant</h2>
          <div className="row" style={{ marginTop: "0.2rem" }}>
            <span className="badge badge-neutral">State: {session?.state ?? "IDLE"}</span>
            <span className="badge badge-ok">{profile.diet}</span>
            <span className="muted">{profile.city}</span>
          </div>
        </div>
        <button type="button" className="btn btn-sm" onClick={() => onNewSession()} disabled={busy}>
          New chat
        </button>
      </div>

      <div className="chat-messages">
        {visibleMessages.length === 0 && (
          <div className="msg msg-assistant">
            Hi{profile.display_name ? ` ${profile.display_name}` : ""}! Tell me what you are craving
            (English or Hinglish). I search through MCP using your dietary profile and never place
            an order without your explicit approval.
          </div>
        )}

        {visibleMessages.map((m) => (
          <div
            key={m.id}
            className={`msg ${m.role === "user" ? "msg-user" : "msg-assistant"}`}
          >
            {m.content}
          </div>
        ))}

        {session?.pending_confirmation_id && pendingSnap && (
          <div className="banner banner-warn" style={{ flexDirection: "column", alignItems: "stretch" }}>
            <div className="between">
              <strong>
                Pending checkout confirmation
                {pendingSnap.restaurant_name ? ` — ${pendingSnap.restaurant_name}` : ""}
              </strong>
              {typeof pendingSnap.total === "number" && (
                <strong>{formatINR(pendingSnap.total)}</strong>
              )}
            </div>
            <span className="muted mono">
              {session.pending_confirmation_id} · cart v{pendingSnap.cart_version ?? "?"} · profile v
              {pendingSnap.profile_version ?? "?"}
            </span>
            <button
              type="button"
              className="btn btn-primary btn-sm"
              disabled={approving}
              onClick={handleApprovePending}
            >
              {approving
                ? "Processing approval…"
                : pendingSnap.high_value_required && !pendingSnap.first_approval_granted
                  ? "Step 1: Approve high-value order (> ₹2,000)"
                  : "Approve & place order"}
            </button>
          </div>
        )}

        {displayToolRuns.length > 0 && (
          <details className="tool-trace">
            <summary>Sanitized MCP tool trace ({displayToolRuns.length} calls)</summary>
            {displayToolRuns.slice(-8).map((r, idx) => (
              <div key={r.id ?? `${r.tool_name}-${idx}`} className="tool-trace-item">
                <div>
                  <strong>{r.tool_name}</strong> ·{" "}
                  <span style={{ color: r.status === "ok" ? "var(--ok)" : "var(--danger)" }}>
                    {r.status}
                  </span>
                  {r.error_code ? ` (${r.error_code})` : ""}
                  {typeof r.latency_ms === "number" ? ` · ${r.latency_ms}ms` : ""}
                </div>
              </div>
            ))}
          </details>
        )}

        {error && (
          <div className="banner banner-error" role="alert">
            <span>{error}</span>
            <button type="button" className="btn btn-sm" onClick={onGoToMenu}>
              Browse Menu
            </button>
          </div>
        )}
      </div>

      <div className="chat-prompts">
        {QUICK_PROMPTS.map((p) => (
          <button
            key={p.label}
            type="button"
            className="chip"
            disabled={busy}
            onClick={() => sendText(p.text)}
          >
            {p.label}
          </button>
        ))}
      </div>

      <form className="chat-composer" onSubmit={handleSubmit}>
        <input
          className="input"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Ask Genie in English or Hinglish…"
          disabled={busy}
          aria-label="Message Twiggy Genie"
        />
        <button type="submit" className="btn btn-primary" disabled={busy || !input.trim()}>
          {busy ? "Thinking…" : "Send"}
        </button>
      </form>
    </section>
  );
}
