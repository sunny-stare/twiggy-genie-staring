import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { api, ApiError } from "../lib/api";
import {
  formatAgentError,
  formatINR,
  isStaleConfirmationCode,
  ORDER_STEPS,
  QUICK_PROMPTS,
  statusLabel,
  TERMINAL_ORDER_STATUSES,
} from "../lib/events";
import type { OrderStreamState } from "../hooks/useOrderEventStream";
import { extractGroundedDishes, type GroundedChatDish } from "../lib/chatDishes";
import {
  buildConstraintSummary,
  formatCallCount,
  formatElapsedSeconds,
  formatEtaLabel,
  formatSpice,
  humanizeAllergen,
  humanizeDiet,
} from "../lib/format";
import { getMealGreeting, type ResolvedTheme } from "../lib/theme";
import { cancelSpeech, speakReply, type VoiceLang } from "../lib/voice";
import { VoiceControl } from "./VoiceControl";
import type {
  AgentSessionResponse,
  AgentSessionSummary,
  AgentToolRunItem,
  OrderResponse,
  ProfileResponse,
  RecommendationsResponse,
  TimeBucket,
} from "../types/api";
import { ConfirmDialog } from "./ConfirmDialog";
import { DaypartPoster } from "./DaypartPoster";
import { SafetyShield } from "./SafetyShield";
import {
  IconCheck,
  IconClock,
  IconCompass,
  IconHistory,
  IconPlus,
  IconReceipt,
  IconSend,
  IconShield,
  IconSparkles,
  IconTrash,
  IconX,
} from "./Icons";
import { MarkdownMessage } from "./MarkdownMessage";

export interface PrefillPrompt {
  id: number;
  text: string;
}

const TOOL_LOADING_LABELS: Record<string, string> = {
  search_restaurants: "checking through restaurants",
  get_menu: "reading the menu",
  add_to_cart: "updating your cart",
  view_cart: "checking your cart",
  preview_order: "preparing checkout preview",
  place_order: "placing your order",
  track_order: "checking order status",
  cancel_order: "updating cancellation",
  manage_group_order: "updating your group order",
  manage_address: "updating your delivery address",
};

function getLiveStatusText(
  activity: { tool_name: string; status: "running" | "ok" | "error" }[],
  streamingReply: string,
): string {
  if (streamingReply) return "typing";
  for (let i = activity.length - 1; i >= 0; i -= 1) {
    if (activity[i].status === "running") {
      return TOOL_LOADING_LABELS[activity[i].tool_name] ?? "working on your order";
    }
  }
  if (activity.length > 0) {
    const last = activity[activity.length - 1];
    return TOOL_LOADING_LABELS[last.tool_name] ?? "working on your order";
  }
  return "working on your order";
}

interface ChatPanelProps {
  token: string;
  profile: ProfileResponse;
  session: AgentSessionResponse | null;
  onSessionChange: (session: AgentSessionResponse) => void;
  onRefreshCart: () => Promise<void>;
  onOrderPlaced: (order: OrderResponse) => Promise<void>;
  onNewSession: () => Promise<void>;
  onGoToMenu: () => void;
  prefillPrompt?: PrefillPrompt | null;
  onPrefillConsumed?: () => void;
  compact?: boolean;
  resolvedTheme?: ResolvedTheme;
  /** G3: active / session-linked orders pushed live into the conversation via SSE. */
  trackedOrders?: OrderResponse[];
  orderStreamState?: OrderStreamState;
  onViewOrder?: (orderId: string) => void;
  /** 6-daypart IST poster & weather recommendation add-ons. */
  recommendations?: RecommendationsResponse | null;
  onSelectDaypart?: (bucket: TimeBucket) => void;
  /** E2 extension slot: voice input trigger inside composer. */
  voiceControl?: ReactNode;
  /** Current cart quantities keyed by dish_id so grounded cards stay in sync. */
  cartDishCounts?: Record<string, number>;
}

function getToolRunMessage(run: AgentToolRunItem): string | null {
  const msg = run.result?.message;
  return typeof msg === "string" && msg.trim() ? msg.trim() : null;
}

const LIVE_TOOL_LABELS: Record<string, { running: string; done: string }> = {
  search_restaurants: { running: "Searching safe menus…", done: "Menus checked" },
  get_menu: { running: "Opening restaurant menu…", done: "Menu loaded" },
  view_cart: { running: "Checking your cart…", done: "Cart checked" },
  add_to_cart: { running: "Adding safe dish…", done: "Cart updated" },
  preview_order: { running: "Building live quote…", done: "Quote ready" },
  place_order: { running: "Placing order…", done: "Order placed" },
  track_order: { running: "Checking order status…", done: "Status checked" },
  cancel_order: { running: "Cancelling order…", done: "Cancelled" },
  manage_group_order: { running: "Updating group order…", done: "Group updated" },
  manage_address: { running: "Updating address…", done: "Address updated" },
};

function getLiveToolLabel(toolName: string, status: "running" | "ok" | "error"): string {
  const entry = LIVE_TOOL_LABELS[toolName];
  if (!entry) return toolName;
  if (status === "running") return entry.running;
  if (status === "error") return `${toolName} blocked`;
  return entry.done;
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
  prefillPrompt,
  onPrefillConsumed,
  compact = false,
  resolvedTheme = "morning",
  trackedOrders = [],
  orderStreamState = "idle",
  onViewOrder,
  recommendations = null,
  onSelectDaypart,
  voiceControl,
  cartDishCounts,
}: ChatPanelProps) {
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [pendingUserText, setPendingUserText] = useState<string | null>(null);
  const [elapsedSec, setElapsedSec] = useState(0);
  const [liveAnnouncement, setLiveAnnouncement] = useState("");
  const [replyAnnouncement, setReplyAnnouncement] = useState("");
  const [approving, setApproving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [lastTurnToolRuns, setLastTurnToolRuns] = useState<AgentToolRunItem[] | null>(null);
  const [streamingReply, setStreamingReply] = useState("");
  const [liveToolActivity, setLiveToolActivity] = useState<
    {
      key: string;
      tool_name: string;
      status: "running" | "ok" | "error";
      error_code?: string | null;
      latency_ms?: number | null;
    }[]
  >([]);
  const [voiceLang, setVoiceLang] = useState<VoiceLang>("en-IN");
  const [ttsEnabled, setTtsEnabled] = useState(false);
  const [voiceListening, setVoiceListening] = useState(false);
  const [voiceNotice, setVoiceNotice] = useState<string | null>(null);
  const inputValueRef = useRef(input);
  inputValueRef.current = input;
  const voiceBaseInputRef = useRef<string | null>(null);
  const [addingDishId, setAddingDishId] = useState<string | null>(null);
  const [addedDishId, setAddedDishId] = useState<string | null>(null);
  const [dishConflict, setDishConflict] = useState<GroundedChatDish | null>(null);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [historyItems, setHistoryItems] = useState<AgentSessionSummary[]>([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [confirmDeleteSession, setConfirmDeleteSession] = useState<AgentSessionSummary | null>(
    null,
  );
  const [deletingSession, setDeletingSession] = useState(false);
  const scrollEndRef = useRef<HTMLDivElement | null>(null);
  const messagesBoxRef = useRef<HTMLDivElement | null>(null);
  const streamAbortRef = useRef<AbortController | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const lastAnnouncedBucketRef = useRef<number>(-1);
  const lastAnnouncedAssistantIdRef = useRef<string | null>(null);
  const hasHydratedMessagesRef = useRef(false);
  const lastAnnouncedOrderKeyRef = useRef<Map<string, string>>(new Map());
  const hasHydratedOrdersRef = useRef(false);
  const [orderAnnouncement, setOrderAnnouncement] = useState("");

  useEffect(() => {
    if (!busy) {
      setElapsedSec(0);
      setLiveAnnouncement("");
      lastAnnouncedBucketRef.current = -1;
      return;
    }
    const startedAt = Date.now();
    setLiveAnnouncement("Waiting for Genie response.");
    lastAnnouncedBucketRef.current = 0;

    const timer = window.setInterval(() => {
      const nextElapsed = Math.floor((Date.now() - startedAt) / 1000);
      setElapsedSec(nextElapsed);
      const bucket = Math.floor(nextElapsed / 15);
      if (bucket > lastAnnouncedBucketRef.current) {
        lastAnnouncedBucketRef.current = bucket;
        setLiveAnnouncement(`Still waiting for Genie, ${nextElapsed} seconds elapsed.`);
      }
    }, 1000);
    return () => window.clearInterval(timer);
  }, [busy]);

  useEffect(() => {
    if (prefillPrompt) {
      setInput(prefillPrompt.text);
      onPrefillConsumed?.();
      window.setTimeout(() => inputRef.current?.focus(), 40);
    }
  }, [prefillPrompt, onPrefillConsumed]);

  const visibleMessages = (session?.messages ?? []).filter(
    (m) => (m.role === "user" || m.role === "assistant") && m.content.trim().length > 0,
  );

  // Announce ONLY genuinely new assistant replies (never hydrated history on initial load).
  useEffect(() => {
    const assistantMsgs = visibleMessages.filter((m) => m.role === "assistant");
    const latest = assistantMsgs[assistantMsgs.length - 1] ?? null;
    if (!hasHydratedMessagesRef.current) {
      hasHydratedMessagesRef.current = true;
      lastAnnouncedAssistantIdRef.current = latest?.id ?? null;
      return;
    }
    if (latest && latest.id !== lastAnnouncedAssistantIdRef.current) {
      lastAnnouncedAssistantIdRef.current = latest.id;
      const plain = latest.content.replace(/[*`#]/g, "").replace(/\s+/g, " ").trim();
      setReplyAnnouncement(`Genie replied: ${plain.slice(0, 240)}`);
      if (ttsEnabled) {
        speakReply(latest.content, voiceLang);
      }
    }
  }, [visibleMessages, ttsEnabled, voiceLang]);

  // Never fall back to old session tool runs after a turn explicitly ran 0 tools.
  const isCurrentTurnTrace = lastTurnToolRuns !== null;
  const displayToolRuns = isCurrentTurnTrace
    ? lastTurnToolRuns
    : session?.tool_runs ?? [];
  const groundedDishes = extractGroundedDishes(displayToolRuns, 4);

  async function handleQuickAddDish(dish: GroundedChatDish, replaceRestaurant = false) {
    setAddingDishId(dish.dish_id);
    setError(null);
    try {
      await api.addCartItem(token, {
        dish_id: dish.dish_id,
        quantity: 1,
        replace_restaurant: replaceRestaurant,
      });
      await onRefreshCart();
      setAddedDishId(dish.dish_id);
      setDishConflict(null);
      window.setTimeout(() => {
        setAddedDishId((cur) => (cur === dish.dish_id ? null : cur));
      }, 2200);
    } catch (err) {
      if (
        err instanceof ApiError &&
        err.status === 409 &&
        err.detail &&
        typeof err.detail === "object" &&
        "restaurant_conflict" in err.detail
      ) {
        setDishConflict(dish);
      } else {
        setError(err instanceof ApiError ? err.message : "Could not add dish to cart.");
      }
    } finally {
      setAddingDishId(null);
    }
  }

  // Announce ONLY genuinely new order status transitions (never hydrated history on load).
  useEffect(() => {
    if (!hasHydratedOrdersRef.current) {
      hasHydratedOrdersRef.current = true;
      for (const ord of trackedOrders) {
        lastAnnouncedOrderKeyRef.current.set(ord.id, `${ord.status}:${ord.events.length}`);
      }
      return;
    }
    for (const ord of trackedOrders) {
      const prev = lastAnnouncedOrderKeyRef.current.get(ord.id);
      const nextKey = `${ord.status}:${ord.events.length}`;
      if (prev !== nextKey) {
        lastAnnouncedOrderKeyRef.current.set(ord.id, nextKey);
        if (prev && !prev.startsWith(`${ord.status}:`)) {
          setOrderAnnouncement(
            `Order update for ${ord.restaurant_name}: ${statusLabel(ord.status)}.`,
          );
        }
      }
    }
  }, [trackedOrders]);

  const trackedEventsCount = trackedOrders.reduce((sum, o) => sum + o.events.length, 0);

  useEffect(() => {
    const box = messagesBoxRef.current;
    if (box) {
      const distFromBottom = box.scrollHeight - box.scrollTop - box.clientHeight;
      if (distFromBottom > 140 && visibleMessages.length > 1) {
        return;
      }
    }
    scrollEndRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [
    visibleMessages.length,
    busy,
    pendingUserText,
    session?.pending_confirmation_id,
    trackedOrders.length,
    trackedEventsCount,
    streamingReply.length,
    liveToolActivity.length,
  ]);

  function handleStopTurn() {
    cancelSpeech();
    if (streamAbortRef.current && !streamAbortRef.current.signal.aborted) {
      streamAbortRef.current.abort();
    }
  }

  async function sendText(text: string, fromComposer = false) {
    const trimmed = text.trim();
    if (!trimmed || busy) return;
    cancelSpeech();
    const abortCtrl = new AbortController();
    streamAbortRef.current = abortCtrl;
    setError(null);
    setBusy(true);
    setPendingUserText(trimmed);
    setLastTurnToolRuns(null);
    setStreamingReply("");
    setLiveToolActivity([]);
    if (fromComposer) {
      setInput("");
    }
    try {
      let activeSession = session;
      if (!activeSession) {
        activeSession = await api.createAgentSession(token);
        onSessionChange(activeSession);
      }
      let turn;
      try {
        turn = await api.streamAgentMessage(
          token,
          activeSession.session_id,
          trimmed,
          {
            onToolCallStarted: ({ tool_name }) => {
              setLiveToolActivity((prev) => [
                ...prev,
                { key: `${tool_name}-${prev.length}-${Date.now()}`, tool_name, status: "running" },
              ]);
            },
            onToolCallCompleted: (run) => {
              setLiveToolActivity((prev) => {
                const idx = prev.findIndex(
                  (item) => item.status === "running" && item.tool_name === run.tool_name,
                );
                const nextStatus: "ok" | "error" = run.status === "ok" ? "ok" : "error";
                if (idx === -1) {
                  return [
                    ...prev,
                    {
                      key: run.id ?? `${run.tool_name}-${prev.length}`,
                      tool_name: run.tool_name,
                      status: nextStatus,
                      error_code: run.error_code,
                      latency_ms: run.latency_ms,
                    },
                  ];
                }
                const copy = [...prev];
                copy[idx] = {
                  ...copy[idx],
                  status: nextStatus,
                  error_code: run.error_code,
                  latency_ms: run.latency_ms,
                };
                return copy;
              });
            },
            onReplyDelta: (delta) => {
              setStreamingReply((prev) => prev + delta);
            },
            onReplyReset: () => {
              setStreamingReply("");
            },
          },
          abortCtrl.signal,
        );
      } catch (streamErr) {
        if (abortCtrl.signal.aborted) {
          throw streamErr;
        }
        if (
          streamErr instanceof ApiError &&
          (streamErr.status === 404 || streamErr.status === 405)
        ) {
          turn = await api.sendAgentMessage(token, activeSession.session_id, trimmed);
        } else {
          throw streamErr;
        }
      }
      setLastTurnToolRuns(turn.tool_runs ?? []);
      setStreamingReply("");
      setLiveToolActivity([]);
      const refreshed = await api.getAgentSession(token, activeSession.session_id);
      onSessionChange(refreshed);
      await onRefreshCart();
      const formattedError = formatAgentError(turn.error);
      if (formattedError) {
        setError(formattedError);
      }
    } catch (err) {
      if (abortCtrl.signal.aborted) {
        setInput(trimmed);
        return;
      }
      if (fromComposer) {
        setInput(trimmed);
      }
      setError(
        err instanceof ApiError
          ? err.message
          : "Genie is temporarily unavailable. You can still order manually via Menu.",
      );
    } finally {
      streamAbortRef.current = null;
      setPendingUserText(null);
      setStreamingReply("");
      setLiveToolActivity([]);
      setBusy(false);
    }
  }

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    void sendText(input, true);
  }

  async function toggleHistory() {
    if (historyOpen) {
      setHistoryOpen(false);
      return;
    }
    setHistoryOpen(true);
    setHistoryLoading(true);
    try {
      const list = await api.listAgentSessions(token, 20);
      setHistoryItems(list);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load chat history.");
    } finally {
      setHistoryLoading(false);
    }
  }

  async function switchSession(targetId: string) {
    setError(null);
    setHistoryOpen(false);
    if (session?.session_id === targetId) return;
    try {
      cancelSpeech();
      const loaded = await api.getAgentSession(token, targetId);
      hasHydratedMessagesRef.current = false;
      setLastTurnToolRuns(null);
      setStreamingReply("");
      setLiveToolActivity([]);
      onSessionChange(loaded);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not open conversation.");
    }
  }

  async function handleDeleteSession() {
    if (!confirmDeleteSession) return;
    const victim = confirmDeleteSession;
    setDeletingSession(true);
    try {
      await api.deleteAgentSession(token, victim.session_id);
      setHistoryItems((prev) => prev.filter((item) => item.session_id !== victim.session_id));
      setConfirmDeleteSession(null);
      if (session?.session_id === victim.session_id) {
        await handleNewChat();
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not delete conversation.");
    } finally {
      setDeletingSession(false);
    }
  }

  async function handleNewChat() {
    setError(null);
    setInput("");
    setPendingUserText(null);
    setLastTurnToolRuns(null);
    setStreamingReply("");
    setLiveToolActivity([]);
    setReplyAnnouncement("");
    setVoiceNotice(null);
    cancelSpeech();
    lastAnnouncedAssistantIdRef.current = null;
    await onNewSession();
    if (historyOpen) {
      setHistoryLoading(true);
      try {
        const list = await api.listAgentSessions(token, 20);
        setHistoryItems(list);
      } catch {
        // ignore transient refresh failure
      } finally {
        setHistoryLoading(false);
      }
    }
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
    if (
      !snap ||
      typeof snap.cart_version !== "number" ||
      typeof snap.profile_version !== "number"
    ) {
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
        try {
          const refreshed = await api.getAgentSession(token, session.session_id);
          onSessionChange(refreshed);
        } catch {
          // keep stale message
        }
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
        items?: {
          dish_id?: string;
          name: string;
          quantity: number;
          line_total?: number;
        }[];
        high_value_required?: boolean;
        high_value_approved?: boolean;
        first_approval_granted?: boolean;
      }
    | undefined;

  const constraintSummary = buildConstraintSummary({
    diet: profile.diet,
    allergens: profile.allergens,
    budget: profile.budget,
    city: profile.city,
  });

  const activeStateLabel = busy ? "Sending turn…" : session?.state ?? "READY";
  const needsHighValueStep1 = Boolean(
    pendingSnap?.high_value_required &&
      !pendingSnap?.high_value_approved &&
      !pendingSnap?.first_approval_granted,
  );

  return (
    <section
      className={`card chat-card ${compact ? "chat-card-compact" : ""}`}
      aria-label="Twiggy Genie chat"
    >
      <div className="chat-header">
        <div className="chat-header-info">
          <div className="row" style={{ gap: "0.45rem" }}>
            <IconSparkles size={17} className="text-accent" />
            <h2 className="chat-title">{compact ? "Ask Genie" : "Genie Assistant"}</h2>
            <span className={`badge ${busy ? "badge-accent" : "badge-neutral"}`}>
              {busy ? "Working" : activeStateLabel}
            </span>
          </div>
          {!compact && (
            <p className="muted chat-subtitle">
              Real MCP tools · {humanizeDiet(profile.diet)} policy active · explicit approval required
            </p>
          )}
        </div>
        <div className="row" style={{ gap: "0.35rem" }}>
          <button
            type="button"
            className={`btn btn-sm${historyOpen ? " btn-primary" : ""}`}
            onClick={() => void toggleHistory()}
            disabled={busy}
            aria-expanded={historyOpen}
            aria-label="Chat history"
          >
            <IconHistory size={14} />
            History
          </button>
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => void handleNewChat()}
            disabled={busy}
          >
            <IconPlus size={14} />
            New chat
          </button>
        </div>
      </div>

      {historyOpen && (
        <div className="chat-history-drawer" role="region" aria-label="Past conversations">
          <div className="between" style={{ marginBottom: "0.35rem" }}>
            <strong style={{ fontSize: "0.82rem" }}>Recent conversations</strong>
            <button
              type="button"
              className="icon-btn icon-btn-ghost"
              style={{ height: 24, padding: "0 0.25rem" }}
              aria-label="Close chat history"
              onClick={() => setHistoryOpen(false)}
            >
              <IconX size={13} />
            </button>
          </div>
          {historyLoading ? (
            <p className="muted" style={{ margin: 0, fontSize: "0.8rem" }}>
              Loading history…
            </p>
          ) : historyItems.length === 0 ? (
            <p className="muted" style={{ margin: 0, fontSize: "0.8rem" }}>
              No saved conversations yet.
            </p>
          ) : (
            <div className="chat-history-list">
              {historyItems.map((item) => {
                const isActive = item.session_id === session?.session_id;
                return (
                  <div
                    key={item.session_id}
                    className={`chat-history-item${isActive ? " active" : ""}`}
                  >
                    <button
                      type="button"
                      className="chat-history-pick"
                      onClick={() => void switchSession(item.session_id)}
                    >
                      <span className="chat-history-title">{item.title}</span>
                      <span className="chat-history-meta">
                        <span className="badge badge-neutral">{item.state}</span>
                        <span>
                          {item.turn_count} {item.turn_count === 1 ? "turn" : "turns"}
                        </span>
                        {item.has_order && <span className="badge badge-ok">Ordered</span>}
                      </span>
                    </button>
                    <button
                      type="button"
                      className="icon-btn icon-btn-ghost"
                      style={{ height: 28, width: 28, padding: 0 }}
                      aria-label={`Delete conversation ${item.title}`}
                      onClick={() => setConfirmDeleteSession(item)}
                    >
                      <IconTrash size={13} />
                    </button>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* Throttled screen-reader announcement (start + every 15s, never every second) */}
      <span className="sr-only" role="status" aria-live="polite">
        {liveAnnouncement}
      </span>
      <span className="sr-only" role="status" aria-live="polite" aria-atomic="true">
        {replyAnnouncement}
      </span>
      <span className="sr-only" role="status" aria-live="polite" aria-atomic="true">
        {orderAnnouncement}
      </span>

      <SafetyShield
        profile={profile}
        session={session}
        toolRuns={session?.tool_runs ?? displayToolRuns}
      />

      <div ref={messagesBoxRef} className="chat-messages">
        {visibleMessages.length === 0 && !pendingUserText && (
          <div className="chat-welcome">
            <div className="chat-welcome-icon">
              <IconSparkles size={20} />
            </div>
            <h3>
              {getMealGreeting(resolvedTheme)}
              {profile.display_name ? `, ${profile.display_name}` : ""} — what sounds good?
            </h3>
            <p className="muted">
              Ask in English or Hinglish. Genie queries real restaurant menus through MCP using your{" "}
              <strong>{constraintSummary}</strong> policy and never places an order without your
              approval.
            </p>
            <div className="row" style={{ justifyContent: "center" }}>
              <button type="button" className="btn btn-sm" onClick={onGoToMenu}>
                <IconCompass size={14} />
                Browse safe menu
              </button>
            </div>
            {recommendations && onSelectDaypart && !compact && (
              <div className="chat-poster-slot">
                <DaypartPoster
                  data={recommendations}
                  onSelectBucket={onSelectDaypart}
                  onAskGenie={(prompt) => void sendText(prompt, false)}
                  compact
                />
              </div>
            )}
          </div>
        )}

        {visibleMessages.map((m) => (
          <div
            key={m.id}
            className={`msg ${m.role === "user" ? "msg-user" : "msg-assistant"}`}
          >
            {m.role === "assistant" ? (
              <MarkdownMessage text={m.content} />
            ) : (
              m.content
            )}
          </div>
        ))}

        {pendingUserText && (
          <div className="msg msg-user msg-pending">{pendingUserText}</div>
        )}

        {busy && (
          <div className="chat-busy-bubble">
            <div className="chat-busy-top">
              <span className="typing-dots" aria-hidden="true">
                <span />
                <span />
                <span />
              </span>
              <strong>{getLiveStatusText(liveToolActivity, streamingReply)}</strong>
              <span className="busy-timer tabular" aria-hidden="true">
                <IconClock size={13} />
                {formatElapsedSeconds(elapsedSec)}
              </span>
            </div>
            {liveToolActivity.length > 0 && (
              <div className="guardrail-chips" aria-label="Live tool activity">
                {liveToolActivity.map((item) => (
                  <span
                    key={item.key}
                    className={`guardrail-chip ${item.status === "running" ? "running" : item.status}`}
                  >
                    {item.status === "running" ? (
                      <span className="busy-dot busy-dot-sm" aria-hidden="true" />
                    ) : item.status === "ok" ? (
                      <IconCheck size={12} />
                    ) : (
                      <IconX size={12} />
                    )}
                    <span title={item.tool_name}>
                      {getLiveToolLabel(item.tool_name, item.status)}
                    </span>
                    <span className="mono guardrail-raw">{item.tool_name}</span>
                    {item.error_code ? (
                      <span className="guardrail-code">{item.error_code}</span>
                    ) : null}
                    {typeof item.latency_ms === "number" ? (
                      <span className="guardrail-latency tabular">
                        {Math.round(item.latency_ms)}ms
                      </span>
                    ) : null}
                  </span>
                ))}
              </div>
            )}
            <div className="chat-busy-policy">
              <IconShield size={13} />
              <span>Active policy: {constraintSummary}</span>
            </div>
          </div>
        )}

        {busy && streamingReply && (
          <div className="msg msg-assistant msg-streaming" aria-label="Streaming reply">
            <MarkdownMessage text={streamingReply} />
          </div>
        )}

        {!busy && session?.pending_confirmation_id && pendingSnap && (
          <div className="approval-card" role="region" aria-label="Pending checkout approval">
            <div className="between">
              <div className="row" style={{ gap: "0.4rem" }}>
                <IconShield size={16} className="text-warn" />
                <strong>
                  Pending approval
                  {pendingSnap.restaurant_name ? ` · ${pendingSnap.restaurant_name}` : ""}
                </strong>
              </div>
              {typeof pendingSnap.total === "number" && (
                <strong className="tabular approval-total">
                  {formatINR(pendingSnap.total)}
                </strong>
              )}
            </div>
            {pendingSnap.items && pendingSnap.items.length > 0 && (
              <ul className="approval-items" aria-label="Preview items">
                {pendingSnap.items.map((it, idx) => (
                  <li key={it.dish_id || `${it.name}-${idx}`} className="approval-item-row">
                    <span>
                      <strong>{it.quantity} × {it.name}</strong>
                    </span>
                    {typeof it.line_total === "number" && (
                      <span className="tabular muted">{formatINR(it.line_total)}</span>
                    )}
                  </li>
                ))}
              </ul>
            )}
            <div className="row" style={{ gap: "0.35rem" }}>
              <span className="badge badge-neutral mono">
                Cart v{pendingSnap.cart_version ?? "?"}
              </span>
              <span className="badge badge-neutral mono">
                Profile v{pendingSnap.profile_version ?? "?"}
              </span>
              <span className="muted mono">{session.pending_confirmation_id}</span>
            </div>
            {pendingSnap.high_value_required && (
              <div className="hv-gate">
                <div
                  className={`hv-step ${
                    pendingSnap.high_value_approved || pendingSnap.first_approval_granted
                      ? "done"
                      : "active"
                  }`}
                >
                  <span className="hv-step-num">
                    {pendingSnap.high_value_approved || pendingSnap.first_approval_granted ? (
                      <IconCheck size={12} />
                    ) : (
                      "1"
                    )}
                  </span>
                  <span>Approve high-value total (&gt; ₹2,000)</span>
                </div>
                <div
                  className={`hv-step ${
                    pendingSnap.high_value_approved || pendingSnap.first_approval_granted
                      ? "active"
                      : ""
                  }`}
                >
                  <span className="hv-step-num">2</span>
                  <span>Confirm &amp; place order</span>
                </div>
              </div>
            )}
            <div className="row" style={{ gap: "0.45rem" }}>
              <button
                type="button"
                className="btn btn-primary btn-sm"
                disabled={approving || busy}
                onClick={handleApprovePending}
              >
                {approving
                  ? "Processing approval…"
                  : needsHighValueStep1
                    ? "Step 1: Approve high-value order (> ₹2,000)"
                    : "Approve & place order"}
              </button>
              <button
                type="button"
                className="btn btn-sm"
                disabled={approving || busy}
                onClick={() => void sendText("cancel", false)}
              >
                Cancel preview
              </button>
            </div>
          </div>
        )}

        {!busy && displayToolRuns.length > 0 && (
          <div className="guardrail-strip" aria-label="Real backend MCP tool activity">
            <div className="guardrail-strip-head">
              <span className="guardrail-label">
                <IconShield size={13} />
                {isCurrentTurnTrace ? "Backend MCP trace · this turn" : "Recent session MCP trace"}{" "}
                · {formatCallCount(displayToolRuns.length)}
              </span>
            </div>
            <div className="guardrail-chips">
              {displayToolRuns.slice(-8).map((r, idx) => {
                const ok = r.status === "ok";
                const msg = getToolRunMessage(r);
                return (
                  <span
                    key={r.id ?? `${r.tool_name}-${idx}`}
                    className={`guardrail-chip ${ok ? "ok" : "error"}`}
                    title={msg ?? r.error_code ?? undefined}
                  >
                    {ok ? <IconCheck size={12} /> : <IconX size={12} />}
                    <span className="mono">{r.tool_name}</span>
                    {r.error_code ? <span className="guardrail-code">{r.error_code}</span> : null}
                    {typeof r.latency_ms === "number" ? (
                      <span className="guardrail-latency tabular">
                        {Math.round(r.latency_ms)}ms
                      </span>
                    ) : null}
                  </span>
                );
              })}
            </div>
            <details className="tool-trace">
              <summary>Inspect raw call summary ({formatCallCount(displayToolRuns.length)})</summary>
              {displayToolRuns.slice(-10).map((r, idx) => {
                const msg = getToolRunMessage(r);
                const modelMeta = [r.provider, r.model].filter(Boolean).join(" / ");
                return (
                  <div key={r.id ?? `${r.tool_name}-detail-${idx}`} className="tool-trace-item">
                    <div>
                      <strong>{r.tool_name}</strong> ·{" "}
                      <span style={{ color: r.status === "ok" ? "var(--ok)" : "var(--danger)" }}>
                        {r.status}
                      </span>
                      {r.error_code ? ` (${r.error_code})` : ""}
                      {typeof r.latency_ms === "number" ? ` · ${r.latency_ms.toFixed(1)}ms` : ""}
                      {typeof r.turn_index === "number" ? ` · turn ${r.turn_index}` : ""}
                    </div>
                    {modelMeta && <div className="muted tool-trace-meta">{modelMeta}</div>}
                    {msg && r.status !== "ok" && (
                      <div className="tool-trace-msg">{msg}</div>
                    )}
                  </div>
                );
              })}
            </details>
          </div>
        )}

        {!busy && groundedDishes.length > 0 && (
          <div className="chat-dish-tray" aria-label="Verified dishes from live menu">
            <div className="chat-dish-tray-head">
              <IconCheck size={12} />
              <span>Verified from live safe menu</span>
            </div>
            <div className="chat-dish-grid">
              {groundedDishes.map((dish) => {
                const isAdded = addedDishId === dish.dish_id;
                const inCartQty = cartDishCounts?.[dish.dish_id] ?? 0;
                return (
                  <article key={dish.dish_id} className="chat-dish-card">
                    <div className="between" style={{ gap: "0.4rem", alignItems: "flex-start" }}>
                      <strong className="chat-dish-name">{dish.name}</strong>
                      <span className="tabular chat-dish-price">{formatINR(dish.price)}</span>
                    </div>
                    <div className="chat-dish-sub">
                      <span>{dish.restaurant_name}</span>
                      {dish.eta_minutes !== null && (
                        <span>· {formatEtaLabel(dish.eta_minutes)}</span>
                      )}
                      {inCartQty > 0 && (
                        <span className="badge badge-ok tabular">In cart ×{inCartQty}</span>
                      )}
                    </div>
                    <div className="chat-dish-tags">
                      <span className="badge badge-neutral">{formatSpice(dish.spice_level)}</span>
                      {dish.source === "over_budget" && (
                        <span className="badge badge-warn">Above budget</span>
                      )}
                      {dish.source === "safe_alternative" && (
                        <span className="badge badge-accent">Safe alt</span>
                      )}
                      {dish.allergens.length > 0 ? (
                        <span className="badge badge-warn">
                          {dish.allergens.map(humanizeAllergen).join(", ")}
                        </span>
                      ) : (
                        <span className="badge badge-ok">No allergens listed</span>
                      )}
                    </div>
                    <div className="chat-dish-actions">
                      <button
                        type="button"
                        className={`btn btn-sm ${isAdded ? "btn-ok" : "btn-primary"}`}
                        disabled={addingDishId === dish.dish_id}
                        onClick={() => void handleQuickAddDish(dish)}
                      >
                        {isAdded ? (
                          <>
                            <IconCheck size={12} />
                            Added
                          </>
                        ) : addingDishId === dish.dish_id ? (
                          "Adding…"
                        ) : (
                          <>
                            <IconPlus size={12} />
                            {inCartQty > 0 ? "+1 more" : "Add"}
                          </>
                        )}
                      </button>
                      <button
                        type="button"
                        className="btn btn-ghost btn-sm"
                        disabled={busy}
                        onClick={() =>
                          void sendText(
                            `Tell me more about ${dish.name} from ${dish.restaurant_name} and preview if it fits my budget.`,
                            false,
                          )
                        }
                      >
                        Ask
                      </button>
                    </div>
                  </article>
                );
              })}
            </div>
          </div>
        )}

        {trackedOrders.map((ord) => {
          const isTerminal = TERMINAL_ORDER_STATUSES.has(ord.status);
          const pillState = isTerminal ? "done" : orderStreamState;
          const pillLabel = isTerminal
            ? statusLabel(ord.status)
            : orderStreamState === "live"
              ? "Live"
              : orderStreamState === "reconnecting"
                ? "Reconnecting…"
                : statusLabel(ord.status);
          const stepIndex = ORDER_STEPS.indexOf(ord.status);
          const recentEvents = ord.events.slice(-3);

          return (
            <div
              key={ord.id}
              className={`chat-order-card${ord.status === "CANCELLED" ? " cancelled" : ""}`}
              role="region"
              aria-label={`Live order update for ${ord.restaurant_name}`}
            >
              <div className="between">
                <div className="row" style={{ gap: "0.4rem", minWidth: 0 }}>
                  <IconReceipt size={15} className="text-accent" />
                  <strong className="chat-order-title">{ord.restaurant_name}</strong>
                  <span className="muted mono chat-order-id">{ord.id}</span>
                </div>
                <span className={`stream-pill ${pillState}`}>
                  <span className="stream-dot" aria-hidden="true" />
                  {pillLabel}
                </span>
              </div>

              {ord.status !== "CANCELLED" && (
                <div className="chat-order-steps" aria-label={`Status: ${statusLabel(ord.status)}`}>
                  {ORDER_STEPS.map((step, idx) => (
                    <span
                      key={step}
                      className={`chat-order-step${idx < stepIndex ? " done" : idx === stepIndex ? " active" : ""}`}
                    >
                      {statusLabel(step)}
                    </span>
                  ))}
                </div>
              )}

              {recentEvents.length > 0 && (
                <ul className="chat-order-events" aria-label="Order event updates">
                  {recentEvents.map((ev) => (
                    <li key={`${ord.id}-${ev.seq}`} className="chat-order-event">
                      <span className="badge badge-neutral">{statusLabel(ev.status)}</span>
                      <span className="chat-order-event-msg">{ev.message}</span>
                    </li>
                  ))}
                </ul>
              )}

              <div className="between">
                <span className="tabular muted chat-order-meta">
                  {ord.payment_status === "DUE" && ord.balance_due != null
                    ? `${formatINR(ord.balance_due)} due on delivery`
                    : formatINR(ord.total)} · ETA ~{ord.eta_minutes} min
                </span>
                {onViewOrder && (
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => onViewOrder(ord.id)}
                  >
                    View details
                  </button>
                )}
              </div>
            </div>
          );
        })}

        {error && (
          <div className="banner banner-error" role="alert">
            <span>{error}</span>
            <button type="button" className="btn btn-sm" onClick={onGoToMenu}>
              Browse Menu
            </button>
          </div>
        )}

        <div ref={scrollEndRef} />
      </div>

      <div className="chat-prompts">
        {QUICK_PROMPTS.map((p) => (
          <button
            key={p.label}
            type="button"
            className="chip"
            disabled={busy}
            onClick={() => void sendText(p.text, false)}
          >
            {p.label}
          </button>
        ))}
        {recommendations && (
          <button
            type="button"
            className="chip chip-addon"
            disabled={busy}
            onClick={() =>
              void sendText(
                `Suggest safe ${recommendations.time_bucket.replace("_", " ")} dishes within my policy`,
                false,
              )
            }
          >
            {recommendations.time_bucket.replace("_", " ")} picks
          </button>
        )}
        {recommendations?.weather?.available && (
          <button
            type="button"
            className="chip chip-addon"
            disabled={busy}
            onClick={() =>
              void sendText(
                `It is ${recommendations.weather!.label} in ${recommendations.weather!.city}. Suggest safe weather-matched food.`,
                false,
              )
            }
          >
            {recommendations.weather.label} picks
          </button>
        )}
      </div>

      {(voiceListening || voiceNotice) && (
        <div
          className={`voice-notice${voiceListening ? " listening" : ""}`}
          role="status"
          aria-live="polite"
        >
          {voiceListening
            ? `Listening (${voiceLang === "en-IN" ? "EN-IN" : "HI-IN"}) — transcript stays editable; press Send when ready.`
            : voiceNotice}
        </div>
      )}

      <form className="chat-composer" onSubmit={handleSubmit}>
        {voiceControl ?? (
          <VoiceControl
            lang={voiceLang}
            onLangChange={setVoiceLang}
            ttsEnabled={ttsEnabled}
            onToggleTts={() => setTtsEnabled((v) => !v)}
            onTranscript={(text) => {
              const base = voiceBaseInputRef.current ?? "";
              const trimmed = text.trim();
              setInput(base ? (trimmed ? `${base} ${trimmed}` : base) : trimmed);
              inputRef.current?.focus();
            }}
            onListeningChange={(active) => {
              if (active) {
                voiceBaseInputRef.current = inputValueRef.current.trim();
              } else {
                voiceBaseInputRef.current = null;
              }
              setVoiceListening(active);
            }}
            onVoiceError={setVoiceNotice}
            disabled={busy}
          />
        )}
        <input
          ref={inputRef}
          className="input"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Ask Genie in English or Hinglish…"
          disabled={busy}
          aria-label="Message Twiggy Genie"
        />
        <button
          type={busy ? "button" : "submit"}
          className={`btn ${busy ? "btn-stop" : "btn-primary"} composer-send-btn`}
          disabled={!busy && !input.trim()}
          onClick={busy ? handleStopTurn : undefined}
          aria-label={busy ? "Stop response" : "Send message"}
        >
          {busy ? <IconX size={15} /> : <IconSend size={15} />}
          <span className="composer-send-label">{busy ? "Stop" : "Send"}</span>
        </button>
      </form>

      {dishConflict && (
        <ConfirmDialog
          title="Replace current cart?"
          description={`Your cart has items from another restaurant. Replace it with ${dishConflict.name} from ${dishConflict.restaurant_name}?`}
          confirmLabel="Replace & add"
          busy={addingDishId === dishConflict.dish_id}
          onConfirm={() => handleQuickAddDish(dishConflict, true)}
          onCancel={() => setDishConflict(null)}
        />
      )}

      {confirmDeleteSession && (
        <ConfirmDialog
          title="Delete conversation?"
          description={`Remove "${confirmDeleteSession.title}" from your chat history? Your orders are never affected.`}
          confirmLabel="Delete"
          danger
          busy={deletingSession}
          onConfirm={handleDeleteSession}
          onCancel={() => setConfirmDeleteSession(null)}
        />
      )}
    </section>
  );
}
