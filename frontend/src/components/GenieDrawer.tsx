import type { OrderStreamState } from "../hooks/useOrderEventStream";
import { useDialogFocus } from "../hooks/useDialogFocus";
import type { AgentSessionResponse, OrderResponse, ProfileResponse } from "../types/api";
import type { ResolvedTheme } from "../lib/theme";
import { ChatPanel, type PrefillPrompt } from "./ChatPanel";
import { IconSparkles, IconX } from "./Icons";

interface GenieDrawerProps {
  token: string;
  profile: ProfileResponse;
  session: AgentSessionResponse | null;
  prefillPrompt: PrefillPrompt | null;
  onPrefillConsumed: () => void;
  onSessionChange: (session: AgentSessionResponse) => void;
  onRefreshCart: () => Promise<void>;
  onOrderPlaced: (order: OrderResponse) => Promise<void>;
  onNewSession: () => Promise<void>;
  onGoToMenu: () => void;
  onClose: () => void;
  resolvedTheme?: ResolvedTheme;
  trackedOrders?: OrderResponse[];
  orderStreamState?: OrderStreamState;
  onViewOrder?: (orderId: string) => void;
  cartDishCounts?: Record<string, number>;
}

export function GenieDrawer({
  token,
  profile,
  session,
  prefillPrompt,
  onPrefillConsumed,
  onSessionChange,
  onRefreshCart,
  onOrderPlaced,
  onNewSession,
  onGoToMenu,
  onClose,
  resolvedTheme,
  trackedOrders,
  orderStreamState,
  onViewOrder,
  cartDishCounts,
}: GenieDrawerProps) {
  const drawerRef = useDialogFocus<HTMLDivElement>({
    onEscape: onClose,
  });

  return (
    <div
      className="drawer-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="Ask Twiggy Genie"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div ref={drawerRef} className="drawer-sheet drawer-sheet-genie">
        <div className="drawer-header">
          <div className="row" style={{ gap: "0.45rem" }}>
            <IconSparkles size={17} className="text-accent" />
            <h2>Twiggy Genie</h2>
          </div>
          <button
            type="button"
            className="icon-btn icon-btn-ghost"
            onClick={onClose}
            aria-label="Close Genie drawer"
          >
            <IconX size={18} />
          </button>
        </div>
        <div className="drawer-body drawer-body-chat">
          <ChatPanel
            token={token}
            profile={profile}
            session={session}
            onSessionChange={onSessionChange}
            onRefreshCart={onRefreshCart}
            onOrderPlaced={async (order) => {
              onClose();
              await onOrderPlaced(order);
            }}
            onNewSession={onNewSession}
            onGoToMenu={() => {
              onClose();
              onGoToMenu();
            }}
            prefillPrompt={prefillPrompt}
            onPrefillConsumed={onPrefillConsumed}
            resolvedTheme={resolvedTheme}
            trackedOrders={trackedOrders}
            orderStreamState={orderStreamState}
            onViewOrder={
              onViewOrder
                ? (orderId) => {
                    onClose();
                    onViewOrder(orderId);
                  }
                : undefined
            }
            compact
            cartDishCounts={cartDishCounts}
          />
        </div>
      </div>
    </div>
  );
}
