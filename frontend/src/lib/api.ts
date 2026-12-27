import type {
  AgentApproveResponse,
  AgentSessionResponse,
  AgentToolRunItem,
  AgentTurnResponse,
  AuthConfigResponse,
  AuthResponse,
  CreateAddressRequest,
  CartResponse,
  DietType,
  EvalTokenRequest,
  GroupCheckoutPreviewResponse,
  GroupDeliveryMode,
  GroupOrderView,
  MenuResponse,
  OrderEventResponse,
  OrderResponse,
  PaymentRequest,
  PaymentTransaction,
  PreviewOrderResponse,
  ProfileResponse,
  ProfileUpdateRequest,
  SavedAddressResponse,
  RecommendationsResponse,
  SearchRestaurantsResponse,
  SignupRequest,
  TimeBucket,
} from "../types/api";
import { parseSseChunk } from "./events";

export class ApiError extends Error {
  status: number;
  code: string | null;
  detail: Record<string, unknown> | null;

  constructor(
    status: number,
    message: string,
    code: string | null = null,
    detail: Record<string, unknown> | null = null,
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.detail = detail;
  }
}

function extractError(status: number, payload: unknown): ApiError {
  if (payload && typeof payload === "object") {
    const rec = payload as Record<string, unknown>;
    const detail = rec.detail;
    if (detail && typeof detail === "object") {
      const d = detail as Record<string, unknown>;
      return new ApiError(
        status,
        typeof d.message === "string" ? d.message : `Request failed (${status})`,
        typeof d.code === "string" ? d.code : null,
        d,
      );
    }
    if (typeof detail === "string") {
      return new ApiError(status, detail, null);
    }
    if (typeof rec.message === "string") {
      return new ApiError(
        status,
        rec.message,
        typeof rec.code === "string" ? rec.code : null,
      );
    }
  }
  return new ApiError(status, `Request failed (${status})`, null);
}

async function request<T>(
  path: string,
  token: string | null,
  init: RequestInit = {},
): Promise<T> {
  const headers = new Headers(init.headers ?? {});
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  if (init.body !== undefined && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const res = await fetch(path, { ...init, headers });
  if (res.status === 204) {
    // Drain empty 204 response stream so Chromium does not emit net::ERR_ABORTED on teardown.
    await res.arrayBuffer();
    return undefined as T;
  }
  let data: unknown = null;
  const text = await res.text();
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = text;
    }
  }
  if (!res.ok) {
    throw extractError(res.status, data);
  }
  return data as T;
}

export const api = {
  signup(body: SignupRequest): Promise<AuthResponse> {
    return request<AuthResponse>("/api/auth/signup", null, {
      method: "POST",
      body: JSON.stringify(body),
    });
  },
  login(email: string, password: string): Promise<AuthResponse> {
    return request<AuthResponse>("/api/auth/login", null, {
      method: "POST",
      body: JSON.stringify({ email, password }),
    });
  },
  getAuthConfig(): Promise<AuthConfigResponse> {
    return request<AuthConfigResponse>("/api/auth/config", null);
  },
  googleAuth(credential: string): Promise<AuthResponse> {
    return request<AuthResponse>("/api/auth/google", null, {
      method: "POST",
      body: JSON.stringify({ credential }),
    });
  },
  linkGoogle(token: string, credential: string): Promise<ProfileResponse> {
    return request<ProfileResponse>("/api/auth/google/link", token, {
      method: "POST",
      body: JSON.stringify({ credential }),
    });
  },
  logout(token: string): Promise<void> {
    return request<void>("/api/auth/logout", token, { method: "POST" });
  },
  evalToken(body: EvalTokenRequest): Promise<{ token: string }> {
    return request<{ token: string }>("/api/eval/token", null, {
      method: "POST",
      body: JSON.stringify(body),
    });
  },
  getProfile(token: string): Promise<ProfileResponse> {
    return request<ProfileResponse>("/api/profile", token);
  },
  updateProfile(token: string, body: ProfileUpdateRequest): Promise<ProfileResponse> {
    return request<ProfileResponse>("/api/profile", token, {
      method: "PUT",
      body: JSON.stringify(body),
    });
  },
  listAddresses(token: string): Promise<SavedAddressResponse[]> {
    return request<SavedAddressResponse[]>("/api/addresses", token);
  },
  createAddress(token: string, body: CreateAddressRequest): Promise<SavedAddressResponse> {
    return request<SavedAddressResponse>("/api/addresses", token, {
      method: "POST",
      body: JSON.stringify(body),
    });
  },
  selectDefaultAddress(token: string, addressId: string): Promise<SavedAddressResponse> {
    return request<SavedAddressResponse>(
      `/api/addresses/${encodeURIComponent(addressId)}/default`,
      token,
      { method: "POST" },
    );
  },
  deleteAddress(token: string, addressId: string): Promise<SavedAddressResponse[]> {
    return request<SavedAddressResponse[]>(
      `/api/addresses/${encodeURIComponent(addressId)}`,
      token,
      { method: "DELETE" },
    );
  },
  searchRestaurants(
    token: string,
    params: {
      city?: string;
      cuisine?: string;
      diet?: DietType;
      query?: string;
      max_price?: number;
      max_eta?: number;
      spicy?: boolean;
      include_closed?: boolean;
      limit?: number;
    } = {},
  ): Promise<SearchRestaurantsResponse> {
    const q = new URLSearchParams();
    if (params.city) q.set("city", params.city);
    if (params.cuisine) q.set("cuisine", params.cuisine);
    if (params.diet) q.set("diet", params.diet);
    if (params.query) q.set("query", params.query);
    if (params.max_price !== undefined) q.set("max_price", String(params.max_price));
    if (params.max_eta !== undefined) q.set("max_eta", String(params.max_eta));
    if (params.spicy) q.set("spicy", "true");
    if (params.include_closed) q.set("include_closed", "true");
    if (params.limit !== undefined) q.set("limit", String(params.limit));
    const qs = q.toString();
    return request<SearchRestaurantsResponse>(`/api/restaurants${qs ? `?${qs}` : ""}`, token);
  },
  getMenu(token: string, restaurantId: string): Promise<MenuResponse> {
    return request<MenuResponse>(`/api/restaurants/${encodeURIComponent(restaurantId)}/menu`, token);
  },
  getCart(token: string): Promise<CartResponse> {
    return request<CartResponse>("/api/cart", token);
  },
  addCartItem(
    token: string,
    body: {
      dish_id: string;
      quantity?: number;
      expected_version?: number;
      replace_restaurant?: boolean;
    },
  ): Promise<CartResponse> {
    return request<CartResponse>("/api/cart/items", token, {
      method: "POST",
      body: JSON.stringify(body),
    });
  },
  updateCartItem(
    token: string,
    itemId: string,
    quantity: number,
    expectedVersion?: number,
  ): Promise<CartResponse> {
    return request<CartResponse>(`/api/cart/items/${encodeURIComponent(itemId)}`, token, {
      method: "PATCH",
      body: JSON.stringify({ quantity, expected_version: expectedVersion }),
    });
  },
  removeCartItem(token: string, itemId: string, expectedVersion?: number): Promise<CartResponse> {
    const qs = expectedVersion !== undefined ? `?expected_version=${expectedVersion}` : "";
    return request<CartResponse>(`/api/cart/items/${encodeURIComponent(itemId)}${qs}`, token, {
      method: "DELETE",
    });
  },
  clearCart(token: string, expectedVersion?: number): Promise<CartResponse> {
    const qs = expectedVersion !== undefined ? `?expected_version=${expectedVersion}` : "";
    return request<CartResponse>(`/api/cart${qs}`, token, {
      method: "DELETE",
    });
  },
  getCartSwapAlternatives(
    token: string,
    itemId: string,
    goal: "cheaper" | "milder" | "faster" = "cheaper",
    limit = 5,
  ): Promise<import("../types/api").CartSwapAlternativesResponse> {
    const qs = new URLSearchParams({ goal, limit: String(limit) });
    return request<import("../types/api").CartSwapAlternativesResponse>(
      `/api/cart/items/${encodeURIComponent(itemId)}/alternatives?${qs.toString()}`,
      token,
    );
  },
  swapCartItem(
    token: string,
    itemId: string,
    newDishId: string,
    quantity?: number,
    expectedVersion?: number,
  ): Promise<CartResponse> {
    return request<CartResponse>(`/api/cart/items/${encodeURIComponent(itemId)}/swap`, token, {
      method: "POST",
      body: JSON.stringify({
        new_dish_id: newDishId,
        quantity,
        expected_version: expectedVersion,
      }),
    });
  },
  previewOrder(token: string, expectedVersion?: number): Promise<PreviewOrderResponse> {
    return request<PreviewOrderResponse>("/api/orders/preview", token, {
      method: "POST",
      body: JSON.stringify({ expected_version: expectedVersion }),
    });
  },
  approveHighValue(token: string, confirmationId: string): Promise<PreviewOrderResponse> {
    return request<PreviewOrderResponse>(
      `/api/orders/confirmations/${encodeURIComponent(confirmationId)}/approve`,
      token,
      { method: "POST" },
    );
  },
  confirmPayment(token: string, payment: PaymentRequest) {
    return request<PaymentTransaction>("/api/payments/confirm", token, {
      method: "POST",
      body: JSON.stringify(payment),
    });
  },
  getPaymentTransaction(token: string, orderId: string) {
    return request<PaymentTransaction>(
      `/api/payments/orders/${encodeURIComponent(orderId)}`, token,
    );
  },
  placeOrder(
    token: string,
    confirmationId: string,
    idempotencyKey?: string,
  ): Promise<OrderResponse> {
    return request<OrderResponse>("/api/orders", token, {
      method: "POST",
      body: JSON.stringify({
        confirmation_id: confirmationId,
        idempotency_key: idempotencyKey,
      }),
    });
  },
  getRecommendations(
    token: string,
    limit = 3,
    timeBucket?: TimeBucket,
  ): Promise<RecommendationsResponse> {
    const qs = new URLSearchParams({ limit: String(limit), include_weather: "true" });
    if (timeBucket) qs.set("time_bucket", timeBucket);
    return request<RecommendationsResponse>(`/api/recommendations?${qs.toString()}`, token);
  },
  listGroups(token: string): Promise<GroupOrderView[]> {
    return request<GroupOrderView[]>("/api/groups", token);
  },
  createGroup(token: string, title: string): Promise<GroupOrderView> {
    return request<GroupOrderView>("/api/groups", token, {
      method: "POST",
      body: JSON.stringify({ title }),
    });
  },
  joinGroup(token: string, inviteToken: string): Promise<GroupOrderView> {
    return request<GroupOrderView>("/api/groups/join", token, {
      method: "POST",
      body: JSON.stringify({ invite_token: inviteToken }),
    });
  },
  getGroup(token: string, groupId: string): Promise<GroupOrderView> {
    return request<GroupOrderView>(`/api/groups/${encodeURIComponent(groupId)}`, token);
  },
  addGroupItem(
    token: string,
    groupId: string,
    dishId: string,
    quantity = 1,
  ): Promise<GroupOrderView> {
    return request<GroupOrderView>(`/api/groups/${encodeURIComponent(groupId)}/items`, token, {
      method: "POST",
      body: JSON.stringify({ dish_id: dishId, quantity }),
    });
  },
  updateGroupItem(
    token: string,
    groupId: string,
    itemId: string,
    quantity: number,
  ): Promise<GroupOrderView> {
    return request<GroupOrderView>(
      `/api/groups/${encodeURIComponent(groupId)}/items/${encodeURIComponent(itemId)}`,
      token,
      {
        method: "PATCH",
        body: JSON.stringify({ quantity }),
      },
    );
  },
  removeGroupItem(
    token: string,
    groupId: string,
    itemId: string,
  ): Promise<GroupOrderView> {
    return request<GroupOrderView>(
      `/api/groups/${encodeURIComponent(groupId)}/items/${encodeURIComponent(itemId)}`,
      token,
      { method: "DELETE" },
    );
  },
  confirmGroupOrder(token: string, groupId: string): Promise<GroupOrderView> {
    return request<GroupOrderView>(`/api/groups/${encodeURIComponent(groupId)}/confirm`, token, {
      method: "POST",
    });
  },
  unconfirmGroupOrder(token: string, groupId: string): Promise<GroupOrderView> {
    return request<GroupOrderView>(`/api/groups/${encodeURIComponent(groupId)}/unconfirm`, token, {
      method: "POST",
    });
  },
  updateGroupDeliveryMode(
    token: string,
    groupId: string,
    deliveryMode: GroupDeliveryMode,
  ): Promise<GroupOrderView> {
    return request<GroupOrderView>(
      `/api/groups/${encodeURIComponent(groupId)}/delivery-mode`,
      token,
      {
        method: "PATCH",
        body: JSON.stringify({ delivery_mode: deliveryMode }),
      },
    );
  },
  previewGroupCheckout(
    token: string,
    groupId: string,
    deliveryMode?: GroupDeliveryMode,
  ): Promise<GroupCheckoutPreviewResponse> {
    return request<GroupCheckoutPreviewResponse>(
      `/api/groups/${encodeURIComponent(groupId)}/checkout-preview`,
      token,
      {
        method: "POST",
        body: JSON.stringify({
          delivery_mode: deliveryMode,
          payment_method: "PAY_ON_DELIVERY",
        }),
      },
    );
  },
  approveGroupCheckout(
    token: string,
    groupId: string,
    confirmationId: string,
  ): Promise<GroupCheckoutPreviewResponse> {
    return request<GroupCheckoutPreviewResponse>(
      `/api/groups/${encodeURIComponent(groupId)}/confirmations/${encodeURIComponent(confirmationId)}/approve`,
      token,
      { method: "POST" },
    );
  },
  checkoutGroup(
    token: string,
    groupId: string,
    confirmationId: string,
    expectedVersion: number,
    deliveryMode?: GroupDeliveryMode,
  ): Promise<OrderResponse> {
    return request<OrderResponse>(
      `/api/groups/${encodeURIComponent(groupId)}/checkout`,
      token,
      {
        method: "POST",
        body: JSON.stringify({
          confirmation_id: confirmationId,
          idempotency_key: confirmationId,
          expected_version: expectedVersion,
          delivery_mode: deliveryMode,
          payment_method: "PAY_ON_DELIVERY",
        }),
      },
    );
  },
  cancelGroup(token: string, groupId: string): Promise<GroupOrderView> {
    return request<GroupOrderView>(`/api/groups/${encodeURIComponent(groupId)}/cancel`, token, {
      method: "POST",
    });
  },
  listOrders(token: string): Promise<OrderResponse[]> {
    return request<OrderResponse[]>("/api/orders", token);
  },
  getOrder(token: string, orderId: string): Promise<OrderResponse> {
    return request<OrderResponse>(`/api/orders/${encodeURIComponent(orderId)}`, token);
  },
  cancelOrder(token: string, orderId: string, reason?: string): Promise<OrderResponse> {
    return request<OrderResponse>(`/api/orders/${encodeURIComponent(orderId)}/cancel`, token, {
      method: "POST",
      body: JSON.stringify({ reason: reason ?? null }),
    });
  },
  createAgentSession(token: string): Promise<AgentSessionResponse> {
    return request<AgentSessionResponse>("/api/agent/sessions", token, { method: "POST" });
  },
  listAgentSessions(
    token: string,
    limit = 20,
  ): Promise<import("../types/api").AgentSessionSummary[]> {
    return request<import("../types/api").AgentSessionSummary[]>(
      `/api/agent/sessions?limit=${limit}`,
      token,
    );
  },
  deleteAgentSession(token: string, sessionId: string): Promise<void> {
    return request<void>(`/api/agent/sessions/${encodeURIComponent(sessionId)}`, token, {
      method: "DELETE",
    });
  },
  listFavorites(token: string): Promise<import("../types/api").FavoriteDishView[]> {
    return request<import("../types/api").FavoriteDishView[]>("/api/favorites", token);
  },
  addFavorite(token: string, dishId: string): Promise<import("../types/api").FavoriteDishView[]> {
    return request<import("../types/api").FavoriteDishView[]>(
      `/api/favorites/${encodeURIComponent(dishId)}`,
      token,
      { method: "POST" },
    );
  },
  removeFavorite(token: string, dishId: string): Promise<void> {
    return request<void>(`/api/favorites/${encodeURIComponent(dishId)}`, token, {
      method: "DELETE",
    });
  },
  getMealCombos(
    token: string,
    params: { max_budget?: number; spicy?: boolean; limit?: number } = {},
  ): Promise<import("../types/api").MealComboResponse> {
    const qs = new URLSearchParams();
    if (params.max_budget !== undefined) qs.set("max_budget", String(params.max_budget));
    if (params.spicy) qs.set("spicy", "true");
    if (params.limit !== undefined) qs.set("limit", String(params.limit));
    const q = qs.toString();
    return request<import("../types/api").MealComboResponse>(
      `/api/recommendations/combo${q ? `?${q}` : ""}`,
      token,
    );
  },
  getAgentSession(token: string, sessionId: string): Promise<AgentSessionResponse> {
    return request<AgentSessionResponse>(
      `/api/agent/sessions/${encodeURIComponent(sessionId)}`,
      token,
    );
  },
  sendAgentMessage(
    token: string,
    sessionId: string,
    message: string,
  ): Promise<AgentTurnResponse> {
    return request<AgentTurnResponse>(
      `/api/agent/sessions/${encodeURIComponent(sessionId)}/messages`,
      token,
      {
        method: "POST",
        body: JSON.stringify({ message }),
      },
    );
  },
  streamAgentMessage(
    token: string,
    sessionId: string,
    message: string,
    callbacks: AgentStreamCallbacks,
    signal?: AbortSignal,
  ): Promise<AgentTurnResponse> {
    return streamAgentTurn(token, sessionId, message, callbacks, signal);
  },
  approveAgentPreview(
    token: string,
    sessionId: string,
    body: {
      confirmation_id: string;
      cart_version: number;
      profile_version: number;
    },
  ): Promise<AgentApproveResponse> {
    return request<AgentApproveResponse>(
      `/api/agent/sessions/${encodeURIComponent(sessionId)}/approve`,
      token,
      {
        method: "POST",
        body: JSON.stringify(body),
      },
    );
  },
};

export interface AgentStreamCallbacks {
  onTurnStarted?: (data: { session_id: string; turn_index: number }) => void;
  onToolCallStarted?: (data: { tool_name: string; turn_index: number }) => void;
  onToolCallCompleted?: (toolRun: AgentToolRunItem) => void;
  onReplyDelta?: (delta: string) => void;
  onReplyReset?: () => void;
}

/**
 * Stream a Genie chat turn over `POST /api/agent/sessions/{id}/messages/stream`
 * using fetch() ReadableStream (Bearer header only, never query params).
 */
async function streamAgentTurn(
  token: string,
  sessionId: string,
  message: string,
  callbacks: AgentStreamCallbacks,
  signal?: AbortSignal,
): Promise<AgentTurnResponse> {
  const url = `/api/agent/sessions/${encodeURIComponent(sessionId)}/messages/stream`;
  const res = await fetch(url, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
      "Content-Type": "application/json",
      Accept: "text/event-stream",
    },
    body: JSON.stringify({ message }),
    signal,
  });
  if (!res.ok || !res.body) {
    let errMsg = `Stream unavailable (${res.status})`;
    let errCode: string | null = null;
    try {
      const payload = (await res.json()) as { detail?: { code?: string; message?: string } | string };
      if (typeof payload.detail === "string") {
        errMsg = payload.detail;
      } else if (payload.detail && typeof payload.detail === "object") {
        errMsg = payload.detail.message ?? errMsg;
        errCode = payload.detail.code ?? null;
      }
    } catch {
      // keep default
    }
    throw new ApiError(res.status, errMsg, errCode);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let completed: AgentTurnResponse | null = null;

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      const parsed = parseSseChunk(buffer, decoder.decode(value, { stream: true }));
      buffer = parsed.rest;
      for (const ev of parsed.events) {
        if (ev.event === "turn_started") {
          callbacks.onTurnStarted?.(
            JSON.parse(ev.data) as { session_id: string; turn_index: number },
          );
        } else if (ev.event === "tool_call_started") {
          callbacks.onToolCallStarted?.(
            JSON.parse(ev.data) as { tool_name: string; turn_index: number },
          );
        } else if (ev.event === "tool_call_completed") {
          const d = JSON.parse(ev.data) as { tool_run: AgentToolRunItem };
          callbacks.onToolCallCompleted?.(d.tool_run);
        } else if (ev.event === "reply_delta") {
          const d = JSON.parse(ev.data) as { delta: string };
          callbacks.onReplyDelta?.(d.delta);
        } else if (ev.event === "reply_reset") {
          callbacks.onReplyReset?.();
        } else if (ev.event === "turn_completed") {
          completed = JSON.parse(ev.data) as AgentTurnResponse;
        } else if (ev.event === "error") {
          const d = JSON.parse(ev.data) as { code?: string; message?: string };
          throw new ApiError(500, d.message ?? "Assistant stream failed.", d.code ?? "STREAM_ERROR");
        }
      }
    }
  } finally {
    reader.releaseLock();
  }

  if (!completed) {
    throw new ApiError(500, "Assistant stream ended before completion.", "STREAM_INCOMPLETE");
  }
  return completed;
}

export interface OrderStreamCallbacks {
  onSnapshot: (order: OrderResponse) => void;
  onEvent: (event: OrderEventResponse) => void;
  onDone: (reason: string) => void;
}

/**
 * Stream owner-scoped order events via fetch() ReadableStream so Bearer token
 * stays in the Authorization header (never exposed in URL query params).
 */
export async function streamOrderEvents(
  token: string,
  orderId: string,
  afterSeq: number,
  callbacks: OrderStreamCallbacks,
  signal: AbortSignal,
): Promise<void> {
  const url = `/api/orders/${encodeURIComponent(orderId)}/stream?after_seq=${encodeURIComponent(String(afterSeq))}&max_seconds=25`;
  const res = await fetch(url, {
    method: "GET",
    headers: {
      Authorization: `Bearer ${token}`,
      Accept: "text/event-stream",
    },
    signal,
  });
  if (!res.ok || !res.body) {
    throw new ApiError(res.status, `Order stream unavailable (${res.status})`, null);
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      const parsed = parseSseChunk(buffer, decoder.decode(value, { stream: true }));
      buffer = parsed.rest;
      for (const ev of parsed.events) {
        if (ev.event === "snapshot") {
          callbacks.onSnapshot(JSON.parse(ev.data) as OrderResponse);
        } else if (ev.event === "order_event") {
          callbacks.onEvent(JSON.parse(ev.data) as OrderEventResponse);
        } else if (ev.event === "done") {
          let reason = "reconnect";
          try {
            const d = JSON.parse(ev.data) as { reason?: string };
            if (d.reason) reason = d.reason;
          } catch {
            // keep default
          }
          callbacks.onDone(reason);
        }
      }
    }
  } finally {
    reader.releaseLock();
  }
}
