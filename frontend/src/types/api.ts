export type DietType = "veg" | "jain" | "eggetarian" | "nonveg";

export interface AuthResponse {
  token: string;
  user_id: string;
  onboarding_required?: boolean;
  google_linked?: boolean;
}

export interface AuthConfigResponse {
  google_enabled: boolean;
  google_client_id: string | null;
}

export interface EvalTokenRequest {
  diet: DietType;
  allergens: string[];
  city: string;
  budget: number | null;
}

export interface SignupRequest {
  email: string;
  password: string;
  display_name: string;
  diet: DietType;
  allergens: string[];
  city: string;
  budget: number | null;
  delivery_address?: string | null;
}

export interface ProfileResponse {
  user_id: string;
  email: string;
  display_name: string;
  diet: DietType;
  allergens: string[];
  city: string;
  budget: number | null;
  delivery_address?: string | null;
  delivery_address_label?: string | null;
  delivery_address_id?: string | null;
  onboarding_required?: boolean;
  google_linked?: boolean;
  version: number;
}

export interface SavedAddressResponse {
  id: string;
  label: string;
  address_line: string | null;
  city: string;
  is_default: boolean;
}

export interface CreateAddressRequest {
  label: string;
  address_line: string;
  set_default?: boolean;
}

export interface ProfileUpdateRequest {
  display_name?: string;
  diet?: DietType;
  allergens?: string[];
  city?: string;
  budget?: number | null;
  delivery_address?: string | null;
  complete_onboarding?: boolean;
  expected_version?: number;
}

export interface DishSummary {
  estimated_checkout_total?: number | null;
  id: string;
  restaurant_id: string;
  name: string;
  veg_type: string;
  jain_friendly: boolean;
  spice_level: number;
  price: number;
  prep_minutes: number;
  eta_minutes: number;
  rating: number;
  allergens: string[];
  allergens_known: boolean;
  eligible: boolean;
  metadata_warning: string | null;
}

export interface RestaurantDiscoveryItem {
  id: string;
  name: string;
  city: string;
  cuisine: string;
  rating: number;
  open_hours: string;
  is_open: boolean;
  price_band: string;
  serving_status?: string;
  closes_at?: string | null;
  opens_at?: string | null;
  minutes_until_close?: number | null;
  minutes_until_open?: number | null;
  closing_warning?: string | null;
  distance_km: number;
  travel_minutes: number;
  min_eta_minutes: number;
  is_eta_estimated: boolean;
  score: number;
  matching_dishes: DishSummary[];
}

export interface SafeAlternativeItem {
  estimated_checkout_total?: number | null;
  dish_id: string;
  restaurant_id: string;
  restaurant_name: string;
  cuisine: string;
  name: string;
  veg_type: string;
  jain_friendly: boolean;
  spice_level: number;
  price: number;
  eta_minutes: number;
  rating: number;
  allergens: string[];
  open_hours?: string;
  serving_status?: string;
  closes_at?: string | null;
  minutes_until_close?: number | null;
  closing_warning?: string | null;
}

export interface SearchRestaurantsResponse {
  city: string;
  eta_basis: string;
  is_eta_estimated: boolean;
  effective_diet: DietType;
  effective_allergens: string[];
  restaurants: RestaurantDiscoveryItem[];
  total_restaurants: number;
  total_dishes: number;
  conflict: string | null;
  message: string | null;
  safe_alternatives?: SafeAlternativeItem[];
  over_budget_matches?: SafeAlternativeItem[];
  relaxed_filters?: string[];
  closed_restaurants?: RestaurantDiscoveryItem[];
}

export type TimeBucket =
  | "late_night"
  | "early_morning"
  | "morning"
  | "afternoon"
  | "evening"
  | "night";

export type WeatherCondition = "rainy" | "hot" | "cool" | "cloudy" | "pleasant";

export interface WeatherSnapshot {
  available: boolean;
  city: string;
  condition: WeatherCondition | null;
  temperature_c: number | null;
  precipitation_mm: number | null;
  weather_code: number | null;
  label: string;
  fetched_at: string | null;
  source: string;
  cached: boolean;
}

export interface DaypartPosterMeta {
  bucket: TimeBucket;
  label: string;
  tagline: string;
}

export interface WeatherPickSuggestion {
  dish_id: string;
  dish_name: string;
  restaurant_id: string;
  restaurant_name: string;
  cuisine: string;
  current_price: number;
  eta_minutes: number;
  rating: number;
  veg_type: string;
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  condition: WeatherCondition;
  reason: string;
}

export interface UsualOrderSuggestion {
  dish_id: string;
  dish_name: string;
  restaurant_id: string;
  restaurant_name: string;
  cuisine: string;
  order_count: number;
  last_ordered_at: string;
  current_price: number;
  eta_minutes: number;
  veg_type: string;
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  prompt_hint: string;
}

export interface TimeOfDaySuggestion {
  dish_id: string;
  dish_name: string;
  restaurant_id: string;
  restaurant_name: string;
  cuisine: string;
  current_price: number;
  eta_minutes: number;
  rating: number;
  veg_type: string;
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  time_bucket: TimeBucket;
  reason: string;
}

export interface RecommendationsResponse {
  has_order_history: boolean;
  total_past_orders: number;
  filtered_out_count: number;
  usual_orders: UsualOrderSuggestion[];
  time_bucket: TimeBucket;
  time_label: string;
  time_tagline: string;
  daypart_catalog: DaypartPosterMeta[];
  time_of_day_picks: TimeOfDaySuggestion[];
  weather?: WeatherSnapshot | null;
  weather_tagline?: string | null;
  weather_picks?: WeatherPickSuggestion[];
}

export type GroupDeliveryMode = "JOINT" | "SOLO";
export type GroupPaymentMethod = "PAY_ON_DELIVERY";

export interface GroupMemberView {
  id: string;
  user_id?: string | null;
  display_label: string;
  is_host: boolean;
  is_me: boolean;
  is_confirmed?: boolean;
  confirmed_at?: string | null;
  restaurant_id?: string | null;
  restaurant_name?: string | null;
  item_count?: number;
  subtotal?: number;
  eta_minutes?: number | null;
  placed_order_id?: string | null;
  joined_at: string;
}

export interface GroupItemView {
  id: string;
  member_id: string;
  member_label: string;
  restaurant_id?: string | null;
  restaurant_name?: string | null;
  dish_id: string;
  dish_name: string;
  quantity: number;
  unit_price: number;
  line_total: number;
  can_remove: boolean;
}

export interface GroupOrderView {
  id: string;
  title: string;
  city: string;
  delivery_mode?: GroupDeliveryMode;
  payment_method?: GroupPaymentMethod;
  restaurant_id: string | null;
  restaurant_name: string | null;
  status: string;
  version: number;
  is_host: boolean;
  my_confirmed?: boolean;
  all_confirmed?: boolean | null;
  member_count?: number | null;
  confirmed_count?: number | null;
  can_place_order?: boolean;
  my_total?: number;
  total: number;
  high_value_required: boolean;
  order_id: string | null;
  expires_at: string;
  invite_token: string | null;
  members: GroupMemberView[];
  items: GroupItemView[];
}

export interface GroupCheckoutPreviewMemberSummary {
  member_id: string;
  user_id: string;
  display_label: string;
  restaurant_name: string;
  item_count: number;
  subtotal: number;
  eta_minutes: number;
  delivery_target: string;
}

export interface GroupCheckoutPreviewResponse {
  confirmation_id: string;
  group_id: string;
  version: number;
  delivery_mode?: GroupDeliveryMode;
  payment_method?: GroupPaymentMethod;
  restaurant_name: string;
  total: number;
  item_count: number;
  eta_minutes: number;
  min_eta_minutes?: number;
  max_eta_minutes?: number;
  member_orders?: GroupCheckoutPreviewMemberSummary[];
  high_value_required: boolean;
  high_value_approved: boolean;
  approval_url?: string | null;
  within_host_budget: boolean;
  host_budget: number | null;
  expires_at: string;
}

export interface RestaurantInfo {
  id: string;
  name: string;
  city: string;
  cuisine: string;
  rating: number;
  open_hours: string;
  is_open: boolean;
  price_band: string;
  distance_km: number | null;
  travel_minutes: number | null;
  is_eta_estimated: boolean;
}

export interface MenuDishItem {
  id: string;
  restaurant_id: string;
  name: string;
  veg_type: string;
  jain_friendly: boolean;
  spice_level: number;
  price: number;
  prep_minutes: number;
  eta_minutes: number | null;
  rating: number;
  allergens: string[];
  allergens_known: boolean;
  eligible: boolean;
  error_code: string | null;
  reason: string | null;
  metadata_warning: string | null;
}

export interface MenuResponse {
  restaurant: RestaurantInfo;
  effective_diet: DietType;
  effective_allergens: string[];
  dishes: MenuDishItem[];
}

export interface CartItemResponse {
  id: string;
  dish_id: string;
  restaurant_id: string;
  name: string;
  veg_type: string;
  jain_friendly: boolean;
  spice_level: number;
  quantity: number;
  unit_price: number;
  line_total: number;
  prep_minutes: number;
  allergens: string[];
  allergens_known: boolean;
  eligible: boolean;
  metadata_warning: string | null;
}

export interface CartConstraintsResponse {
  effective_diet: DietType;
  effective_allergens: string[];
  active_budget: number | null;
  active_budget_strict: boolean;
  profile_budget: number | null;
}

export interface PricingBreakdown {
  delivery_fee: number;
  platform_fee: number;
  tax: number;
  delivery_fee_estimated: boolean;
}

export interface CartResponse {
  total?: number;
  pricing?: PricingBreakdown;
  id: string;
  restaurant_id: string | null;
  restaurant_name: string | null;
  status: string;
  version: number;
  items: CartItemResponse[];
  item_count: number;
  subtotal: number;
  eta_minutes: number | null;
  is_eta_estimated: boolean;
  serving_status?: string | null;
  closing_warning?: string | null;
  constraints: CartConstraintsResponse;
  warnings: string[];
}

export type SwapGoal = "cheaper" | "milder" | "faster";

export interface CartSwapAlternative {
  dish_id: string;
  name: string;
  veg_type: string;
  jain_friendly: boolean;
  spice_level: number;
  price: number;
  prep_minutes: number;
  eta_minutes: number | null;
  allergens: string[];
  price_delta: number;
  spice_delta: number;
  eta_delta: number;
  projected_subtotal: number;
  fits_budget: boolean;
  reason: string;
}

export interface CartSwapAlternativesResponse {
  item_id: string;
  current_dish_id: string;
  current_name: string;
  current_price: number;
  current_spice_level: number;
  current_prep_minutes: number;
  restaurant_id: string;
  restaurant_name: string;
  goal: SwapGoal;
  authorized_budget: number | null;
  current_subtotal: number;
  alternatives: CartSwapAlternative[];
}

export interface PreviewItemSnapshot {
  dish_id: string;
  name: string;
  veg_type: string;
  jain_friendly: boolean;
  spice_level: number;
  quantity: number;
  unit_price: number;
  line_total: number;
  prep_minutes: number;
}

export interface PreviewOrderResponse {
  pricing?: PricingBreakdown | null;
  confirmation_id: string;
  cart_id: string;
  cart_version: number;
  profile_version: number;
  restaurant_id: string;
  restaurant_name: string;
  address_summary: string;
  effective_diet: DietType;
  effective_allergens: string[];
  items: PreviewItemSnapshot[];
  subtotal: number;
  total: number;
  eta_minutes: number;
  is_eta_estimated: boolean;
  high_value_required: boolean;
  high_value_approved: boolean;
  approval_url: string | null;
  status: string;
  expires_at: string;
}

export interface OrderItemResponse {
  id: string;
  dish_id: string;
  dish_name: string;
  veg_type: string;
  jain_friendly: boolean;
  spice_level: number;
  quantity: number;
  unit_price: number;
  line_total: number;
  prep_minutes: number;
}

export interface OrderEventResponse {
  id: string;
  seq: number;
  event_type: string;
  status: string;
  message: string;
  created_at: string;
}

export type PaymentRequest =
  | { source: "CART"; confirmation_id: string }
  | { source: "POD"; order_id: string };

export interface PaymentTransaction {
  id: string;
  source: PaymentRequest["source"];
  mode: "SIMULATED";
  status: "SUCCEEDED" | "REVERSED";
  currency: "INR";
  amount: number;
  created_at: string;
  reversed_at: string | null;
  order: OrderResponse;
}

export interface OrderResponse {
  pricing?: PricingBreakdown | null;
  id: string;
  confirmation_id: string;
  cart_id: string;
  cart_version: number;
  profile_version: number;
  restaurant_id: string;
  restaurant_name: string;
  address_summary: string;
  effective_diet: DietType;
  effective_allergens: string[];
  subtotal: number;
  total: number;
  eta_minutes: number;
  is_eta_estimated: boolean;
  status: string;
  version: number;
  can_cancel: boolean;
  next_transition_at: string | null;
  cancelled_at: string | null;
  delivered_at: string | null;
  cancellation_reason: string | null;
  high_value_approved: boolean;
  payment_method?: string;
  payment_status?: "DUE" | "VOID" | "COLLECTION_UNVERIFIED" | "PAID" | "REVERSED" | null;
  balance_due?: number | null;
  can_pay_now?: boolean;
  delivery_mode?: GroupDeliveryMode | null;
  group_order_id?: string | null;
  placed_at: string;
  items: OrderItemResponse[];
  events: OrderEventResponse[];
}

export interface AgentMessageItem {
  id: string;
  turn_index: number;
  role: string;
  content: string;
  tool_call_id?: string | null;
}

export interface AgentToolRunItem {
  id?: string;
  turn_index?: number;
  tool_name: string;
  arguments: Record<string, unknown>;
  status: string;
  result?: Record<string, unknown>;
  error_code?: string | null;
  latency_ms?: number | null;
  provider?: string | null;
  model?: string | null;
}

export interface AgentStreamEvent {
  type: string;
  [key: string]: unknown;
}

export interface AgentSessionResponse {
  session_id: string;
  state: string;
  turn_count: number;
  pending_confirmation_id: string | null;
  active_restrictions: Record<string, unknown>;
  referenced_ids: Record<string, unknown>;
  messages: AgentMessageItem[];
  tool_runs: AgentToolRunItem[];
}

export interface AgentTurnErrorObject {
  error_kind?: string;
  provider?: string;
  model?: string;
  status_code?: number | null;
  latency_ms?: number | null;
  message?: string;
}

export interface AgentTurnResponse {
  session_id: string;
  turn_index: number;
  state: string;
  reply: string;
  pending_confirmation_id: string | null;
  active_restrictions: Record<string, unknown>;
  referenced_ids: Record<string, unknown>;
  tool_runs: AgentToolRunItem[];
  events: AgentStreamEvent[];
  terminated_reason: string | null;
  error: string | AgentTurnErrorObject | null;
}

export interface AgentApproveResponse {
  session_id: string;
  state: string;
  requires_second_approval: boolean;
  confirmation_id?: string;
  order?: OrderResponse;
  events: AgentStreamEvent[];
}

export interface AgentSessionSummary {
  session_id: string;
  title: string;
  state: string;
  turn_count: number;
  pending_confirmation_id: string | null;
  has_order: boolean;
  created_at: string | null;
  updated_at: string | null;
}

export interface FavoriteDishView {
  dish_id: string;
  restaurant_id: string;
  restaurant_name: string;
  cuisine: string;
  city: string;
  name: string;
  veg_type: string;
  jain_friendly: boolean;
  spice_level: number;
  price: number;
  eta_minutes: number | null;
  allergens: string[];
  eligible: boolean;
  block_reason: string | null;
  saved_at: string;
}

export interface ComboDishItem {
  dish_id: string;
  name: string;
  role: string;
  veg_type: string;
  jain_friendly: boolean;
  spice_level: number;
  price: number;
  prep_minutes: number;
  allergens: string[];
}

export interface MealComboView {
  restaurant_id: string;
  restaurant_name: string;
  cuisine: string;
  total: number;
  budget_remaining: number;
  eta_minutes: number | null;
  items: ComboDishItem[];
  summary: string;
}

export interface MealComboResponse {
  city: string;
  budget_cap: number;
  combos: MealComboView[];
}
