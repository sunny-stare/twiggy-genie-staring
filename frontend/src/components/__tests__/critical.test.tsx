import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as apiModule from "../../lib/api";
import { api, ApiError } from "../../lib/api";
import { summarizeCartChange } from "../../lib/format";
import App from "../../App";
import type {
  AgentSessionResponse,
  CartResponse,
  OrderResponse,
  PreviewOrderResponse,
  ProfileResponse,
} from "../../types/api";
import { AuthPanel } from "../AuthPanel";
import { CartDrawer } from "../CartDrawer";
import { ChatPanel } from "../ChatPanel";
import { DaypartPoster } from "../DaypartPoster";
import { GroupOrderPanel } from "../GroupOrderPanel";
import { PaymentPage } from "../PaymentPage";
import { OrdersPanel } from "../OrdersPanel";
import { ProfileModal } from "../ProfileModal";
import { QuoteModal } from "../QuoteModal";
import { RecommendationsCard } from "../RecommendationsCard";
import { ThemeToggle } from "../ThemeToggle";

const BASE_PROFILE: ProfileResponse = {
  user_id: "usr_1",
  email: "eval@example.com",
  display_name: "Eval User",
  diet: "veg",
  allergens: ["peanut"],
  city: "Bengaluru",
  budget: 500,
  version: 1,
};

const BASE_ORDER: OrderResponse = {
  id: "ord_123",
  confirmation_id: "conf_123",
  cart_id: "cart_1",
  cart_version: 2,
  profile_version: 1,
  restaurant_id: "R085",
  restaurant_name: "Sweet Corner 85",
  address_summary: "Bengaluru",
  effective_diet: "veg",
  effective_allergens: ["peanut"],
  subtotal: 2001,
  total: 2001,
  eta_minutes: 22,
  is_eta_estimated: true,
  status: "PLACED",
  version: 1,
  can_cancel: true,
  next_transition_at: null,
  cancelled_at: null,
  delivered_at: null,
  cancellation_reason: null,
  high_value_approved: true,
  placed_at: "2026-12-25T10:00:00Z",
  items: [
    {
      id: "oi_1",
      dish_id: "D1",
      dish_name: "Masala Dosa",
      veg_type: "veg",
      jain_friendly: false,
      spice_level: 2,
      quantity: 1,
      unit_price: 2001,
      line_total: 2001,
      prep_minutes: 15,
    },
  ],
  events: [
    {
      id: "ev_1",
      seq: 1,
      event_type: "status",
      status: "PLACED",
      message: "Order placed",
      created_at: "2026-12-25T10:00:00Z",
    },
  ],
};

function makePendingSession(overrides: {
  total: number;
  highValueRequired: boolean;
  highValueApproved?: boolean;
  firstApprovalGranted?: boolean;
  secondApprovalChallenge?: string;
  state?: string;
}): AgentSessionResponse {
  return {
    session_id: "ags_test",
    state: overrides.state ?? (overrides.highValueRequired ? "HIGH_VALUE_PENDING" : "PREVIEW_PENDING"),
    turn_count: 1,
    pending_confirmation_id: "conf_hv1",
    active_restrictions: { diet: "veg", allergens: ["peanut"], budget: 5000, city: "Bengaluru" },
    referenced_ids: {
      pending_preview: {
        confirmation_id: "conf_hv1",
        restaurant_name: "Sweet Corner 85",
        total: overrides.total,
        cart_version: 2,
        profile_version: 1,
        high_value_required: overrides.highValueRequired,
        high_value_approved: overrides.highValueApproved ?? false,
        first_approval_granted: overrides.firstApprovalGranted ?? false,
        second_approval_challenge: overrides.secondApprovalChallenge,
      },
    },
    messages: [
      { id: "m1", turn_index: 1, role: "user", content: "Preview my order" },
      { id: "m2", turn_index: 1, role: "assistant", content: "Here is your **preview**." },
    ],
    tool_runs: [
      {
        id: "tr1",
        turn_index: 1,
        tool_name: "preview_order",
        arguments: {},
        status: "ok",
        latency_ms: 120.5,
      },
    ],
  };
}

function makePreview(overrides: Partial<PreviewOrderResponse> = {}): PreviewOrderResponse {
  return {
    confirmation_id: "conf_q1",
    cart_id: "cart_1",
    cart_version: 2,
    profile_version: 1,
    restaurant_id: "R085",
    restaurant_name: "Sweet Corner 85",
    address_summary: "Bengaluru",
    effective_diet: "veg",
    effective_allergens: ["peanut"],
    items: [
      {
        dish_id: "D1",
        name: "Medu Vada",
        veg_type: "veg",
        jain_friendly: false,
        spice_level: 1,
        quantity: 1,
        unit_price: 2000,
        line_total: 2000,
        prep_minutes: 15,
      },
    ],
    subtotal: 2000,
    total: 2000,
    eta_minutes: 22,
    is_eta_estimated: true,
    high_value_required: false,
    high_value_approved: false,
    approval_url: null,
    status: "pending",
    expires_at: "2026-12-25T10:05:00Z",
    ...overrides,
  };
}

function makeCart(overrides: Partial<CartResponse> = {}): CartResponse {
  return {
    id: "cart_1",
    restaurant_id: "R085",
    restaurant_name: "Sweet Corner 85",
    status: "active",
    version: 2,
    items: [
      {
        id: "ci_1",
        dish_id: "D1",
        restaurant_id: "R085",
        name: "Medu Vada",
        veg_type: "veg",
        jain_friendly: false,
        spice_level: 1,
        quantity: 1,
        unit_price: 341,
        line_total: 341,
        prep_minutes: 15,
        allergens: [],
        allergens_known: true,
        eligible: true,
        metadata_warning: null,
      },
    ],
    item_count: 1,
    subtotal: 341,
    eta_minutes: 22,
    is_eta_estimated: true,
    constraints: {
      effective_diet: "veg",
      effective_allergens: ["peanut"],
      active_budget: 500,
      active_budget_strict: false,
      profile_budget: 500,
    },
    warnings: [],
    ...overrides,
  };
}

beforeEach(() => {
  vi.restoreAllMocks();
});

describe("ChatPanel — inline high-value gate (E1-G01)", () => {
  it("renders single-step approval at exact ₹2,000 boundary (no hv-gate stepper)", async () => {
    const user = userEvent.setup();
    const session = makePendingSession({ total: 2000, highValueRequired: false });
    const onOrderPlaced = vi.fn().mockResolvedValue(undefined);
    const onSessionChange = vi.fn();
    const onRefreshCart = vi.fn().mockResolvedValue(undefined);

    vi.spyOn(api, "approveAgentPreview").mockResolvedValue({
      session_id: "ags_test",
      state: "ORDER_PLACED",
      requires_second_approval: false,
      order: { ...BASE_ORDER, total: 2000, subtotal: 2000 },
      events: [],
    });
    vi.spyOn(api, "getAgentSession").mockResolvedValue({
      ...session,
      state: "ORDER_PLACED",
      pending_confirmation_id: null,
    });

    render(
      <ChatPanel
        token="tok"
        profile={BASE_PROFILE}
        session={session}
        onSessionChange={onSessionChange}
        onRefreshCart={onRefreshCart}
        onOrderPlaced={onOrderPlaced}
        onNewSession={vi.fn().mockResolvedValue(undefined)}
        onGoToMenu={vi.fn()}
      />,
    );

    expect(screen.queryByText(/Approve high-value total/i)).not.toBeInTheDocument();
    const btn = screen.getByRole("button", { name: "Approve & place order" });
    await user.click(btn);

    await waitFor(() => expect(api.approveAgentPreview).toHaveBeenCalledTimes(1));
    expect(api.approveAgentPreview).toHaveBeenCalledWith("tok", "ags_test", {
      confirmation_id: "conf_hv1",
      cart_version: 2,
      profile_version: 1,
    });
    expect(onOrderPlaced).toHaveBeenCalledTimes(1);
  });

  it("retries a lost first approval response before sending the second approval challenge", async () => {
    const user = userEvent.setup();
    const step1Session = makePendingSession({
      total: 2001,
      highValueRequired: true,
      firstApprovalGranted: false,
    });
    const step2Session = makePendingSession({
      total: 2001,
      highValueRequired: true,
      firstApprovalGranted: true,
      secondApprovalChallenge: "server-issued-challenge",
    });

    const onOrderPlaced = vi.fn().mockResolvedValue(undefined);
    const onSessionChange = vi.fn();
    const approveSpy = vi
      .spyOn(api, "approveAgentPreview")
      .mockRejectedValueOnce(new Error("Response lost"))
      .mockResolvedValueOnce({
        session_id: "ags_test",
        state: "HIGH_VALUE_PENDING",
        requires_second_approval: true,
        confirmation_id: "conf_hv1",
        events: [],
      })
      .mockResolvedValueOnce({
        session_id: "ags_test",
        state: "ORDER_PLACED",
        requires_second_approval: false,
        order: BASE_ORDER,
        events: [],
      });
    vi.spyOn(api, "getAgentSession")
      .mockResolvedValueOnce(step2Session)
      .mockResolvedValueOnce({
        ...step2Session,
        state: "ORDER_PLACED",
        pending_confirmation_id: null,
      });

    const { rerender } = render(
      <ChatPanel
        token="tok"
        profile={BASE_PROFILE}
        session={step1Session}
        onSessionChange={onSessionChange}
        onRefreshCart={vi.fn().mockResolvedValue(undefined)}
        onOrderPlaced={onOrderPlaced}
        onNewSession={vi.fn().mockResolvedValue(undefined)}
        onGoToMenu={vi.fn()}
      />,
    );

    expect(screen.getByText(/Approve high-value total/i)).toBeInTheDocument();
    const firstButton = { name: "Step 1: Approve high-value order (> ₹2,000)" };
    const firstApproval = { confirmation_id: "conf_hv1", cart_version: 2, profile_version: 1 };
    await user.click(screen.getByRole("button", firstButton));
    await screen.findByText("Could not approve order.");
    expect(onOrderPlaced).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", firstButton));
    await waitFor(() => expect(onSessionChange).toHaveBeenCalledWith(step2Session));
    expect(approveSpy).toHaveBeenNthCalledWith(1, "tok", "ags_test", firstApproval);
    expect(approveSpy).toHaveBeenNthCalledWith(2, "tok", "ags_test", firstApproval);
    expect(onOrderPlaced).not.toHaveBeenCalled();

    // Parent updates session prop after Step 1 refresh
    rerender(
      <ChatPanel
        token="tok"
        profile={BASE_PROFILE}
        session={step2Session}
        onSessionChange={onSessionChange}
        onRefreshCart={vi.fn().mockResolvedValue(undefined)}
        onOrderPlaced={onOrderPlaced}
        onNewSession={vi.fn().mockResolvedValue(undefined)}
        onGoToMenu={vi.fn()}
      />,
    );

    await user.click(screen.getByRole("button", { name: "Approve & place order" }));
    await waitFor(() => expect(onOrderPlaced).toHaveBeenCalledTimes(1));
    expect(approveSpy).toHaveBeenNthCalledWith(3, "tok", "ags_test", {
      ...firstApproval,
      second_approval_challenge: "server-issued-challenge",
    });
  });

  it("shows Step 1 for a legacy approval snapshot without a challenge", () => {
    const session = makePendingSession({
      total: 2500,
      highValueRequired: true,
      highValueApproved: true,
      firstApprovalGranted: false,
    });
    render(
      <ChatPanel
        token="tok"
        profile={BASE_PROFILE}
        session={session}
        onSessionChange={vi.fn()}
        onRefreshCart={vi.fn().mockResolvedValue(undefined)}
        onOrderPlaced={vi.fn().mockResolvedValue(undefined)}
        onNewSession={vi.fn().mockResolvedValue(undefined)}
        onGoToMenu={vi.fn()}
      />,
    );
    expect(
      screen.getByRole("button", { name: "Step 1: Approve high-value order (> ₹2,000)" }),
    ).toBeInTheDocument();
  });

  it("shows stale recovery message on CONFIRMATION_CONSUMED and never places order", async () => {
    const user = userEvent.setup();
    const session = makePendingSession({ total: 2000, highValueRequired: false });
    const onOrderPlaced = vi.fn().mockResolvedValue(undefined);
    vi.spyOn(api, "approveAgentPreview").mockRejectedValue(
      new ApiError(409, "Already used", "CONFIRMATION_CONSUMED"),
    );

    render(
      <ChatPanel
        token="tok"
        profile={BASE_PROFILE}
        session={session}
        onSessionChange={vi.fn()}
        onRefreshCart={vi.fn().mockResolvedValue(undefined)}
        onOrderPlaced={onOrderPlaced}
        onNewSession={vi.fn().mockResolvedValue(undefined)}
        onGoToMenu={vi.fn()}
      />,
    );

    await user.click(screen.getByRole("button", { name: "Approve & place order" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/confirmation is stale/i);
    expect(onOrderPlaced).not.toHaveBeenCalled();
  });

  it("shows optimistic user bubble immediately, clears stale trace on 0-tool turn, and resets on New chat", async () => {
    const user = userEvent.setup();
    const initial = makePendingSession({ total: 500, highValueRequired: false });
    initial.pending_confirmation_id = null;

    let resolveTurn!: (value: Awaited<ReturnType<typeof api.streamAgentMessage>>) => void;
    vi.spyOn(api, "streamAgentMessage").mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveTurn = resolve;
        }),
    );
    vi.spyOn(api, "getAgentSession").mockResolvedValue({
      ...initial,
      messages: [
        ...initial.messages,
        { id: "m3", turn_index: 2, role: "user", content: "Hello Genie" },
        { id: "m4", turn_index: 2, role: "assistant", content: "Hi! How can I help?" },
      ],
    });
    const onNewSession = vi.fn().mockResolvedValue(undefined);

    render(
      <ChatPanel
        token="tok"
        profile={BASE_PROFILE}
        session={initial}
        onSessionChange={vi.fn()}
        onRefreshCart={vi.fn().mockResolvedValue(undefined)}
        onOrderPlaced={vi.fn().mockResolvedValue(undefined)}
        onNewSession={onNewSession}
        onGoToMenu={vi.fn()}
      />,
    );

    expect(screen.queryByText(/Recent session MCP trace/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Backend MCP trace/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Real MCP tools/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Inspect raw call summary/i)).not.toBeInTheDocument();
    const input = screen.getByLabelText("Message Twiggy Genie");
    await user.type(input, "Hello Genie");
    await user.click(screen.getByRole("button", { name: "Send message" }));

    expect(input).toHaveValue("");
    expect(screen.getByText("Hello Genie")).toBeInTheDocument();
    expect(screen.getByText("working on your order")).toBeInTheDocument();

    resolveTurn({
      session_id: "ags_test",
      turn_index: 2,
      state: "BROWSING",
      reply: "Hi! How can I help?",
      pending_confirmation_id: null,
      active_restrictions: {},
      referenced_ids: {},
      tool_runs: [],
      events: [],
      terminated_reason: "completed",
      error: null,
    });

    await waitFor(() =>
      expect(screen.queryByText("working on your order")).not.toBeInTheDocument(),
    );
    expect(screen.queryByText(/MCP trace/i)).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "New chat" }));
    expect(onNewSession).toHaveBeenCalledTimes(1);
  });
});

describe("QuoteModal — boundary, stepper, stale recovery, and Escape", () => {
  it("handles ₹2,001 two-step approval, prevents premature placeOrder, and closes on Escape", async () => {
    const user = userEvent.setup();
    const onPreviewUpdated = vi.fn();
    const onOrderPlaced = vi.fn().mockResolvedValue(undefined);
    const onClose = vi.fn();
    const approveSpy = vi
      .spyOn(api, "approveHighValue")
      .mockResolvedValue(
        makePreview({
          total: 2001,
          subtotal: 2001,
          high_value_required: true,
          high_value_approved: true,
        }),
      );
    const placeSpy = vi.spyOn(api, "placeOrder").mockResolvedValue(BASE_ORDER);

    const { rerender } = render(
      <QuoteModal
        token="tok"
        preview={makePreview({
          total: 2001,
          subtotal: 2001,
          high_value_required: true,
          high_value_approved: false,
        })}
        onClose={onClose}
        onRefreshQuote={vi.fn().mockResolvedValue(undefined)}
        onOrderPlaced={onOrderPlaced}
        onPreviewUpdated={onPreviewUpdated}
        onPayNow={vi.fn()}
      />,
    );

    await user.click(screen.getByRole("button", { name: /Step 1: Approve/i }));
    await waitFor(() => expect(approveSpy).toHaveBeenCalledTimes(1));
    expect(placeSpy).not.toHaveBeenCalled();

    rerender(
      <QuoteModal
        token="tok"
        preview={makePreview({
          total: 2001,
          subtotal: 2001,
          high_value_required: true,
          high_value_approved: true,
        })}
        onClose={onClose}
        onRefreshQuote={vi.fn().mockResolvedValue(undefined)}
        onOrderPlaced={onOrderPlaced}
        onPreviewUpdated={onPreviewUpdated}
        onPayNow={vi.fn()}
      />,
    );

    await user.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalledTimes(1);

    await user.click(screen.getByRole("radio", { name: "Pay on Delivery" }));
    await user.click(screen.getByRole("button", { name: /Confirm & place/i }));
    await waitFor(() => expect(placeSpy).toHaveBeenCalledTimes(1));
    expect(onOrderPlaced).toHaveBeenCalledTimes(1);
  });

  it("locks confirm CTA on stale confirmation error and exposes refresh quote", async () => {
    const user = userEvent.setup();
    const onRefreshQuote = vi.fn().mockResolvedValue(undefined);
    vi.spyOn(api, "placeOrder").mockRejectedValue(
      new ApiError(409, "Consumed", "CONFIRMATION_CONSUMED"),
    );

    render(
      <QuoteModal
        token="tok"
        preview={makePreview()}
        onClose={vi.fn()}
        onRefreshQuote={onRefreshQuote}
        onOrderPlaced={vi.fn().mockResolvedValue(undefined)}
        onPreviewUpdated={vi.fn()}
        onPayNow={vi.fn()}
      />,
    );

    await user.click(screen.getByRole("radio", { name: "Pay on Delivery" }));
    await user.click(screen.getByRole("button", { name: /Confirm & place/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/Quote expired or cart changed/i);
    await user.click(screen.getByRole("button", { name: "Refresh quote from latest cart" }));
    expect(onRefreshQuote).toHaveBeenCalledTimes(1);
  });
});

describe("Shared simulated payment", () => {
  it("requires a cart payment choice and opens the payment page without placing a POD order", async () => {
    const user = userEvent.setup();
    const onPayNow = vi.fn();
    const quote = makePreview();
    const placeOrder = vi.spyOn(api, "placeOrder");
    render(<QuoteModal token="tok" preview={quote} onClose={vi.fn()}
      onRefreshQuote={vi.fn()} onOrderPlaced={vi.fn()} onPreviewUpdated={vi.fn()}
      onPayNow={onPayNow} />);
    expect(screen.getByRole("button", { name: /Confirm & place/i })).toBeDisabled();
    await user.click(screen.getByRole("radio", { name: "Pay Now" }));
    await user.click(screen.getByRole("button", { name: "Continue to payment" }));
    expect(onPayNow).toHaveBeenCalledWith(quote);
    expect(placeOrder).not.toHaveBeenCalled();
  });

  it("confirms an eligible POD order and displays its simulated transaction", async () => {
    const user = userEvent.setup();
    const order: OrderResponse = { ...BASE_ORDER, payment_status: "DUE",
      balance_due: BASE_ORDER.total, can_pay_now: true };
    const paid: OrderResponse = { ...order, payment_status: "PAID",
      payment_method: "SIMULATED_ONLINE", balance_due: 0, can_pay_now: false };
    const confirm = vi.spyOn(api, "confirmPayment").mockResolvedValue({
      id: "txn_sample", mode: "SIMULATED", source: "POD", currency: "INR",
      amount: BASE_ORDER.total, status: "SUCCEEDED", created_at: BASE_ORDER.placed_at,
      reversed_at: null, order: paid,
    });
    const onViewOrder = vi.fn();
    render(<PaymentPage token="tok" target={{ kind: "POD", order }}
      onBack={vi.fn()} onViewOrder={onViewOrder} />);
    await user.click(screen.getByRole("button", { name: /Confirm payment/i }));
    expect(confirm).toHaveBeenCalledWith("tok", { source: "POD", order_id: order.id });
    expect(await screen.findByText("txn_sample")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Confirm payment/i })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "View order" }));
    expect(onViewOrder).toHaveBeenCalledWith(paid);
  });

  it("preserves controlled QuoteModal payment method and shows Finalized/Payment labels in OrdersPanel", async () => {
    const quote = makePreview();
    render(
      <QuoteModal
        token="tok"
        preview={quote}
        paymentMethod="ONLINE"
        onPaymentMethodChange={vi.fn()}
        onClose={vi.fn()}
        onRefreshQuote={vi.fn()}
        onOrderPlaced={vi.fn()}
        onPreviewUpdated={vi.fn()}
        onPayNow={vi.fn()}
      />,
    );
    expect(screen.getByRole("radio", { name: "Pay Now" })).toBeChecked();
    expect(screen.getByRole("button", { name: "Continue to payment" })).toBeEnabled();

    const cancelledPaid: OrderResponse = {
      ...BASE_ORDER,
      status: "CANCELLED",
      payment_method: "SIMULATED_ONLINE",
      payment_status: "REVERSED",
      balance_due: 0,
      can_pay_now: false,
      can_cancel: false,
      events: [
        ...BASE_ORDER.events,
        {
          id: "oe_pay_2",
          seq: 2,
          event_type: "PAYMENT",
          status: "PLACED",
          message: "Simulated payment completed.",
          created_at: BASE_ORDER.placed_at,
        },
        {
          id: "oe_cancel_3",
          seq: 3,
          event_type: "CANCELLED",
          status: "CANCELLED",
          message: "Order cancelled: Cancelled by user",
          created_at: BASE_ORDER.placed_at,
        },
      ],
    };
    render(
      <OrdersPanel
        token="tok"
        orders={[cancelledPaid]}
        selectedOrderId={cancelledPaid.id}
        onSelectOrder={vi.fn()}
        onOrderUpdated={vi.fn()}
        onRefreshOrders={vi.fn().mockResolvedValue(undefined)}
        onReorderDish={vi.fn().mockResolvedValue(undefined)}
        onGoToGenie={vi.fn()}
        onGoToMenu={vi.fn()}
        streamState="live"
      />,
    );
    expect(screen.getByRole("status")).toHaveTextContent("Finalized");
    expect(screen.getByText("#2 · Payment")).toBeInTheDocument();
  });

  it("closing payment page for accepted POD order does not cancel it and reopens from Orders tab", async () => {
    const user = userEvent.setup();
    localStorage.setItem("twiggy_genie_token", "tok_test");
    const acceptedPod: OrderResponse = {
      ...BASE_ORDER,
      status: "ACCEPTED",
      payment_method: "PAY_ON_DELIVERY",
      payment_status: "DUE",
      balance_due: BASE_ORDER.total,
      can_pay_now: true,
      can_cancel: true,
      cancel_expires_at: new Date(Date.now() + 90_000).toISOString(),
      events: [
        ...BASE_ORDER.events,
        {
          id: "ev_acc_2",
          seq: 2,
          event_type: "status",
          status: "ACCEPTED",
          message: "Restaurant accepted order",
          created_at: new Date().toISOString(),
        },
      ],
    };
    vi.spyOn(api, "getProfile").mockResolvedValue(BASE_PROFILE);
    vi.spyOn(api, "getCart").mockResolvedValue(
      makeCart({ version: 1, items: [], item_count: 0, subtotal: 0, total: 0 }),
    );
    vi.spyOn(api, "listOrders").mockResolvedValue([acceptedPod]);
    vi.spyOn(api, "getRecommendations").mockResolvedValue(null as never);
    vi.spyOn(apiModule, "streamOrderEvents").mockImplementation(
      (_token, _orderId, _lastSeq, _handlers, signal) =>
        new Promise((resolve) => {
          signal.addEventListener("abort", () => resolve());
        }),
    );
    const cancelOrder = vi.spyOn(api, "cancelOrder");
    const confirmPayment = vi.spyOn(api, "confirmPayment");

    const { unmount } = render(<App />);
    try {
      await waitFor(() => expect(api.listOrders).toHaveBeenCalledTimes(1));
      const ordersTabs = screen.getAllByRole("button", { name: /Orders/i });
      await user.click(ordersTabs[0]);

      const payNowBtn = await screen.findByRole("button", { name: "Pay Now" });
      await user.click(payNowBtn);
      expect(await screen.findByRole("heading", { name: "Payment" })).toBeInTheDocument();

      await user.click(screen.getByRole("button", { name: "Back" }));
      expect(cancelOrder).not.toHaveBeenCalled();
      expect(confirmPayment).not.toHaveBeenCalled();
      expect(await screen.findByRole("button", { name: "Pay Now" })).toBeInTheDocument();
      expect(screen.getByRole("button", { name: /Cancel order ·/i })).toBeInTheDocument();

      // Reopen from Orders tab
      await user.click(screen.getByRole("button", { name: "Pay Now" }));
      expect(await screen.findByRole("heading", { name: "Payment" })).toBeInTheDocument();
      expect(screen.getByRole("button", { name: /Confirm payment/i })).toBeInTheDocument();
      expect(cancelOrder).not.toHaveBeenCalled();
    } finally {
      localStorage.removeItem("twiggy_genie_token");
      unmount();
    }
  });

  it("closing payment page for Pay Now returns to checkout quote modal with Pay Now still selected", async () => {
    const user = userEvent.setup();
    localStorage.setItem("twiggy_genie_token", "tok_test");
    const cartWithItem = makeCart({
      version: 2,
      subtotal: 200,
      total: 200,
      items: [
        {
          id: "ci_1",
          dish_id: "D1",
          restaurant_id: "R085",
          name: "Masala Dosa",
          veg_type: "veg",
          jain_friendly: false,
          spice_level: 1,
          quantity: 1,
          unit_price: 200,
          line_total: 200,
          prep_minutes: 15,
          allergens: [],
          allergens_known: true,
          eligible: true,
          metadata_warning: null,
        },
      ],
    });
    const quote = makePreview({ cart_version: 2, subtotal: 200, total: 200 });

    vi.spyOn(api, "getProfile").mockResolvedValue(BASE_PROFILE);
    vi.spyOn(api, "getCart").mockResolvedValue(cartWithItem);
    vi.spyOn(api, "listOrders").mockResolvedValue([]);
    vi.spyOn(api, "getRecommendations").mockResolvedValue(null as never);
    vi.spyOn(api, "previewOrder").mockResolvedValue(quote);
    const placeOrder = vi.spyOn(api, "placeOrder");
    const cancelOrder = vi.spyOn(api, "cancelOrder");
    const confirmPayment = vi.spyOn(api, "confirmPayment");

    const { unmount } = render(<App />);
    try {
      await waitFor(() => expect(api.getCart).toHaveBeenCalledTimes(1));
      const reviewBtn = await screen.findByRole("button", { name: "Review checkout quote" });
      await user.click(reviewBtn);

      expect(await screen.findByRole("heading", { name: "Review order quote" })).toBeInTheDocument();
      await user.click(screen.getByRole("radio", { name: "Pay Now" }));
      await user.click(screen.getByRole("button", { name: "Continue to payment" }));
      expect(await screen.findByRole("heading", { name: "Payment" })).toBeInTheDocument();

      await user.click(screen.getByRole("button", { name: "Back" }));
      expect(await screen.findByRole("heading", { name: "Review order quote" })).toBeInTheDocument();
      expect(screen.getByRole("radio", { name: "Pay Now" })).toBeChecked();
      expect(screen.getByRole("button", { name: "Continue to payment" })).toBeEnabled();
      expect(placeOrder).not.toHaveBeenCalled();
      expect(cancelOrder).not.toHaveBeenCalled();
      expect(confirmPayment).not.toHaveBeenCalled();
    } finally {
      localStorage.removeItem("twiggy_genie_token");
      unmount();
    }
  });
});

describe("OrdersPanel — 2-minute post-acceptance cancel countdown", () => {
  it("shows live M:SS countdown on ACCEPTED order, updates dialog, and hides cancel when expired", async () => {
    vi.useFakeTimers();
    const baseNow = new Date("2026-12-27T13:00:00Z").getTime();
    vi.setSystemTime(baseNow);
    const onRefreshOrders = vi.fn().mockResolvedValue(undefined);
    const acceptedOrder: OrderResponse = {
      ...BASE_ORDER,
      status: "ACCEPTED",
      can_cancel: true,
      cancel_expires_at: new Date(baseNow + 3_000).toISOString(),
    };

    try {
      render(
        <OrdersPanel
          token="tok"
          orders={[acceptedOrder]}
          selectedOrderId={acceptedOrder.id}
          onSelectOrder={vi.fn()}
          onOrderUpdated={vi.fn()}
          onRefreshOrders={onRefreshOrders}
          onReorderDish={vi.fn().mockResolvedValue(undefined)}
          onGoToGenie={vi.fn()}
          onGoToMenu={vi.fn()}
          streamState="live"
        />,
      );

      expect(screen.getByRole("button", { name: "Cancel order · 0:03" })).toBeInTheDocument();
      expect(screen.getByText(/Cancel window:/i)).toHaveTextContent("0:03");

      act(() => {
        vi.advanceTimersByTime(1_000);
      });
      expect(screen.getByRole("button", { name: "Cancel order · 0:02" })).toBeInTheDocument();

      act(() => {
        vi.advanceTimersByTime(2_000);
      });
      expect(screen.queryByRole("button", { name: /Cancel order/i })).not.toBeInTheDocument();
      expect(screen.getByText("The 2-minute cancellation window has expired.")).toBeInTheDocument();
      expect(onRefreshOrders).toHaveBeenCalledTimes(1);
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("CartDrawer — error codes, over-budget, and swap filter", () => {
  it("shows exact spending-limit 409 message instead of concurrent-tab conflict copy", async () => {
    const user = userEvent.setup();
    const onRefreshCart = vi.fn().mockResolvedValue(undefined);
    vi.spyOn(api, "updateCartItem").mockRejectedValue(
      new ApiError(
        409,
        "Projected cart total ₹682 exceeds authorized limit (<= ₹500)",
        "SPENDING_LIMIT_EXCEEDED",
      ),
    );

    render(
      <CartDrawer
        token="tok"
        cart={makeCart()}
        busy={false}
        onRefreshCart={onRefreshCart}
        onCartUpdated={vi.fn()}
        onOpenPreview={vi.fn().mockResolvedValue(undefined)}
      />,
    );

    await user.click(screen.getByRole("button", { name: "Increase quantity of Medu Vada" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/exceeds authorized limit/i);
    expect(screen.queryByText(/another tab/i)).not.toBeInTheDocument();
    expect(onRefreshCart).not.toHaveBeenCalled();
  });

  it("auto-syncs only on CART_VERSION_CONFLICT and blocks over-budget checkout", async () => {
    const user = userEvent.setup();
    const onRefreshCart = vi.fn().mockResolvedValue(undefined);
    vi.spyOn(api, "updateCartItem").mockRejectedValue(
      new ApiError(409, "Version mismatch", "CART_VERSION_CONFLICT"),
    );

    render(
      <CartDrawer
        token="tok"
        cart={makeCart({ subtotal: 650 })}
        busy={false}
        onRefreshCart={onRefreshCart}
        onCartUpdated={vi.fn()}
        onOpenPreview={vi.fn().mockResolvedValue(undefined)}
        onEditProfile={vi.fn()}
      />,
    );

    expect(screen.getByRole("button", { name: /Remove ₹150 to checkout/i })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Increase quantity of Medu Vada" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/changed in another tab/i);
    expect(onRefreshCart).toHaveBeenCalledTimes(1);
  });
});

describe("ThemeToggle — auto active state and switching", () => {
  it("highlights resolved pill in auto mode and switches/returns to auto cleanly", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(<ThemeToggle mode="auto" resolved="night" onChange={onChange} />);

    const nightBtn = screen.getByRole("button", { name: /Night violet dark theme/i });
    expect(nightBtn).toHaveAttribute("aria-pressed", "true");
    expect(nightBtn).toHaveClass("active");

    await user.click(screen.getByRole("button", { name: /Morning lavender theme/i }));
    expect(onChange).toHaveBeenCalledWith("morning");
  });

  it("cycles cleanly in compact mobile mode", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(<ThemeToggle mode="night" resolved="night" onChange={onChange} compact />);

    await user.click(screen.getByRole("button", { name: /Theme: Night/i }));
    expect(onChange).toHaveBeenCalledWith("auto");
  });
});

describe("OrdersPanel — cancel ConfirmDialog & single banner", () => {
  it("opens ConfirmDialog, cancels cleanly, and renders single cancel banner", async () => {
    const user = userEvent.setup();
    const onOrderUpdated = vi.fn();
    vi.spyOn(api, "cancelOrder").mockResolvedValue({
      ...BASE_ORDER,
      status: "CANCELLED",
      version: 2,
      can_cancel: false,
      cancellation_reason: "Cancelled by user",
      events: [
        ...BASE_ORDER.events,
        {
          id: "ev_2",
          seq: 2,
          event_type: "status",
          status: "CANCELLED",
          message: "Cancelled by user",
          created_at: "2026-12-25T10:01:00Z",
        },
      ],
    });

    const deliveredOrder: OrderResponse = {
      ...BASE_ORDER, status: "DELIVERED", can_cancel: true, payment_method: "PAY_ON_DELIVERY",
    };
    render(
      <OrdersPanel
        token="tok"
        orders={[deliveredOrder]}
        selectedOrderId={deliveredOrder.id}
        onSelectOrder={vi.fn()}
        onOrderUpdated={onOrderUpdated}
        onRefreshOrders={vi.fn().mockResolvedValue(undefined)}
        onReorderDish={vi.fn().mockResolvedValue(undefined)}
        onGoToGenie={vi.fn()}
        onGoToMenu={vi.fn()}
      />,
    );

    expect(screen.queryByText("Pay on Delivery")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Cancel order" }));
    expect(screen.getByRole("dialog", { name: "Cancel this order?" })).toBeInTheDocument();

    const confirmBtns = screen.getAllByRole("button", { name: "Cancel order" });
    await user.click(confirmBtns[confirmBtns.length - 1]);
    await waitFor(() => expect(api.cancelOrder).toHaveBeenCalledTimes(1));
    expect(screen.queryByText("Order cancelled.")).not.toBeInTheDocument();
  });

  it("shows the frozen delivery balance for a tracked personal POD order", () => {
    const order: OrderResponse = {
      ...BASE_ORDER,
      payment_method: "PAY_ON_DELIVERY",
      payment_status: "DUE",
      balance_due: BASE_ORDER.total,
      can_pay_now: true,
    };
    render(
      <OrdersPanel
        token="tok"
        orders={[order]}
        selectedOrderId={order.id}
        onSelectOrder={vi.fn()}
        onOrderUpdated={vi.fn()}
        onRefreshOrders={vi.fn().mockResolvedValue(undefined)}
        onReorderDish={vi.fn().mockResolvedValue(undefined)}
        onGoToGenie={vi.fn()}
        onGoToMenu={vi.fn()}
        streamState="done"
      />,
    );
    expect(screen.getByText("₹2,001 due on delivery")).toBeInTheDocument();
  });

  it("renders Genie and Menu CTAs when orders list is empty", () => {
    render(
      <OrdersPanel
        token="tok"
        orders={[]}
        selectedOrderId={null}
        onSelectOrder={vi.fn()}
        onOrderUpdated={vi.fn()}
        onRefreshOrders={vi.fn().mockResolvedValue(undefined)}
        onReorderDish={vi.fn().mockResolvedValue(undefined)}
        onGoToGenie={vi.fn()}
        onGoToMenu={vi.fn()}
      />,
    );
    expect(screen.getByRole("button", { name: "Order with Genie" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Browse Menu" })).toBeInTheDocument();
  });

  it("registers synchronous abort callback and stops SSE cleanly without error banner", async () => {
    const abortHolder: { fn: (() => void) | null } = { fn: null };
    let capturedSignal: AbortSignal | undefined;

    vi.spyOn(api, "getOrder").mockResolvedValue(BASE_ORDER);
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((_input, init) => {
      capturedSignal = init?.signal as AbortSignal | undefined;
      return new Promise(() => {
        // hold stream open until aborted
      });
    });

    render(
      <OrdersPanel
        token="tok"
        orders={[BASE_ORDER]}
        selectedOrderId={BASE_ORDER.id}
        onSelectOrder={vi.fn()}
        onOrderUpdated={vi.fn()}
        onRefreshOrders={vi.fn().mockResolvedValue(undefined)}
        onReorderDish={vi.fn().mockResolvedValue(undefined)}
        onGoToGenie={vi.fn()}
        onGoToMenu={vi.fn()}
        onRegisterStreamAbort={(fn) => {
          abortHolder.fn = fn;
        }}
      />,
    );

    await waitFor(() => expect(abortHolder.fn).toBeTypeOf("function"));
    expect(fetchSpy).toHaveBeenCalledTimes(1);
    expect(capturedSignal?.aborted).toBe(false);

    abortHolder.fn?.();
    expect(capturedSignal?.aborted).toBe(true);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    fetchSpy.mockRestore();
  });
});

describe("ChatPanel — cancel preview & live reply announcements", () => {
  it("cancels pending preview via Cancel preview button without calling approveAgentPreview", async () => {
    const user = userEvent.setup();
    const session = makePendingSession({ total: 2001, highValueRequired: true });
    const approveSpy = vi.spyOn(api, "approveAgentPreview");
    const onOrderPlaced = vi.fn().mockResolvedValue(undefined);
    const sendSpy = vi.spyOn(api, "streamAgentMessage").mockResolvedValue({
      session_id: "ags_test",
      turn_index: 2,
      state: "CART_ACTIVE",
      reply: "Cancelled pending preview conf_hv1.",
      pending_confirmation_id: null,
      active_restrictions: {},
      referenced_ids: {},
      tool_runs: [],
      events: [],
      terminated_reason: "consent_declined",
      error: null,
    });
    vi.spyOn(api, "getAgentSession").mockResolvedValue({
      ...session,
      state: "CART_ACTIVE",
      pending_confirmation_id: null,
      referenced_ids: {},
      messages: [
        ...session.messages,
        { id: "m3", turn_index: 2, role: "user", content: "cancel" },
        { id: "m4", turn_index: 2, role: "assistant", content: "Cancelled pending preview conf_hv1." },
      ],
    });

    render(
      <ChatPanel
        token="tok"
        profile={BASE_PROFILE}
        session={session}
        onSessionChange={vi.fn()}
        onRefreshCart={vi.fn().mockResolvedValue(undefined)}
        onOrderPlaced={onOrderPlaced}
        onNewSession={vi.fn().mockResolvedValue(undefined)}
        onGoToMenu={vi.fn()}
      />,
    );

    await user.click(screen.getByRole("button", { name: "Cancel preview" }));
    await waitFor(() =>
      expect(sendSpy).toHaveBeenCalledWith(
        "tok",
        "ags_test",
        "cancel",
        expect.any(Object),
        expect.any(AbortSignal),
      ),
    );
    expect(approveSpy).not.toHaveBeenCalled();
    expect(onOrderPlaced).not.toHaveBeenCalled();
  });

  it("announces new assistant replies via aria-live without announcing initial history", async () => {
    const initial = makePendingSession({ total: 500, highValueRequired: false });
    initial.pending_confirmation_id = null;

    const { rerender } = render(
      <ChatPanel
        token="tok"
        profile={BASE_PROFILE}
        session={initial}
        onSessionChange={vi.fn()}
        onRefreshCart={vi.fn().mockResolvedValue(undefined)}
        onOrderPlaced={vi.fn().mockResolvedValue(undefined)}
        onNewSession={vi.fn().mockResolvedValue(undefined)}
        onGoToMenu={vi.fn()}
      />,
    );

    const statusesBefore = screen.getAllByRole("status").map((el) => el.textContent);
    expect(statusesBefore.join(" ")).not.toContain("Here is your preview.");

    rerender(
      <ChatPanel
        token="tok"
        profile={BASE_PROFILE}
        session={{
          ...initial,
          messages: [
            ...initial.messages,
            { id: "m9", turn_index: 2, role: "assistant", content: "Added **Idli** to cart." },
          ],
        }}
        onSessionChange={vi.fn()}
        onRefreshCart={vi.fn().mockResolvedValue(undefined)}
        onOrderPlaced={vi.fn().mockResolvedValue(undefined)}
        onNewSession={vi.fn().mockResolvedValue(undefined)}
        onGoToMenu={vi.fn()}
      />,
    );

    await waitFor(() => {
      const text = screen.getAllByRole("status").map((el) => el.textContent).join(" ");
      expect(text).toContain("Genie replied: Added Idli to cart.");
    });
  });
});

describe("Modal focus management", () => {
  it("moves focus inside QuoteModal on open and restores trigger focus on close", async () => {
    const user = userEvent.setup();
    const trigger = document.createElement("button");
    trigger.textContent = "Open quote";
    document.body.appendChild(trigger);
    trigger.focus();
    expect(document.activeElement).toBe(trigger);

    const { unmount } = render(
      <QuoteModal
        token="tok"
        preview={makePreview()}
        onClose={vi.fn()}
        onRefreshQuote={vi.fn().mockResolvedValue(undefined)}
        onOrderPlaced={vi.fn().mockResolvedValue(undefined)}
        onPreviewUpdated={vi.fn()}
        onPayNow={vi.fn()}
      />,
    );

    expect(screen.getByRole("button", { name: "Close quote modal" })).toHaveFocus();
    await user.tab();
    expect(screen.getByRole("radio", { name: "Pay Now" })).toHaveFocus();

    unmount();
    expect(document.activeElement).toBe(trigger);
    trigger.remove();
  });
});

describe("G3 live order tracking inside ChatPanel", () => {
  it("renders live order card, pushes status transition announcement, and opens order details", async () => {
    const user = userEvent.setup();
    const onViewOrder = vi.fn();
    const emptySession: AgentSessionResponse = {
      session_id: "ags_g3",
      state: "ORDER_PLACED",
      turn_count: 1,
      pending_confirmation_id: null,
      active_restrictions: {},
      referenced_ids: { last_order_id: BASE_ORDER.id },
      messages: [],
      tool_runs: [],
    };

    const { rerender } = render(
      <ChatPanel
        token="tok"
        profile={BASE_PROFILE}
        session={emptySession}
        onSessionChange={vi.fn()}
        onRefreshCart={vi.fn().mockResolvedValue(undefined)}
        onOrderPlaced={vi.fn().mockResolvedValue(undefined)}
        onNewSession={vi.fn().mockResolvedValue(undefined)}
        onGoToMenu={vi.fn()}
        trackedOrders={[BASE_ORDER]}
        orderStreamState="live"
        onViewOrder={onViewOrder}
      />,
    );

    expect(
      screen.getByRole("region", { name: "Live order update for Sweet Corner 85" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Live")).toBeInTheDocument();
    expect(screen.getByText("Order placed")).toBeInTheDocument();

    const acceptedOrder: OrderResponse = {
      ...BASE_ORDER,
      status: "ACCEPTED",
      version: 2,
      events: [
        ...BASE_ORDER.events,
        {
          id: "ev_2",
          seq: 2,
          event_type: "status",
          status: "ACCEPTED",
          message: "Restaurant accepted your order",
          created_at: "2026-12-25T10:00:20Z",
        },
      ],
    };

    rerender(
      <ChatPanel
        token="tok"
        profile={BASE_PROFILE}
        session={emptySession}
        onSessionChange={vi.fn()}
        onRefreshCart={vi.fn().mockResolvedValue(undefined)}
        onOrderPlaced={vi.fn().mockResolvedValue(undefined)}
        onNewSession={vi.fn().mockResolvedValue(undefined)}
        onGoToMenu={vi.fn()}
        trackedOrders={[acceptedOrder]}
        orderStreamState="live"
        onViewOrder={onViewOrder}
      />,
    );

    expect(screen.getByText("Restaurant accepted your order")).toBeInTheDocument();
    await waitFor(() => {
      const text = screen.getAllByRole("status").map((el) => el.textContent).join(" ");
      expect(text).toContain("Order update for Sweet Corner 85: Accepted.");
    });

    await user.click(screen.getByRole("button", { name: "View details" }));
    expect(onViewOrder).toHaveBeenCalledWith(BASE_ORDER.id);
  });

  it("shows terminal Cancelled state cleanly without step pills", () => {
    const cancelledOrder: OrderResponse = {
      ...BASE_ORDER,
      status: "CANCELLED",
      version: 2,
      can_cancel: false,
      events: [
        ...BASE_ORDER.events,
        {
          id: "ev_2",
          seq: 2,
          event_type: "status",
          status: "CANCELLED",
          message: "Cancelled by user",
          created_at: "2026-12-25T10:00:10Z",
        },
      ],
    };

    render(
      <ChatPanel
        token="tok"
        profile={BASE_PROFILE}
        session={null}
        onSessionChange={vi.fn()}
        onRefreshCart={vi.fn().mockResolvedValue(undefined)}
        onOrderPlaced={vi.fn().mockResolvedValue(undefined)}
        onNewSession={vi.fn().mockResolvedValue(undefined)}
        onGoToMenu={vi.fn()}
        trackedOrders={[cancelledOrder]}
        orderStreamState="live"
      />,
    );

    expect(screen.getAllByText("Cancelled").length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText("Cancelled by user")).toBeInTheDocument();
    expect(screen.queryByLabelText(/Status:/)).not.toBeInTheDocument();
  });

  it("skips duplicate SSE subscription inside OrdersPanel when streamState is controlled by parent", () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    render(
      <OrdersPanel
        token="tok"
        orders={[BASE_ORDER]}
        selectedOrderId={BASE_ORDER.id}
        onSelectOrder={vi.fn()}
        onOrderUpdated={vi.fn()}
        onRefreshOrders={vi.fn().mockResolvedValue(undefined)}
        onReorderDish={vi.fn().mockResolvedValue(undefined)}
        onGoToGenie={vi.fn()}
        onGoToMenu={vi.fn()}
        streamState="live"
      />,
    );
    expect(fetchSpy).not.toHaveBeenCalled();
    expect(screen.getByText("Live")).toBeInTheDocument();
    fetchSpy.mockRestore();
  });
});

describe("G1 streaming replies and live tool-call trace", () => {
  it("renders running tool chips, completion latency, and streamed reply deltas before turn finishes", async () => {
    const user = userEvent.setup();
    const initial = makePendingSession({ total: 500, highValueRequired: false });
    initial.pending_confirmation_id = null;

    let capturedCallbacks!: Parameters<typeof api.streamAgentMessage>[3];
    let resolveTurn!: (value: Awaited<ReturnType<typeof api.streamAgentMessage>>) => void;
    vi.spyOn(api, "streamAgentMessage").mockImplementation((_t, _s, _m, cbs) => {
      capturedCallbacks = cbs;
      return new Promise((resolve) => {
        resolveTurn = resolve;
      });
    });
    vi.spyOn(api, "getAgentSession").mockResolvedValue({
      ...initial,
      messages: [
        ...initial.messages,
        { id: "m3", turn_index: 2, role: "user", content: "Show my cart" },
        { id: "m4", turn_index: 2, role: "assistant", content: "Your cart is empty." },
      ],
      tool_runs: [
        {
          id: "atr_live",
          turn_index: 2,
          tool_name: "view_cart",
          arguments: {},
          status: "ok",
          result: {},
          error_code: null,
          latency_ms: 42,
        },
      ],
    });

    const onSessionChange = vi.fn();

    render(
      <ChatPanel
        token="tok"
        profile={BASE_PROFILE}
        session={initial}
        onSessionChange={onSessionChange}
        onRefreshCart={vi.fn().mockResolvedValue(undefined)}
        onOrderPlaced={vi.fn().mockResolvedValue(undefined)}
        onNewSession={vi.fn().mockResolvedValue(undefined)}
        onGoToMenu={vi.fn()}
      />,
    );

    await user.type(screen.getByLabelText("Message Twiggy Genie"), "Show my cart");
    await user.click(screen.getByRole("button", { name: "Send message" }));

    await waitFor(() => expect(capturedCallbacks).toBeDefined());
    act(() => {
      capturedCallbacks.onToolCallStarted?.({ tool_name: "view_cart", turn_index: 2 });
    });
    expect(screen.getByLabelText("Live tool activity")).toBeInTheDocument();
    expect(screen.getByText("view_cart")).toBeInTheDocument();

    act(() => {
      capturedCallbacks.onToolCallCompleted?.({
        id: "atr_live",
        turn_index: 2,
        tool_name: "view_cart",
        arguments: {},
        status: "ok",
        result: {},
        error_code: null,
        latency_ms: 42,
      });
      capturedCallbacks.onReplyDelta?.("Your cart ");
      capturedCallbacks.onReplyDelta?.("is empty.");
    });

    expect(screen.getByText("typing")).toBeInTheDocument();
    expect(screen.getByLabelText("Streaming reply")).toHaveTextContent("Your cart is empty.");
    expect(screen.getByText("42ms")).toBeInTheDocument();

    await act(async () => {
      resolveTurn({
        session_id: "ags_test",
        turn_index: 2,
        state: "IDLE",
        reply: "Your cart is empty.",
        pending_confirmation_id: null,
        active_restrictions: {},
        referenced_ids: {},
        tool_runs: [
          {
            id: "atr_live",
            turn_index: 2,
            tool_name: "view_cart",
            arguments: {},
            status: "ok",
            result: {},
            error_code: null,
            latency_ms: 42,
          },
        ],
        events: [],
        terminated_reason: "completed",
        error: null,
      });
    });

    await waitFor(() => {
      expect(screen.queryByLabelText("Streaming reply")).not.toBeInTheDocument();
      expect(onSessionChange).toHaveBeenCalledWith(
        expect.objectContaining({
          messages: expect.arrayContaining([
            expect.objectContaining({ role: "assistant", content: "Your cart is empty." }),
          ]),
        }),
      );
    });
  });
});

describe("G2 preference memory and time-of-day RecommendationsCard", () => {
  it("renders usual orders with opt-out toggle and time-of-day picks without auto-adding", async () => {
    const user = userEvent.setup();
    const onToggleMemory = vi.fn();
    const onAddDish = vi.fn().mockResolvedValue(undefined);
    const onAskGenie = vi.fn();
    const data = {
      has_order_history: true,
      total_past_orders: 2,
      filtered_out_count: 1,
      usual_orders: [
        {
          dish_id: "D901",
          dish_name: "Masala Dosa",
          restaurant_id: "R901",
          restaurant_name: "Meghana Demo",
          cuisine: "South Indian",
          order_count: 2,
          last_ordered_at: "2026-12-25T10:00:00Z",
          current_price: 180,
          eta_minutes: 25,
          veg_type: "veg",
          jain_friendly: false,
          spice_level: 2,
          allergens: [],
          prompt_hint: "Your usual from Meghana Demo?",
        },
      ],
      time_bucket: "morning" as const,
      time_label: "Morning breakfast (8 AM–12 PM IST)",
      time_tagline: "Fresh South Indian classics, parathas, and morning sips.",
      daypart_catalog: [
        { bucket: "late_night" as const, label: "Late-night cravings", tagline: "Quick bites" },
        { bucket: "early_morning" as const, label: "Early-morning fuel", tagline: "Light starts" },
        { bucket: "morning" as const, label: "Morning breakfast", tagline: "Fresh classics" },
        { bucket: "afternoon" as const, label: "Afternoon lunch", tagline: "Midday staples" },
        { bucket: "evening" as const, label: "Evening bites", tagline: "Chai companions" },
        { bucket: "night" as const, label: "Night dinner", tagline: "Hearty bowls" },
      ],
      weather: {
        available: true,
        city: "Bengaluru",
        condition: "rainy" as const,
        temperature_c: 22.5,
        precipitation_mm: 1.4,
        weather_code: 61,
        label: "Rainy · 23°C",
        fetched_at: "2026-12-26T00:00:00Z",
        source: "open-meteo",
        cached: false,
      },
      weather_tagline: "Warm, crisp rainy-day comforts",
      weather_picks: [
        {
          dish_id: "D909",
          dish_name: "Masala Chai",
          restaurant_id: "R903",
          restaurant_name: "Chai Stop",
          cuisine: "Beverages",
          current_price: 80,
          eta_minutes: 18,
          rating: 4.5,
          veg_type: "veg",
          jain_friendly: true,
          spice_level: 2,
          allergens: [],
          condition: "rainy" as const,
          reason: "Rainy · 23°C (chai)",
        },
      ],
      time_of_day_picks: [
        {
          dish_id: "D905",
          dish_name: "Idli Vada",
          restaurant_id: "R902",
          restaurant_name: "Tiffin House",
          cuisine: "South Indian",
          current_price: 110,
          eta_minutes: 20,
          rating: 4.6,
          veg_type: "veg",
          jain_friendly: true,
          spice_level: 1,
          allergens: [],
          time_bucket: "morning" as const,
          reason: "Morning IST match (idli)",
        },
      ],
    };

    const { rerender } = render(
      <RecommendationsCard
        data={data}
        memoryHidden={false}
        onToggleMemory={onToggleMemory}
        onSelectBucket={vi.fn()}
        onAskGenie={onAskGenie}
        onAddDish={onAddDish}
      />,
    );

    expect(screen.getByText("Your usual from Meghana Demo?")).toBeInTheDocument();
    expect(screen.getByText(/1 past item hidden/i)).toBeInTheDocument();
    expect(screen.getByText("Morning breakfast (8 AM–12 PM IST)")).toBeInTheDocument();
    expect(screen.getByText("Rainy · 23°C")).toBeInTheDocument();
    expect(onAddDish).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: /Hide memory/i }));
    expect(onToggleMemory).toHaveBeenCalledTimes(1);

    rerender(
      <RecommendationsCard
        data={data}
        memoryHidden
        onToggleMemory={onToggleMemory}
        onSelectBucket={vi.fn()}
        onAskGenie={onAskGenie}
        onAddDish={onAddDish}
      />,
    );
    expect(screen.queryByText("Your usual from Meghana Demo?")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Show memory" })).toBeInTheDocument();
    expect(screen.getByText("Morning breakfast (8 AM–12 PM IST)")).toBeInTheDocument();
  });

  it("renders all 6 IST daypart tabs in DaypartPoster and calls onSelectBucket", async () => {
    const user = userEvent.setup();
    const onSelectBucket = vi.fn();
    render(
      <DaypartPoster
        data={{
          has_order_history: false,
          total_past_orders: 0,
          filtered_out_count: 0,
          usual_orders: [],
          time_bucket: "evening",
          time_label: "Evening bites (5–9 PM IST)",
          time_tagline: "Crisp snacks and chai companions.",
          daypart_catalog: [],
          time_of_day_picks: [],
          weather: {
            available: false,
            city: "Bengaluru",
            condition: null,
            temperature_c: null,
            precipitation_mm: null,
            weather_code: null,
            label: "Weather unavailable right now",
            fetched_at: null,
            source: "open-meteo",
            cached: false,
          },
        }}
        onSelectBucket={onSelectBucket}
        onAskGenie={vi.fn()}
      />,
    );
    expect(screen.getByText("Weather unavailable right now")).toBeInTheDocument();
    expect(screen.getAllByRole("tab")).toHaveLength(6);
    await user.click(screen.getByRole("tab", { name: "Late night" }));
    expect(onSelectBucket).toHaveBeenCalledWith("late_night");
  });
});

describe("GroupOrderPanel shared-link ordering", () => {
  it("host confirms own order, sees member IDs & checkmarks, selects Solo/Joint, and places only after all confirm", async () => {
    const user = userEvent.setup();
    const baseGroup = {
      id: "grp_1",
      title: "Friday biryani",
      city: "Bengaluru",
      delivery_mode: "JOINT" as const,
      payment_method: "PAY_ON_DELIVERY" as const,
      restaurant_id: "R01",
      restaurant_name: "Spice Hub",
      status: "OPEN",
      version: 2,
      is_host: true,
      my_confirmed: false,
      all_confirmed: false,
      member_count: 2,
      confirmed_count: 0,
      can_place_order: false,
      my_total: 2200,
      total: 2500,
      high_value_required: true,
      order_id: null,
      expires_at: "2026-12-26T10:00:00Z",
      invite_token: "tok_share_1234567890",
      members: [
        {
          id: "m1",
          user_id: "usr_host_1",
          display_label: "Host",
          is_host: true,
          is_me: true,
          is_confirmed: false,
          restaurant_id: "R01",
          restaurant_name: "Spice Hub",
          item_count: 1,
          subtotal: 2200,
          eta_minutes: 30,
          joined_at: "",
        },
        {
          id: "m2",
          user_id: "usr_friend_2",
          display_label: "Friend",
          is_host: false,
          is_me: false,
          is_confirmed: false,
          restaurant_id: "R02",
          restaurant_name: "Dosa House",
          item_count: 1,
          subtotal: 300,
          eta_minutes: 18,
          joined_at: "",
        },
      ],
      items: [
        {
          id: "i1",
          member_id: "m1",
          member_label: "Host",
          restaurant_id: "R01",
          restaurant_name: "Spice Hub",
          dish_id: "D1",
          dish_name: "Party Platter",
          quantity: 1,
          unit_price: 2200,
          line_total: 2200,
          can_remove: true,
        },
      ],
    };
    const hostConfirmedPending = {
      ...baseGroup,
      version: 3,
      my_confirmed: true,
      confirmed_count: 1,
      all_confirmed: false,
      can_place_order: false,
      members: [
        { ...baseGroup.members[0], is_confirmed: true },
        { ...baseGroup.members[1], is_confirmed: false },
      ],
    };
    const allConfirmedSolo = {
      ...hostConfirmedPending,
      version: 4,
      delivery_mode: "SOLO" as const,
      confirmed_count: 2,
      all_confirmed: true,
      can_place_order: true,
      members: [
        { ...baseGroup.members[0], is_confirmed: true },
        { ...baseGroup.members[1], is_confirmed: true },
      ],
    };
    const previewPayload = {
      confirmation_id: "conf_grp_1",
      group_id: "grp_1",
      version: 4,
      delivery_mode: "SOLO" as const,
      payment_method: "PAY_ON_DELIVERY" as const,
      restaurant_name: "2 restaurants",
      total: 2500,
      item_count: 2,
      eta_minutes: 30,
      min_eta_minutes: 18,
      max_eta_minutes: 30,
      member_orders: [
        {
          member_id: "m1",
          user_id: "usr_host_1",
          display_label: "Host",
          restaurant_name: "Spice Hub",
          item_count: 1,
          subtotal: 2200,
          eta_minutes: 30,
          delivery_target: "Host Tower 1",
        },
        {
          member_id: "m2",
          user_id: "usr_friend_2",
          display_label: "Friend",
          restaurant_name: "Dosa House",
          item_count: 1,
          subtotal: 300,
          eta_minutes: 18,
          delivery_target: "Member's saved address",
        },
      ],
      high_value_required: true,
      high_value_approved: false,
      within_host_budget: true,
      host_budget: 500,
      expires_at: "2026-12-26T10:05:00Z",
    };

    vi.spyOn(api, "listGroups").mockResolvedValue([]);
    vi.spyOn(api, "createGroup").mockResolvedValue(baseGroup);
    vi.spyOn(api, "confirmGroupOrder").mockResolvedValue(hostConfirmedPending);
    vi.spyOn(api, "updateGroupDeliveryMode").mockResolvedValue(allConfirmedSolo);
    vi.spyOn(api, "previewGroupCheckout").mockResolvedValue(previewPayload);
    const approveSpy = vi.spyOn(api, "approveGroupCheckout").mockResolvedValue({
      ...previewPayload,
      high_value_approved: true,
    });

    render(
      <GroupOrderPanel
        token="tok"
        profile={{ ...BASE_PROFILE, budget: 500 }}
        onOrderPlaced={vi.fn().mockResolvedValue(undefined)}
      />,
    );

    await user.clear(screen.getByLabelText("Group order title"));
    await user.type(screen.getByLabelText("Group order title"), "Friday biryani");
    await user.click(screen.getByRole("button", { name: "Create link" }));

    await waitFor(() => {
      expect(screen.getByText(/tok_share_1234567890/)).toBeInTheDocument();
    });
    // Normal screen before host confirms: friend ID is NOT shown yet
    expect(screen.queryByText("usr_friend_2")).not.toBeInTheDocument();

    const cancelSpy = vi.spyOn(api, "cancelGroup");
    await user.click(screen.getByRole("button", { name: "Cancel group" }));
    expect(screen.getByRole("dialog", { name: "Cancel group order?" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Keep group" }));
    expect(cancelSpy).not.toHaveBeenCalled();

    // Host clicks Confirm order -> transitions to Host Confirmation Board
    await user.click(screen.getByRole("button", { name: /Confirm order/i }));
    expect(await screen.findByText("usr_host_1")).toBeInTheDocument();
    expect(screen.getByText("usr_friend_2")).toBeInTheDocument();
    expect(screen.getByText("Not confirmed")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Place order \(waiting/i })).toBeDisabled();

    // Toggle to Solo (mock also returns friend confirmed)
    await user.click(screen.getByRole("radio", { name: /Solo/i }));
    const reviewBtn = await screen.findByRole("button", { name: "Place order" });
    expect(reviewBtn).not.toBeDisabled();

    await user.click(reviewBtn);
    const placeBtn = await screen.findByRole("button", { name: /Place group order/i });
    const approveBtn = screen.getByRole("button", { name: /Approve above ₹2,000/i });
    expect(placeBtn).toBeDisabled();
    expect(approveBtn).toBeDisabled();
    await user.click(screen.getByRole("checkbox"));
    expect(approveBtn).not.toBeDisabled();
    await user.click(approveBtn);
    await waitFor(() => expect(approveSpy).toHaveBeenCalledWith("tok", "grp_1", "conf_grp_1"));
    await waitFor(() => expect(placeBtn).not.toBeDisabled());
  });

  it("non-host sees only 'Your order is saved' after confirming, with no member list or count", async () => {
    const user = userEvent.setup();
    const unconfirmedMemberView = {
      id: "grp_m",
      title: "Team dinner",
      city: "Bengaluru",
      delivery_mode: "JOINT" as const,
      payment_method: "PAY_ON_DELIVERY" as const,
      restaurant_id: "R999",
      restaurant_name: "Deep Ranked Kitchen",
      status: "OPEN",
      version: 2,
      is_host: false,
      my_confirmed: false,
      all_confirmed: null,
      member_count: null,
      confirmed_count: null,
      can_place_order: false,
      my_total: 180,
      total: 180,
      high_value_required: false,
      order_id: null,
      expires_at: "2026-12-27T10:00:00Z",
      invite_token: null,
      members: [
        { id: "m2", display_label: "You", is_host: false, is_me: true, is_confirmed: false, joined_at: "" },
      ],
      items: [
        {
          id: "i1",
          member_id: "m2",
          member_label: "You",
          restaurant_id: "R999",
          restaurant_name: "Deep Ranked Kitchen",
          dish_id: "D999",
          dish_name: "Crispy Dosa",
          quantity: 1,
          unit_price: 180,
          line_total: 180,
          can_remove: true,
        },
      ],
    };
    vi.spyOn(api, "listGroups").mockResolvedValue([unconfirmedMemberView]);
    vi.spyOn(api, "confirmGroupOrder").mockResolvedValue({
      ...unconfirmedMemberView,
      my_confirmed: true,
      members: [{ ...unconfirmedMemberView.members[0], is_confirmed: true }],
    });

    render(
      <GroupOrderPanel
        token="tok"
        profile={BASE_PROFILE}
        onOrderPlaced={vi.fn().mockResolvedValue(undefined)}
      />,
    );

    await user.click(await screen.findByRole("button", { name: /Confirm order/i }));
    expect(await screen.findAllByText("Your order is saved")).not.toHaveLength(0);
    expect(screen.queryByRole("button", { name: /Place order/i })).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Host confirmation status")).not.toBeInTheDocument();
  });

  it("queries locked restaurant menu directly when searching dishes", async () => {
    const user = userEvent.setup();
    vi.spyOn(api, "listGroups").mockResolvedValue([
      {
        id: "grp_lock",
        title: "ABC",
        city: "Bengaluru",
        delivery_mode: "JOINT" as const,
        payment_method: "PAY_ON_DELIVERY" as const,
        restaurant_id: "R999",
        restaurant_name: "Deep Ranked Kitchen",
        status: "OPEN",
        version: 2,
        is_host: false,
        my_confirmed: false,
        total: 300,
        high_value_required: false,
        order_id: null,
        expires_at: "2026-12-27T10:00:00Z",
        invite_token: null,
        members: [
          { id: "m2", display_label: "You", is_host: false, is_me: true, is_confirmed: false, joined_at: "" },
        ],
        items: [],
      },
    ]);
    const searchSpy = vi.spyOn(api, "searchRestaurants");
    const menuSpy = vi.spyOn(api, "getMenu").mockResolvedValue({
      restaurant: {
        id: "R999",
        name: "Deep Ranked Kitchen",
        city: "Bengaluru",
        cuisine: "South Indian",
        rating: 4.5,
        open_hours: "09:00-23:00",
        is_open: true,
        price_band: "mid",
        distance_km: 1.2,
        travel_minutes: 5,
        is_eta_estimated: true,
      },
      effective_diet: "veg",
      effective_allergens: ["peanut"],
      dishes: [
        {
          id: "D999",
          restaurant_id: "R999",
          name: "Crispy Dosa",
          veg_type: "veg",
          jain_friendly: true,
          spice_level: 2,
          price: 180,
          prep_minutes: 10,
          eta_minutes: 15,
          rating: 4.6,
          allergens: [],
          allergens_known: true,
          eligible: true,
          error_code: null,
          reason: null,
          metadata_warning: null,
        },
      ],
    });

    render(
      <GroupOrderPanel
        token="tok"
        profile={BASE_PROFILE}
        onOrderPlaced={vi.fn().mockResolvedValue(undefined)}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText(/Your restaurant: Deep Ranked Kitchen/)).toBeInTheDocument();
    });
    fireEvent.change(screen.getByLabelText("Search dishes for group order"), {
      target: { value: "dosa" },
    });
    await user.click(screen.getByRole("button", { name: "Search" }));
    await waitFor(() => expect(menuSpy).toHaveBeenCalledWith("tok", "R999"));
    expect(searchSpy).not.toHaveBeenCalled();
    expect(await screen.findByRole("button", { name: /\+ Crispy Dosa/i })).toBeInTheDocument();
  });
});

describe("Pending approval item summary & WhatsApp-style typing status", () => {
  it("renders 'n × item_name' inside pending approval card", () => {
    const base = makePendingSession({ total: 686, highValueRequired: false });
    const prev = base.referenced_ids.pending_preview as Record<string, unknown>;
    const session: AgentSessionResponse = {
      ...base,
      referenced_ids: {
        ...base.referenced_ids,
        pending_preview: {
          ...prev,
          restaurant_name: "Chaat Hub 1",
          items: [{ dish_id: "D0001", name: "Mysore Masala Dosa", quantity: 2, line_total: 686 }],
        },
      },
    };
    render(
      <ChatPanel
        token="tok"
        profile={BASE_PROFILE}
        session={session}
        onSessionChange={vi.fn()}
        onRefreshCart={vi.fn().mockResolvedValue(undefined)}
        onOrderPlaced={vi.fn().mockResolvedValue(undefined)}
        onNewSession={vi.fn().mockResolvedValue(undefined)}
        onGoToMenu={vi.fn()}
      />,
    );
    expect(screen.getByLabelText("Preview items")).toHaveTextContent("2 × Mysore Masala Dosa");
  });

  it("shows live MCP action label like 'checking through restaurants' while running", async () => {
    const user = userEvent.setup();
    let capturedCallbacks: Parameters<typeof api.streamAgentMessage>[3] | null = null;
    let resolveStream!: (v: Awaited<ReturnType<typeof api.streamAgentMessage>>) => void;
    vi.spyOn(api, "streamAgentMessage").mockImplementation((_t, _s, _m, cbs) => {
      capturedCallbacks = cbs;
      return new Promise((res) => {
        resolveStream = res;
      });
    });

    const base = makePendingSession({ total: 500, highValueRequired: false });
    base.pending_confirmation_id = null;
    vi.spyOn(api, "getAgentSession").mockResolvedValue(base);

    render(
      <ChatPanel
        token="tok"
        profile={BASE_PROFILE}
        session={base}
        onSessionChange={vi.fn()}
        onRefreshCart={vi.fn().mockResolvedValue(undefined)}
        onOrderPlaced={vi.fn().mockResolvedValue(undefined)}
        onNewSession={vi.fn().mockResolvedValue(undefined)}
        onGoToMenu={vi.fn()}
      />,
    );

    fireEvent.change(screen.getByLabelText("Message Twiggy Genie"), {
      target: { value: "find dosa and add to ABC group" },
    });
    await user.click(screen.getByRole("button", { name: "Send message" }));
    expect(screen.getByText("working on your order")).toBeInTheDocument();

    act(() => {
      capturedCallbacks?.onToolCallStarted?.({ tool_name: "search_restaurants", turn_index: 2 });
    });
    expect(screen.getByText("checking through restaurants")).toBeInTheDocument();

    act(() => {
      capturedCallbacks?.onToolCallStarted?.({ tool_name: "manage_group_order", turn_index: 2 });
    });
    expect(screen.getByText("updating your group order")).toBeInTheDocument();

    await act(async () => {
      resolveStream({
        session_id: base.session_id,
        turn_index: 2,
        state: "BROWSING",
        reply: "Done",
        pending_confirmation_id: null,
        active_restrictions: {},
        referenced_ids: {},
        tool_runs: [],
        events: [],
        terminated_reason: "completed",
        error: null,
      });
    });
  });
});

describe("E2-D Voice IN + OUT controls inside ChatPanel", () => {
  it("disables mic gracefully when SpeechRecognition is unsupported while typed chat works", async () => {
    const win = window as unknown as Record<string, unknown>;
    const origSR = win.SpeechRecognition;
    const origWSR = win.webkitSpeechRecognition;
    delete win.SpeechRecognition;
    delete win.webkitSpeechRecognition;
    try {
      render(
        <ChatPanel
          token="tok"
          profile={BASE_PROFILE}
          session={null}
          onSessionChange={vi.fn()}
          onRefreshCart={vi.fn().mockResolvedValue(undefined)}
          onOrderPlaced={vi.fn().mockResolvedValue(undefined)}
          onNewSession={vi.fn().mockResolvedValue(undefined)}
          onGoToMenu={vi.fn()}
        />,
      );
      expect(
        screen.getByRole("button", { name: "Voice input unavailable in this browser" }),
      ).toBeDisabled();
      expect(screen.getByLabelText("Message Twiggy Genie")).not.toBeDisabled();
    } finally {
      win.SpeechRecognition = origSR;
      win.webkitSpeechRecognition = origWSR;
    }
  });

  it("populates editable transcript without auto-sending spoken yes and surfaces denied error", async () => {
    const user = userEvent.setup();
    const win = window as unknown as Record<string, unknown>;
    const origSR = win.SpeechRecognition;
    const instanceHolder: {
      current: {
        lang: string;
        onresult: ((ev: unknown) => void) | null;
        onerror: ((ev: unknown) => void) | null;
        onend: (() => void) | null;
        start: () => void;
        stop: () => void;
        abort: () => void;
      } | null;
    } = { current: null };
    const streamSpy = vi.spyOn(api, "streamAgentMessage");
    const approveSpy = vi.spyOn(api, "approveAgentPreview");

    class FakeSpeechRecognition {
      lang = "en-IN";
      interimResults = true;
      continuous = false;
      onresult: ((ev: unknown) => void) | null = null;
      onerror: ((ev: unknown) => void) | null = null;
      onend: (() => void) | null = null;
      constructor() {
        instanceHolder.current = this;
      }
      start = vi.fn();
      stop = vi.fn();
      abort = vi.fn();
    }
    win.SpeechRecognition = FakeSpeechRecognition;

    try {
      render(
        <ChatPanel
          token="tok"
          profile={BASE_PROFILE}
          session={makePendingSession({ total: 500, highValueRequired: false })}
          onSessionChange={vi.fn()}
          onRefreshCart={vi.fn().mockResolvedValue(undefined)}
          onOrderPlaced={vi.fn().mockResolvedValue(undefined)}
          onNewSession={vi.fn().mockResolvedValue(undefined)}
          onGoToMenu={vi.fn()}
        />,
      );

      // Switch EN -> HI
      await user.click(screen.getByRole("button", { name: /Voice language: English/i }));
      await user.click(screen.getByRole("button", { name: "Start voice input" }));
      expect(instanceHolder.current?.lang).toBe("hi-IN");
      expect(screen.getByText(/Listening \(HI-IN\)/i)).toBeInTheDocument();

      act(() => {
        instanceHolder.current?.onresult?.({
          resultIndex: 0,
          results: [{ isFinal: true, 0: { transcript: "yes, go ahead" } }],
        });
      });

      // Editable input holds spoken approval text, NEVER auto-sent or auto-approved!
      expect(screen.getByLabelText("Message Twiggy Genie")).toHaveValue("yes, go ahead");
      expect(streamSpy).not.toHaveBeenCalled();
      expect(approveSpy).not.toHaveBeenCalled();

      act(() => {
        instanceHolder.current?.onerror?.({ error: "not-allowed" });
      });
      expect(screen.getByText(/Microphone permission denied/i)).toBeInTheDocument();
    } finally {
      win.SpeechRecognition = origSR;
    }
  });

  it("appends across reactivations without clearing and waits after speech pauses", async () => {
    const user = userEvent.setup();
    const win = window as unknown as Record<string, unknown>;
    const origSR = win.SpeechRecognition;
    const stopSpy = vi.fn();
    const instanceHolder: {
      current: {
        continuous: boolean;
        onresult: ((ev: unknown) => void) | null;
        onend: (() => void) | null;
        start: () => void;
        stop: () => void;
        abort: () => void;
      } | null;
    } = { current: null };

    class FakeContinuousSR {
      lang = "en-IN";
      interimResults = true;
      continuous = false;
      onresult: ((ev: unknown) => void) | null = null;
      onerror: ((ev: unknown) => void) | null = null;
      onend: (() => void) | null = null;
      constructor() {
        instanceHolder.current = this;
      }
      start = vi.fn();
      stop = stopSpy;
      abort = vi.fn();
    }
    win.SpeechRecognition = FakeContinuousSR;

    try {
      render(
        <ChatPanel
          token="tok"
          profile={BASE_PROFILE}
          session={makePendingSession({ total: 500, highValueRequired: false })}
          onSessionChange={vi.fn()}
          onRefreshCart={vi.fn().mockResolvedValue(undefined)}
          onOrderPlaced={vi.fn().mockResolvedValue(undefined)}
          onNewSession={vi.fn().mockResolvedValue(undefined)}
          onGoToMenu={vi.fn()}
        />,
      );

      const input = screen.getByLabelText("Message Twiggy Genie");
      fireEvent.change(input, { target: { value: "Veg dosa" } });

      // Session 1: keeps existing text and replaces only interim suffix
      await user.click(screen.getByRole("button", { name: "Start voice input" }));
      expect(instanceHolder.current?.continuous).toBe(true);
      act(() => {
        instanceHolder.current?.onresult?.({
          resultIndex: 0,
          results: [{ isFinal: false, 0: { transcript: "under" } }],
        });
      });
      expect(input).toHaveValue("Veg dosa under");
      act(() => {
        instanceHolder.current?.onresult?.({
          resultIndex: 0,
          results: [{ isFinal: true, 0: { transcript: "under 300" } }],
        });
      });
      expect(input).toHaveValue("Veg dosa under 300");

      // Stop session 1 and reactivate session 2: appends without clearing!
      await user.click(screen.getByRole("button", { name: "Stop voice input" }));
      stopSpy.mockClear();

      vi.useFakeTimers();
      try {
        fireEvent.click(screen.getByRole("button", { name: "Start voice input" }));
        act(() => {
          instanceHolder.current?.onresult?.({
            resultIndex: 0,
            results: [{ isFinal: true, 0: { transcript: "no peanuts" } }],
          });
        });
        expect(input).toHaveValue("Veg dosa under 300 no peanuts");

        // After 1000ms user speaks again -> timer resets, does not stop yet
        act(() => {
          vi.advanceTimersByTime(1000);
        });
        expect(stopSpy).not.toHaveBeenCalled();
        act(() => {
          instanceHolder.current?.onresult?.({
            resultIndex: 0,
            results: [{ isFinal: true, 0: { transcript: "no peanuts please" } }],
          });
        });
        act(() => {
          vi.advanceTimersByTime(1000);
        });
        expect(stopSpy).not.toHaveBeenCalled();

        // Full 1800ms silence after last result stops recognition cleanly
        act(() => {
          vi.advanceTimersByTime(850);
        });
        expect(stopSpy).toHaveBeenCalledTimes(1);
      } finally {
        vi.useRealTimers();
      }
    } finally {
      win.SpeechRecognition = origSR;
    }
  });

  it("keeps TTS opt-in OFF by default and speaks only new assistant replies when enabled", async () => {
    const user = userEvent.setup();
    const win = window as unknown as Record<string, unknown>;
    const origSynth = win.speechSynthesis;
    const origUtter = win.SpeechSynthesisUtterance;
    const speak = vi.fn();
    const cancel = vi.fn();
    win.speechSynthesis = { speak, cancel };
    win.SpeechSynthesisUtterance = class {
      text: string;
      lang = "en-IN";
      rate = 1.0;
      constructor(text: string) {
        this.text = text;
      }
    };

    try {
      const initial: AgentSessionResponse = {
        session_id: "ags_tts",
        state: "IDLE",
        turn_count: 1,
        pending_confirmation_id: null,
        active_restrictions: {},
        referenced_ids: {},
        messages: [{ id: "m1", turn_index: 1, role: "assistant", content: "Old reply." }],
        tool_runs: [],
      };
      const { rerender, unmount } = render(
        <ChatPanel
          token="tok"
          profile={BASE_PROFILE}
          session={initial}
          onSessionChange={vi.fn()}
          onRefreshCart={vi.fn().mockResolvedValue(undefined)}
          onOrderPlaced={vi.fn().mockResolvedValue(undefined)}
          onNewSession={vi.fn().mockResolvedValue(undefined)}
          onGoToMenu={vi.fn()}
        />,
      );

      expect(speak).not.toHaveBeenCalled();
      await user.click(screen.getByRole("button", { name: "Read replies aloud" }));
      expect(speak).not.toHaveBeenCalled();

      rerender(
        <ChatPanel
          token="tok"
          profile={BASE_PROFILE}
          session={{
            ...initial,
            turn_count: 2,
            messages: [
              ...initial.messages,
              { id: "m2", turn_index: 2, role: "assistant", content: "**Fresh** reply ready." },
            ],
          }}
          onSessionChange={vi.fn()}
          onRefreshCart={vi.fn().mockResolvedValue(undefined)}
          onOrderPlaced={vi.fn().mockResolvedValue(undefined)}
          onNewSession={vi.fn().mockResolvedValue(undefined)}
          onGoToMenu={vi.fn()}
        />,
      );

      await waitFor(() => expect(speak).toHaveBeenCalledTimes(1));
      expect(speak.mock.calls[0][0].text).toBe("Fresh reply ready.");

      unmount();
      expect(cancel).toHaveBeenCalled();
    } finally {
      win.speechSynthesis = origSynth;
      win.SpeechSynthesisUtterance = origUtter;
    }
  });

  it("strips markdown links/bullets, truncates at word boundary, and stops mic when disabled", async () => {
    const { stripMarkdownForSpeech, truncateSpeechAtWord } = await import("../../lib/voice");
    expect(stripMarkdownForSpeech("- Check [Menu](https://example.com) and **Dosa**")).toBe(
      "Check Menu and Dosa",
    );
    const longText = `${"spicy dosa ".repeat(55)}end`;
    const cut = truncateSpeechAtWord(longText, 500);
    expect(cut.length).toBeLessThanOrEqual(500);
    expect(cut.endsWith("dosa")).toBe(true);

    const user = userEvent.setup();
    const win = window as unknown as Record<string, unknown>;
    const origSR = win.SpeechRecognition;
    const stopSpy = vi.fn();
    win.SpeechRecognition = class {
      lang = "en-IN";
      interimResults = false;
      continuous = false;
      onresult = null;
      onerror = null;
      onend = null;
      start() {}
      stop() {
        stopSpy();
      }
      abort() {}
    };
    const { VoiceControl } = await import("../VoiceControl");
    try {
      const { rerender } = render(
        <VoiceControl
          lang="en-IN"
          onLangChange={vi.fn()}
          ttsEnabled={false}
          onToggleTts={vi.fn()}
          onTranscript={vi.fn()}
          disabled={false}
        />,
      );
      await user.click(screen.getByRole("button", { name: "Start voice input" }));
      rerender(
        <VoiceControl
          lang="en-IN"
          onLangChange={vi.fn()}
          ttsEnabled={false}
          onToggleTts={vi.fn()}
          onTranscript={vi.fn()}
          disabled={true}
        />,
      );
      expect(stopSpy).toHaveBeenCalledTimes(1);
    } finally {
      win.SpeechRecognition = origSR;
    }
  });
});

describe("Batch A: Grounded chat dish cards & CartDrawer smart swap rescue", () => {
  it("renders verified dish cards from tool_runs and adds item via API", async () => {
    const user = userEvent.setup();
    const addSpy = vi.spyOn(api, "addCartItem").mockResolvedValue({
      id: "cart_1",
      restaurant_id: "R085",
      restaurant_name: "Sweet Corner 85",
      status: "active",
      version: 2,
      items: [],
      item_count: 1,
      subtotal: 272,
      eta_minutes: 19,
      is_eta_estimated: true,
      constraints: {
        effective_diet: "veg",
        effective_allergens: [],
        active_budget: 500,
        active_budget_strict: false,
        profile_budget: 500,
      },
      warnings: [],
    });
    const refreshSpy = vi.fn().mockResolvedValue(undefined);

    const session: AgentSessionResponse = {
      session_id: "ags_cards",
      state: "BROWSING",
      turn_count: 1,
      pending_confirmation_id: null,
      active_restrictions: {},
      referenced_ids: {},
      messages: [
        { id: "m1", turn_index: 1, role: "assistant", content: "Found a spicy veg pick." },
      ],
      tool_runs: [
        {
          id: "tr_1",
          turn_index: 1,
          tool_name: "search_restaurants",
          arguments: {},
          status: "ok",
          result: {
            restaurants: [
              {
                id: "R085",
                name: "Sweet Corner 85",
                matching_dishes: [
                  {
                    id: "D2114",
                    restaurant_id: "R085",
                    name: "Mysore Masala Dosa",
                    price: 272,
                    eta_minutes: 19,
                    spice_level: 4,
                    veg_type: "veg",
                    jain_friendly: false,
                    allergens: [],
                    eligible: true,
                  },
                ],
              },
            ],
          },
        },
      ],
    };

    try {
      render(
        <ChatPanel
          token="tok"
          profile={BASE_PROFILE}
          session={session}
          onSessionChange={vi.fn()}
          onRefreshCart={refreshSpy}
          onOrderPlaced={vi.fn().mockResolvedValue(undefined)}
          onNewSession={vi.fn().mockResolvedValue(undefined)}
          onGoToMenu={vi.fn()}
        />,
      );

      expect(screen.getByText("Verified from live safe menu")).toBeInTheDocument();
      expect(screen.getByText("Mysore Masala Dosa")).toBeInTheDocument();
      await user.click(screen.getByRole("button", { name: "Add" }));
      await waitFor(() => expect(addSpy).toHaveBeenCalledTimes(1));
      expect(addSpy).toHaveBeenCalledWith("tok", {
        dish_id: "D2114",
        quantity: 1,
        replace_restaurant: false,
      });
      expect(refreshSpy).toHaveBeenCalledTimes(1);
    } finally {
      addSpy.mockRestore();
    }
  });

  it("supports Clear cart ConfirmDialog and smart over-budget swap rescue", async () => {
    const user = userEvent.setup();
    const { CartDrawer } = await import("../CartDrawer");
    const overCart = {
      id: "cart_over",
      restaurant_id: "R085",
      restaurant_name: "Sweet Corner 85",
      status: "active",
      version: 3,
      items: [
        {
          id: "ci_1",
          dish_id: "D2114",
          restaurant_id: "R085",
          name: "Mysore Masala Dosa",
          veg_type: "veg",
          jain_friendly: false,
          spice_level: 4,
          quantity: 1,
          unit_price: 420,
          line_total: 420,
          prep_minutes: 15,
          allergens: [],
          allergens_known: true,
          eligible: true,
          error_code: null,
          reason: null,
          metadata_warning: null,
        },
      ],
      item_count: 1,
      subtotal: 420,
      eta_minutes: 25,
      is_eta_estimated: true,
      constraints: {
        effective_diet: "veg" as const,
        effective_allergens: [],
        active_budget: 300,
        active_budget_strict: false,
        profile_budget: 300,
      },
      warnings: [],
    };
    const altSpy = vi.spyOn(api, "getCartSwapAlternatives").mockResolvedValue({
      item_id: "ci_1",
      current_dish_id: "D2114",
      current_name: "Mysore Masala Dosa",
      current_price: 420,
      current_spice_level: 4,
      current_prep_minutes: 15,
      restaurant_id: "R085",
      restaurant_name: "Sweet Corner 85",
      goal: "cheaper",
      authorized_budget: 300,
      current_subtotal: 420,
      alternatives: [
        {
          dish_id: "D2100",
          name: "Plain Idli",
          veg_type: "veg",
          jain_friendly: true,
          spice_level: 1,
          price: 180,
          prep_minutes: 8,
          eta_minutes: 18,
          allergens: [],
          price_delta: -240,
          spice_delta: -3,
          eta_delta: -7,
          projected_subtotal: 180,
          fits_budget: true,
          reason: "Saves ₹240 · fits budget · milder (spice 1/5)",
        },
      ],
    });
    const clearSpy = vi.spyOn(api, "clearCart").mockResolvedValue({
      ...overCart,
      version: 4,
      restaurant_id: null,
      restaurant_name: null,
      items: [],
      item_count: 0,
      subtotal: 0,
    });
    const onCartUpdated = vi.fn();

    try {
      render(
        <CartDrawer
          token="tok"
          cart={overCart}
          busy={false}
          onRefreshCart={vi.fn().mockResolvedValue(undefined)}
          onCartUpdated={onCartUpdated}
          onOpenPreview={vi.fn().mockResolvedValue(undefined)}
        />,
      );

      await user.click(screen.getByRole("button", { name: "Find cheaper swap" }));
      await waitFor(() => expect(altSpy).toHaveBeenCalledWith("tok", "ci_1", "cheaper", 6));
      expect(screen.getByText("Plain Idli")).toBeInTheDocument();
      expect(screen.getByText("Fits cap")).toBeInTheDocument();

      await user.click(screen.getByRole("button", { name: "Clear cart" }));
      const dialog = screen.getByRole("dialog");
      expect(dialog).toBeInTheDocument();
      const buttons = screen.getAllByRole("button", { name: "Clear cart" });
      await user.click(buttons[buttons.length - 1]);
      await waitFor(() => expect(clearSpy).toHaveBeenCalledWith("tok", 3));
      expect(onCartUpdated).toHaveBeenCalled();
    } finally {
      altSpy.mockRestore();
      clearSpy.mockRestore();
    }
  });
});

describe("Batch B: Chat history switcher, Favorites & Complete Meal Combo builder", () => {
  it("opens chat history, switches sessions, and deletes with confirmation", async () => {
    const user = userEvent.setup();
    const listSpy = vi.spyOn(api, "listAgentSessions").mockResolvedValue([
      {
        session_id: "ags_old",
        title: "Spicy veg dinner under 300",
        state: "ORDER_PLACED",
        turn_count: 3,
        pending_confirmation_id: null,
        has_order: true,
        created_at: "2026-12-26T00:00:00Z",
        updated_at: "2026-12-26T00:05:00Z",
      },
    ]);
    const getSpy = vi.spyOn(api, "getAgentSession").mockResolvedValue({
      session_id: "ags_old",
      state: "ORDER_PLACED",
      turn_count: 3,
      pending_confirmation_id: null,
      active_restrictions: {},
      referenced_ids: {},
      messages: [{ id: "m1", turn_index: 1, role: "user", content: "Old chat msg" }],
      tool_runs: [],
    });
    const delSpy = vi.spyOn(api, "deleteAgentSession").mockResolvedValue(undefined);
    const onSessionChange = vi.fn();

    try {
      render(
        <ChatPanel
          token="tok"
          profile={BASE_PROFILE}
          session={null}
          onSessionChange={onSessionChange}
          onRefreshCart={vi.fn().mockResolvedValue(undefined)}
          onOrderPlaced={vi.fn().mockResolvedValue(undefined)}
          onNewSession={vi.fn().mockResolvedValue(undefined)}
          onGoToMenu={vi.fn()}
        />,
      );

      await user.click(screen.getByRole("button", { name: "Chat history" }));
      await waitFor(() => expect(listSpy).toHaveBeenCalledWith("tok", 20));
      expect(screen.getByText("Spicy veg dinner under 300")).toBeInTheDocument();
      expect(screen.getByText("Ordered")).toBeInTheDocument();

      await user.click(screen.getByText("Spicy veg dinner under 300"));
      await waitFor(() => expect(getSpy).toHaveBeenCalledWith("tok", "ags_old"));
      expect(onSessionChange).toHaveBeenCalled();

      await user.click(screen.getByRole("button", { name: "Chat history" }));
      await user.click(
        screen.getByRole("button", { name: "Delete conversation Spicy veg dinner under 300" }),
      );
      await user.click(screen.getByRole("button", { name: "Delete" }));
      await waitFor(() => expect(delSpy).toHaveBeenCalledWith("tok", "ags_old"));
    } finally {
      listSpy.mockRestore();
      getSpy.mockRestore();
      delSpy.mockRestore();
    }
  });

  it("renders policy-flagged favorites and builds complete meal combos", async () => {
    const user = userEvent.setup();
    const { FavoritesComboBar } = await import("../FavoritesComboBar");
    const favSpy = vi.spyOn(api, "listFavorites").mockResolvedValue([
      {
        dish_id: "D_PNUT",
        restaurant_id: "R1",
        restaurant_name: "Spice Garden",
        cuisine: "Street Food",
        city: "Bengaluru",
        name: "Peanut Chaat",
        veg_type: "veg",
        jain_friendly: false,
        spice_level: 3,
        price: 120,
        eta_minutes: 20,
        allergens: ["peanut"],
        eligible: false,
        block_reason: "Contains excluded allergen: peanut",
        saved_at: "2026-12-26T00:00:00Z",
      },
    ]);
    const comboSpy = vi.spyOn(api, "getMealCombos").mockResolvedValue({
      city: "Bengaluru",
      budget_cap: 500,
      combos: [
        {
          restaurant_id: "R1",
          restaurant_name: "Spice Garden",
          cuisine: "South Indian",
          total: 300,
          budget_remaining: 200,
          eta_minutes: 22,
          items: [
            {
              dish_id: "D1",
              name: "Masala Dosa",
              role: "Main",
              veg_type: "veg",
              jain_friendly: false,
              spice_level: 4,
              price: 220,
              prep_minutes: 12,
              allergens: [],
            },
            {
              dish_id: "D2",
              name: "Filter Coffee",
              role: "Side / Treat",
              veg_type: "veg",
              jain_friendly: true,
              spice_level: 1,
              price: 80,
              prep_minutes: 5,
              allergens: [],
            },
          ],
          summary: "Main + side for ₹300",
        },
      ],
    });
    const addSpy = vi.fn().mockResolvedValue(undefined);

    try {
      render(
        <FavoritesComboBar
          token="tok"
          profile={BASE_PROFILE}
          onAddDish={addSpy}
          onAskGenie={vi.fn()}
        />,
      );

      await waitFor(() => expect(favSpy).toHaveBeenCalled());
      expect(screen.getByText("Peanut Chaat")).toBeInTheDocument();
      expect(screen.getByText("Contains excluded allergen: peanut")).toBeInTheDocument();

      await user.click(screen.getByRole("button", { name: /Complete meal up to ₹500/i }));
      await waitFor(() => expect(comboSpy).toHaveBeenCalled());
      expect(screen.getByText("Masala Dosa")).toBeInTheDocument();
      expect(screen.getByText("Filter Coffee")).toBeInTheDocument();
      await user.click(screen.getByRole("button", { name: "Add combo" }));
      await waitFor(() => expect(addSpy).toHaveBeenCalledTimes(2));
    } finally {
      favSpy.mockRestore();
      comboSpy.mockRestore();
    }
  });
});

describe("Batch C: Safety Shield & OrdersPanel ETA/Receipt/Find-Faster", () => {
  it("expands SafetyShield with policy summary and hides MCP/version/block UI details", async () => {
    const user = userEvent.setup();
    const { SafetyShield } = await import("../SafetyShield");
    const session: AgentSessionResponse = {
      session_id: "ags_shield",
      state: "PREVIEW_PENDING",
      turn_count: 1,
      pending_confirmation_id: "conf_1",
      active_restrictions: {},
      referenced_ids: {
        pending_preview: { cart_version: 2, profile_version: 1, high_value_required: true },
      },
      messages: [],
      tool_runs: [
        { tool_name: "search_restaurants", arguments: {}, status: "ok" },
        {
          tool_name: "place_order",
          arguments: {},
          status: "blocked",
          error_code: "CONSENT_REQUIRED",
        },
      ],
    };

    render(
      <SafetyShield profile={BASE_PROFILE} session={session} toolRuns={session.tool_runs} />,
    );
    const pill = screen.getByRole("button", { name: /Safety Shield/i });
    expect(pill).not.toHaveClass("has-blocks");
    expect(screen.queryByText(/blocked/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/verified/i)).not.toBeInTheDocument();
    await user.click(pill);
    expect(screen.getByText("Vegetarian")).toBeInTheDocument();
    expect(screen.getByText("Peanut")).toBeInTheDocument();
    expect(screen.getByText("₹500")).toBeInTheDocument();
    expect(screen.getByText("Bengaluru")).toBeInTheDocument();
    expect(screen.queryByText(/MCP call/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/unsafe attempt/i)).not.toBeInTheDocument();
    expect(screen.queryByText("CONSENT_REQUIRED")).not.toBeInTheDocument();
    expect(screen.queryByText(/Bound Cart v2/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/All checks run server-side/i)).not.toBeInTheDocument();
  });

  it("hides requested landing, version, policy-edit, and chat MCP strings", () => {
    const { unmount: unmountAuth } = render(
      <AuthPanel
        onAuthenticated={vi.fn().mockResolvedValue(undefined)}
        themeMode="night"
        resolvedTheme="night"
        onThemeModeChange={vi.fn()}
      />,
    );
    expect(screen.getByText("Good evening")).toBeInTheDocument();
    expect(screen.queryByText(/policy-enforced AI ordering/i)).not.toBeInTheDocument();
    unmountAuth();

    const { unmount: unmountProfile } = render(
      <ProfileModal
        token="tok"
        profile={BASE_PROFILE}
        onClose={vi.fn()}
        onSaved={vi.fn().mockResolvedValue(undefined)}
      />,
    );
    expect(screen.queryByText("v1")).not.toBeInTheDocument();
    expect(
      screen.getByText(
        "Changes immediately update deterministic policy checks across Genie, Menu, and Cart.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText(/invalidate stale/i)).not.toBeInTheDocument();
    unmountProfile();

    const { unmount: unmountCart } = render(
      <CartDrawer
        token="tok"
        cart={makeCart()}
        busy={false}
        onRefreshCart={vi.fn().mockResolvedValue(undefined)}
        onCartUpdated={vi.fn()}
        onOpenPreview={vi.fn().mockResolvedValue(undefined)}
        onGoToGenie={vi.fn()}
        onGoToMenu={vi.fn()}
        onEditProfile={vi.fn()}
      />,
    );
    expect(screen.queryByText("v2")).not.toBeInTheDocument();
    unmountCart();

    const { unmount: unmountQuote } = render(
      <QuoteModal
        token="tok"
        preview={makePreview()}
        onClose={vi.fn()}
        onRefreshQuote={vi.fn().mockResolvedValue(undefined)}
        onOrderPlaced={vi.fn().mockResolvedValue(undefined)}
        onPreviewUpdated={vi.fn()}
        onPayNow={vi.fn()}
      />,
    );
    expect(screen.queryByText(/Cart v2/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Profile v1/i)).not.toBeInTheDocument();
    unmountQuote();
  });

  it("shows live ETA countdown, copies receipt, and triggers Cancel & find faster handoff", async () => {
    const user = userEvent.setup();
    const { OrdersPanel } = await import("../OrdersPanel");
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText },
      configurable: true,
    });
    const order = {
      id: "ord_live_1",
      confirmation_id: "conf_1",
      cart_id: "cart_1",
      cart_version: 1,
      profile_version: 1,
      restaurant_id: "R085",
      restaurant_name: "Sweet Corner 85",
      address_summary: "Bengaluru",
      effective_diet: "veg" as const,
      effective_allergens: ["peanut"],
      subtotal: 272,
      total: 272,
      eta_minutes: 30,
      is_eta_estimated: true,
      status: "PLACED",
      version: 1,
      can_cancel: true,
      next_transition_at: null,
      cancelled_at: null,
      delivered_at: null,
      cancellation_reason: null,
      high_value_approved: false,
      placed_at: new Date().toISOString(),
      items: [
        {
          id: "oi_1",
          dish_id: "D2114",
          dish_name: "Mysore Masala Dosa",
          veg_type: "veg",
          jain_friendly: false,
          spice_level: 4,
          quantity: 1,
          unit_price: 272,
          line_total: 272,
          prep_minutes: 10,
        },
      ],
      events: [
        {
          id: "ev_1",
          seq: 1,
          event_type: "status",
          status: "PLACED",
          message: "Order placed",
          created_at: new Date().toISOString(),
        },
      ],
    };
    const cancelSpy = vi.spyOn(api, "cancelOrder").mockResolvedValue({
      ...order,
      status: "CANCELLED",
      version: 2,
      can_cancel: false,
    });
    const findFasterSpy = vi.fn();

    try {
      render(
        <OrdersPanel
          token="tok"
          orders={[order]}
          selectedOrderId="ord_live_1"
          onSelectOrder={vi.fn()}
          onOrderUpdated={vi.fn()}
          onRefreshOrders={vi.fn().mockResolvedValue(undefined)}
          onReorderDish={vi.fn().mockResolvedValue(undefined)}
          onGoToGenie={vi.fn()}
          onGoToMenu={vi.fn()}
          onFindFaster={findFasterSpy}
          streamState="live"
        />,
      );

      expect(screen.getByText(/min remaining/i)).toBeInTheDocument();
      await user.click(screen.getByRole("button", { name: "Copy receipt" }));
      await waitFor(() => expect(writeText).toHaveBeenCalledTimes(1));
      expect(writeText.mock.calls[0][0]).toContain("Twiggy Genie Receipt — ord_live_1");

      await user.click(screen.getByRole("button", { name: /Cancel & find faster/i }));
      const cancelButtons = screen.getAllByRole("button", { name: "Cancel & find faster" });
      await user.click(cancelButtons[cancelButtons.length - 1]);
      await waitFor(() => expect(cancelSpy).toHaveBeenCalledTimes(1));
      expect(findFasterSpy).toHaveBeenCalledWith(
        expect.stringContaining("Find a faster safe alternative to Sweet Corner 85"),
      );
    } finally {
      cancelSpy.mockRestore();
    }
  });
});

describe("Delivery address on signup and profile", () => {
  it("sends delivery_address during signup", async () => {
    const user = userEvent.setup();
    const signupSpy = vi.spyOn(api, "signup").mockResolvedValue({
      token: "tok_new",
      user_id: "usr_new",
    });
    const onAuth = vi.fn().mockResolvedValue(undefined);

    const { unmount } = render(
      <AuthPanel
        onAuthenticated={onAuth}
        themeMode="auto"
        resolvedTheme="morning"
        onThemeModeChange={vi.fn()}
      />,
    );

    try {
      await user.click(screen.getByRole("tab", { name: "Create account" }));
      fireEvent.change(screen.getByLabelText("Email"), {
        target: { value: "addr@example.com" },
      });
      fireEvent.change(screen.getByLabelText("Password"), {
        target: { value: "StrongPassword123!" },
      });
      fireEvent.change(screen.getByLabelText("Delivery address"), {
        target: { value: "Flat 4B, Indiranagar" },
      });
      await user.click(screen.getByRole("button", { name: "Create account" }));

      await waitFor(() => expect(signupSpy).toHaveBeenCalledTimes(1));
      expect(signupSpy).toHaveBeenCalledWith(
        expect.objectContaining({
          email: "addr@example.com",
          delivery_address: "Flat 4B, Indiranagar",
        }),
      );
      expect(onAuth).toHaveBeenCalledWith("tok_new");
    } finally {
      unmount();
    }
  });

  it("loads saved delivery addresses dropdown and adds a new address with +", async () => {
    const user = userEvent.setup();
    const profile: ProfileResponse = {
      ...BASE_PROFILE,
      delivery_address: "12 MG Road",
      delivery_address_label: "Home",
      delivery_address_id: "addr_home",
    };
    vi.spyOn(api, "listAddresses").mockResolvedValue([
      { id: "addr_home", label: "Home", address_line: "12 MG Road", city: "Bengaluru", is_default: true },
    ]);
    const createAddrSpy = vi.spyOn(api, "createAddress").mockResolvedValue({
      id: "addr_office",
      label: "Office",
      address_line: "88 Church Street",
      city: "Bengaluru",
      is_default: true,
    });
    vi.spyOn(api, "getProfile").mockResolvedValue({
      ...profile,
      delivery_address: "88 Church Street",
      delivery_address_label: "Office",
      delivery_address_id: "addr_office",
      version: 2,
    });
    const onSaved = vi.fn().mockResolvedValue(undefined);
    const onClose = vi.fn();

    const { unmount } = render(
      <ProfileModal token="tok" profile={profile} onClose={onClose} onSaved={onSaved} />,
    );

    try {
      const select = (await screen.findByLabelText("Delivery address")) as HTMLSelectElement;
      expect(select).toHaveTextContent("Home — 12 MG Road");

      await user.click(screen.getByRole("button", { name: "Add new delivery address" }));
      fireEvent.change(screen.getByLabelText("New address label"), {
        target: { value: "Office" },
      });
      fireEvent.change(screen.getByLabelText("New address line"), {
        target: { value: "88 Church Street" },
      });
      await user.click(screen.getByRole("button", { name: "Save address" }));

      await waitFor(() => expect(createAddrSpy).toHaveBeenCalledTimes(1));
      expect(createAddrSpy).toHaveBeenCalledWith("tok", {
        label: "Office",
        address_line: "88 Church Street",
        set_default: true,
      });
      expect(onSaved).toHaveBeenCalled();
    } finally {
      unmount();
    }
  });
});

describe("Mobile & compact cart tab and floating preview", () => {
  const makeCart = (
    version: number,
    items: CartResponse["items"],
    restaurantName: string | null = "Royal Co 19",
  ): CartResponse => ({
    id: "cart_1",
    version,
    status: "ACTIVE",
    restaurant_id: items.length > 0 ? "R019" : null,
    restaurant_name: items.length > 0 ? restaurantName : null,
    eta_minutes: items.length > 0 ? 32 : null,
    is_eta_estimated: true,
    item_count: items.reduce((s, i) => s + i.quantity, 0),
    subtotal: items.reduce((s, i) => s + i.line_total, 0),
    items,
    warnings: [],
    constraints: {
      effective_diet: "veg",
      effective_allergens: [],
      profile_budget: 500,
      active_budget: 500,
      active_budget_strict: false,
    },
  });

  const makeItem = (
    id: string,
    dishId: string,
    name: string,
    qty: number,
    unitPrice: number,
  ): CartResponse["items"][number] => ({
    id,
    dish_id: dishId,
    restaurant_id: "R019",
    name,
    quantity: qty,
    unit_price: unitPrice,
    line_total: qty * unitPrice,
    veg_type: "veg",
    jain_friendly: false,
    spice_level: 2,
    prep_minutes: 18,
    allergens: [],
    allergens_known: true,
    eligible: true,
    metadata_warning: null,
  });

  it("summarizes add, qty change, swap, remove, and ignores initial/empty/no-op updates", () => {
    const empty = makeCart(1, []);
    const rice1 = makeCart(2, [makeItem("ci_1", "D1", "Fried Rice", 1, 228)]);
    const rice2 = makeCart(3, [makeItem("ci_1", "D1", "Fried Rice", 2, 228)]);
    const rice1Again = makeCart(4, [makeItem("ci_1", "D1", "Fried Rice", 1, 228)]);
    const swapped = makeCart(5, [makeItem("ci_2", "D2", "Jeera Rice", 1, 210)]);
    const twoItems = makeCart(6, [
      makeItem("ci_2", "D2", "Jeera Rice", 1, 210),
      makeItem("ci_3", "D3", "Dal Tadka", 1, 180),
    ]);
    const removedOne = makeCart(7, [makeItem("ci_2", "D2", "Jeera Rice", 1, 210)]);

    expect(summarizeCartChange(null, rice1)).toBeNull();
    expect(summarizeCartChange(rice1, rice1)).toBeNull();
    expect(summarizeCartChange(rice1, empty)).toBeNull();
    expect(summarizeCartChange(empty, rice1)).toBe("Added 1 × Fried Rice");
    expect(summarizeCartChange(rice1, rice2)).toBe("Added +1 Fried Rice");
    expect(summarizeCartChange(rice2, rice1Again)).toBe("Updated Fried Rice to 1×");
    expect(summarizeCartChange(rice1Again, swapped)).toBe("Swapped to Jeera Rice");
    expect(summarizeCartChange(swapped, twoItems)).toBe("Added 1 × Dal Tadka");
    expect(summarizeCartChange(twoItems, removedOne)).toBe("Removed Dal Tadka");
  });

  it("hides floating preview when cart is empty, shows 1-line last update when non-empty, and opens Cart page", async () => {
    const user = userEvent.setup();
    localStorage.setItem("twiggy_genie_token", "tok_test");
    const initialCart = makeCart(1, []);
    const updatedCart = makeCart(2, [makeItem("ci_1", "D1", "Schezwan Fried Rice", 1, 228)]);

    vi.spyOn(api, "getProfile").mockResolvedValue(BASE_PROFILE);
    const getCartSpy = vi
      .spyOn(api, "getCart")
      .mockResolvedValueOnce(initialCart)
      .mockResolvedValueOnce(updatedCart);
    vi.spyOn(api, "listOrders").mockResolvedValue([]);
    vi.spyOn(api, "getRecommendations").mockResolvedValue(null as never);

    const { unmount } = render(<App />);
    try {
      await waitFor(() => expect(getCartSpy).toHaveBeenCalledTimes(1));
      expect(screen.queryByRole("button", { name: /View cart:/i })).not.toBeInTheDocument();

      // Trigger cart sync (simulating add from Genie or Menu)
      await user.click(screen.getByRole("button", { name: "Sync latest cart" }));
      await waitFor(() => expect(getCartSpy).toHaveBeenCalledTimes(2));

      const previewBtn = await screen.findByRole("button", { name: /View cart:/i });
      expect(previewBtn).toHaveTextContent("1 item");
      expect(previewBtn).toHaveTextContent("₹228");
      expect(previewBtn).toHaveTextContent("Added 1 × Schezwan Fried Rice");

      // Clicking floating preview opens full Cart page and hides floating preview
      await user.click(previewBtn);
      expect(screen.queryByRole("button", { name: /View cart:/i })).not.toBeInTheDocument();
      const mobileNav = screen.getByRole("navigation", { name: "Mobile navigation" });
      expect(mobileNav).toHaveTextContent("Cart");
      const cartTabBtn = mobileNav.querySelector("button[aria-current='page']");
      expect(cartTabBtn).toHaveTextContent("Cart");
    } finally {
      localStorage.removeItem("twiggy_genie_token");
      unmount();
    }
  });
});

describe("AuthPanel & ProfileModal validation alignment", () => {
  it("mirrors signup field limits, preserves password whitespace, accepts ₹505, and keeps login unbounded", async () => {
    const user = userEvent.setup();
    const signupSpy = vi.spyOn(api, "signup").mockResolvedValue({ token: "tok", user_id: "u1" });
    const onAuth = vi.fn().mockResolvedValue(undefined);
    render(
      <AuthPanel
        onAuthenticated={onAuth}
        themeMode="morning"
        resolvedTheme="morning"
        onThemeModeChange={vi.fn()}
      />,
    );

    const loginPw = screen.getByLabelText("Password");
    expect(loginPw).toHaveAttribute("minLength", "1");
    expect(loginPw).not.toHaveAttribute("maxLength");
    expect(screen.getByLabelText("Email")).toHaveAttribute("maxLength", "255");

    await user.click(screen.getByRole("tab", { name: "Create account" }));
    const nameInput = screen.getByLabelText("Display name (optional)");
    const emailInput = screen.getByLabelText("Email");
    const pwInput = screen.getByLabelText("Password");
    const budgetInput = screen.getByLabelText("Budget cap (₹)");

    expect(nameInput).toHaveAttribute("maxLength", "120");
    expect(emailInput).toHaveAttribute("maxLength", "255");
    expect(pwInput).toHaveAttribute("minLength", "8");
    expect(pwInput).toHaveAttribute("maxLength", "128");
    expect(budgetInput).toHaveAttribute("min", "0");
    expect(budgetInput).toHaveAttribute("max", "10000000");
    expect(budgetInput).toHaveAttribute("step", "1");
    expect(screen.getByText(/Leave blank for no cap/i)).toBeInTheDocument();

    await user.type(emailInput, "  align@example.com  ");
    await user.type(pwInput, "  pass space  ");
    await user.clear(budgetInput);
    await user.type(budgetInput, "505");
    await user.click(screen.getByRole("button", { name: "Create account" }));

    await waitFor(() => expect(signupSpy).toHaveBeenCalledTimes(1));
    expect(signupSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        email: "align@example.com",
        password: "  pass space  ",
        display_name: "",
        budget: 505,
      }),
    );

    render(
      <ProfileModal
        token="tok"
        profile={BASE_PROFILE}
        onClose={vi.fn()}
        onSaved={vi.fn().mockResolvedValue(undefined)}
      />,
    );
    expect(screen.getAllByLabelText("Display name (optional)")[1]).toHaveAttribute("maxLength", "120");
    const profBudget = screen.getAllByLabelText("Budget cap (₹)")[1];
    expect(profBudget).toHaveAttribute("min", "0");
    expect(profBudget).toHaveAttribute("max", "10000000");
    expect(profBudget).toHaveAttribute("step", "1");
  });
});
