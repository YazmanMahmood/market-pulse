/**
 * API client.
 *
 * The access token is held in a module variable, never in localStorage or a
 * cookie: script-readable storage turns any XSS into a stolen session, and
 * the refresh token is httpOnly so script cannot reach it at all.
 */

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

const CSRF_COOKIE = "mp_csrf";
const CSRF_HEADER = "X-CSRF-Token";
const REFRESH_PATH = "/api/v1/auth/refresh";

let accessToken: string | null = null;

export function setAccessToken(token: string | null): void {
  accessToken = token;
}

export function getAccessToken(): string | null {
  return accessToken;
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

export interface User {
  id: string;
  email: string;
  full_name: string | null;
  created_at: string;
  last_login_at: string | null;
}

interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
  user: User;
}

function readCookie(name: string): string | null {
  if (typeof document === "undefined") return null;
  const match = document.cookie.match(new RegExp(`(?:^|; )${name}=([^;]*)`));
  return match ? decodeURIComponent(match[1]) : null;
}

/**
 * In-flight refresh, shared by every caller.
 *
 * The server rotates refresh tokens and treats a replayed one as theft by
 * revoking every session. Two parallel 401s must therefore not each call
 * /refresh — the second would present a token the first already rotated and
 * log the user out of everything. All callers await the same promise.
 */
let refreshInFlight: Promise<boolean> | null = null;

async function refreshSession(): Promise<boolean> {
  refreshInFlight ??= (async () => {
    try {
      const csrf = readCookie(CSRF_COOKIE);
      const response = await fetch(`${API_BASE}${REFRESH_PATH}`, {
        method: "POST",
        credentials: "include",
        headers: csrf ? { [CSRF_HEADER]: csrf } : {},
      });
      if (!response.ok) {
        setAccessToken(null);
        return false;
      }
      const body = (await response.json()) as TokenResponse;
      setAccessToken(body.access_token);
      return true;
    } catch {
      setAccessToken(null);
      return false;
    } finally {
      // Cleared on the next tick so concurrent callers all observe this run.
      queueMicrotask(() => {
        refreshInFlight = null;
      });
    }
  })();

  return refreshInFlight;
}

interface RequestOptions {
  method?: "GET" | "POST" | "PATCH" | "PUT" | "DELETE";
  body?: unknown;
  /** Internal: prevents an infinite refresh loop. */
  retryOnUnauthorized?: boolean;
}

export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = "GET", body, retryOnUnauthorized = true } = options;

  const headers = new Headers();
  if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);
  if (body !== undefined) headers.set("Content-Type", "application/json");

  // Cookie-authenticated, state-changing requests need the double-submit
  // token. Harmless on bearer-authenticated calls.
  if (method !== "GET") {
    const csrf = readCookie(CSRF_COOKIE);
    if (csrf) headers.set(CSRF_HEADER, csrf);
  }

  const response = await fetch(`${API_BASE}${path}`, {
    method,
    headers,
    credentials: "include",
    body: body === undefined ? undefined : JSON.stringify(body),
  });

  if (response.status === 401 && retryOnUnauthorized && path !== REFRESH_PATH) {
    if (await refreshSession()) {
      return apiRequest<T>(path, { ...options, retryOnUnauthorized: false });
    }
  }

  if (response.status === 204) {
    return undefined as T;
  }

  const payload: unknown = await response.json().catch(() => null);

  if (!response.ok) {
    const error =
      payload && typeof payload === "object" && "error" in payload
        ? (payload as { error: { code?: string; message?: string } }).error
        : null;
    throw new ApiError(
      response.status,
      error?.code ?? "request_failed",
      error?.message ?? describeStatus(response.status),
    );
  }

  return payload as T;
}

function describeStatus(status: number): string {
  if (status === 422) return "Please check the details you entered.";
  if (status >= 500) return "Something went wrong. Please try again.";
  return "Request failed.";
}

export const auth = {
  async signup(email: string, password: string, fullName?: string): Promise<TokenResponse> {
    const body = await apiRequest<TokenResponse>("/api/v1/auth/signup", {
      method: "POST",
      body: { email, password, full_name: fullName || null },
    });
    setAccessToken(body.access_token);
    return body;
  },

  async login(email: string, password: string): Promise<TokenResponse> {
    const body = await apiRequest<TokenResponse>("/api/v1/auth/login", {
      method: "POST",
      body: { email, password },
    });
    setAccessToken(body.access_token);
    return body;
  },

  async logout(): Promise<void> {
    try {
      await apiRequest<{ message: string }>("/api/v1/auth/logout", { method: "POST" });
    } finally {
      setAccessToken(null);
    }
  },

  me(): Promise<User> {
    return apiRequest<User>("/api/v1/auth/me");
  },

  /** Restore a session on page load from the httpOnly refresh cookie. */
  async restore(): Promise<User | null> {
    if (!(await refreshSession())) return null;
    try {
      return await auth.me();
    } catch {
      return null;
    }
  },
};

// --- Catalog & business -----------------------------------------------------

export interface Subcategory {
  key: string;
  label: string;
  label_ur: string | null;
}

export interface KeyInput {
  key: string;
  label: string;
  label_ur: string | null;
  unit: string;
  default_selected: boolean;
  keyword_count: number;
}

export interface EventType {
  key: string;
  label: string;
  phrase_count: number;
}

export interface Category {
  key: string;
  label: string;
  label_ur: string | null;
  description: string;
  subcategories: Subcategory[];
  key_inputs: KeyInput[];
  event_types: EventType[];
  entity_count: number;
  keyword_count: number;
}

export interface Province {
  key: string;
  label: string;
  label_ur: string | null;
}

export interface City extends Province {
  province: string;
}

export interface Catalog {
  version: string;
  categories: Category[];
  regions: { provinces: Province[]; cities: City[] };
}

export type BusinessSize = "micro" | "small" | "medium" | "large";

export interface BusinessInput {
  key: string;
  label: string;
  is_custom: boolean;
}

export interface Business {
  id: string;
  name: string;
  category_key: string;
  subcategory_key: string | null;
  city_key: string;
  size: BusinessSize;
  region_keys: string[];
  inputs: BusinessInput[];
  onboarding_completed: boolean;
  config_version: string | null;
  created_at: string;
}

export interface BusinessDraft {
  name: string;
  category_key: string;
  subcategory_key: string | null;
  city_key: string;
  region_keys: string[];
  inputs: BusinessInput[];
  size: BusinessSize;
}

export const catalog = {
  get(): Promise<Catalog> {
    return apiRequest<Catalog>("/api/v1/catalog");
  },
};

export const businesses = {
  create(draft: BusinessDraft): Promise<Business> {
    return apiRequest<Business>("/api/v1/businesses", { method: "POST", body: draft });
  },

  /** Resolves to null when onboarding has not happened yet. */
  async mine(): Promise<Business | null> {
    try {
      return await apiRequest<Business>("/api/v1/businesses/me");
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 404) return null;
      throw caught;
    }
  },

  update(patch: Partial<BusinessDraft>): Promise<Business> {
    return apiRequest<Business>("/api/v1/businesses/me", { method: "PATCH", body: patch });
  },
};

// ---------------------------------------------------------------------------
// Intelligence
//
// Three fields travel with every insight and the UI is required to respect
// them: `origin` (live vs sample — anything not live is badged), `producer`
// (which analyser wrote it) and `evidence` (the sources behind it). An item
// with no evidence has no provenance and must not be rendered as a finding.
// ---------------------------------------------------------------------------

export type InsightCategory =
  | "opportunity"
  | "risk"
  | "market_trend"
  | "regulatory_update"
  | "competitor_update"
  | "cost_change"
  | "industry_intel";

export type ImpactLevel = "low" | "medium" | "high" | "critical";
export type DataOrigin = "live" | "sample";

export interface Evidence {
  source_name: string;
  source_domain: string | null;
  url: string | null;
  title: string | null;
  published_at: string | null;
  reference: string | null;
}

export interface MatchReason {
  kind: string;
  detail: string;
}

export type ImpactDirection =
  | "cost_up"
  | "cost_down"
  | "demand_up"
  | "demand_down"
  | "neutral"
  | "unclear";

export type MagnitudeBand =
  | "negligible"
  | "small"
  | "moderate"
  | "large"
  | "unquantifiable";

export interface FinancialImpact {
  direction: ImpactDirection;
  magnitude_band: MagnitudeBand;
  /** Null unless the article carried figures supporting a range. */
  revenue_change_pct_low: number | null;
  revenue_change_pct_high: number | null;
  basis: string;
  assumptions: string[];
}

export interface RecommendedAction {
  action: string;
  rationale: string | null;
  urgency: "now" | "this_week" | "this_month" | "monitor" | null;
}

export interface Insight {
  id: string;
  category: InsightCategory;
  title: string;
  summary: string;
  why_it_matters: string | null;
  impact_level: ImpactLevel;
  /** Rule-match strength in 0..1 — not a probability that anything happens. */
  confidence: number | null;
  source_name: string;
  source_url: string | null;
  published_at: string | null;
  category_key: string | null;
  /**
   * The cross-industry business event. Null when the classifier could not
   * place the story, which is honest for a background piece and renders as
   * no badge rather than as "other".
   */
  event_taxonomy_key: string | null;
  event_taxonomy_label: string | null;
  region_keys: string[];
  input_keys: string[];
  opportunity_deadline: string | null;
  opportunity_reference: string | null;
  /** Null unless the source published a figure. Never estimated. */
  estimated_value_pkr: number | null;
  financial_impact_note: string | null;
  /**
   * The analyst's estimate. Null on every rules-produced row. This is
   * inferred, not collected — it is rendered apart from `evidence` and
   * always carries its assumptions.
   */
  financial_impact: FinancialImpact | null;
  recommended_actions: RecommendedAction[];
  evidence: Evidence[];
  origin: DataOrigin;
  producer: string;
  created_at: string;
}

export interface FeedItem {
  insight: Insight;
  relevance: number;
  reasons: MatchReason[];
  read_at: string | null;
  dismissed_at: string | null;
}

export interface FeedPage {
  items: FeedItem[];
  total: number;
  limit: number;
  offset: number;
}

export interface IndicatorPoint {
  observed_on: string;
  value: number;
  origin: DataOrigin;
}

export interface Indicator {
  key: string;
  label: string;
  label_ur: string | null;
  kind: string;
  unit: string;
  source_name: string;
  source_url: string | null;
  /** False when no collector can reach the source: show "integration pending". */
  is_live: boolean;
  latest: IndicatorPoint | null;
  previous: IndicatorPoint | null;
  change_absolute: number | null;
  change_percent: number | null;
  /** Oldest first, ready to plot. Empty when nothing has been collected. */
  series: IndicatorPoint[];
  last_updated: string | null;
}

export interface SourceStatus {
  key: string;
  name: string;
  domain: string;
  enabled: boolean;
  last_fetched_at: string | null;
  last_status: number | null;
  consecutive_failures: number;
  article_count: number;
}

export interface CategoryCount {
  category: InsightCategory;
  count: number;
}

export interface Dashboard {
  business_name: string;
  category_key: string;
  city_key: string;
  unread_count: number;
  counts_by_category: CategoryCount[];
  top_items: FeedItem[];
  indicators: Indicator[];
  articles_collected: number;
  insights_available: number;
  last_collection_at: string | null;
  live_indicator_count: number;
  pending_indicator_count: number;
}

function query(params: Record<string, string | number | boolean | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== "") search.set(key, String(value));
  }
  const rendered = search.toString();
  return rendered ? `?${rendered}` : "";
}

export const intelligence = {
  dashboard(): Promise<Dashboard> {
    return apiRequest<Dashboard>("/api/v1/intelligence/dashboard");
  },

  feed(options: {
    category?: InsightCategory;
    includeDismissed?: boolean;
    limit?: number;
    offset?: number;
  } = {}): Promise<FeedPage> {
    return apiRequest<FeedPage>(
      `/api/v1/intelligence/feed${query({
        category: options.category,
        include_dismissed: options.includeDismissed,
        limit: options.limit,
        offset: options.offset,
      })}`,
    );
  },

  opportunities(
    options: { region?: string; openOnly?: boolean; limit?: number; offset?: number } = {},
  ): Promise<FeedPage> {
    return apiRequest<FeedPage>(
      `/api/v1/intelligence/opportunities${query({
        region: options.region,
        open_only: options.openOnly,
        limit: options.limit,
        offset: options.offset,
      })}`,
    );
  },

  risks(options: { limit?: number; offset?: number } = {}): Promise<FeedPage> {
    return apiRequest<FeedPage>(`/api/v1/intelligence/risks${query({ ...options })}`);
  },

  indicators(): Promise<Indicator[]> {
    return apiRequest<Indicator[]>("/api/v1/intelligence/market/indicators");
  },

  sources(): Promise<SourceStatus[]> {
    return apiRequest<SourceStatus[]>("/api/v1/intelligence/sources");
  },

  dismiss(insightId: string): Promise<FeedItem> {
    return apiRequest<FeedItem>(`/api/v1/intelligence/insights/${insightId}/dismiss`, {
      method: "POST",
    });
  },
};

// --- Construction prices ----------------------------------------------------

export type PriceMovement = "increased" | "decreased" | "unchanged" | "new_record";

export type PriceType =
  | "manufacturer_list"
  | "market_rate"
  | "aggregated_range"
  | "government_schedule"
  | "supplier_quote"
  | "rental_rate";

export type PriceVerification = "primary" | "aggregator" | "unverified";

export interface PriceProduct {
  id: string;
  category: string;
  name: string;
  brand: string | null;
  specification: string | null;
  unit: string;
  city: string;
}

export interface PriceObservation {
  id: string;
  price: number;
  /** Both ends of a published band; null when the source quoted one figure. */
  price_low: number | null;
  price_high: number | null;
  currency: string;
  price_type: PriceType;
  verification: PriceVerification;
  supplier: string | null;
  source_name: string;
  source_url: string;
  /** Who the source itself credits for the figure. */
  upstream_attribution: string | null;
  published_on: string | null;
  /** Exactly what the source printed, e.g. "Oct 2026" with no day. */
  published_text: string | null;
  collected_at: string;
  previous_price: number | null;
  previous_observed_at: string | null;
  price_difference: number | null;
  percent_change: number | null;
  movement: PriceMovement;
}

export interface PriceRow {
  product: PriceProduct;
  latest: PriceObservation;
  observation_count: number;
}

export interface PricePage {
  items: PriceRow[];
  total: number;
  limit: number;
  offset: number;
}

export interface PriceFacets {
  categories: string[];
  cities: string[];
  brands: string[];
  sources: string[];
}

export interface PriceOverview {
  summary: {
    increased: number;
    decreased: number;
    unchanged: number;
    new_record: number;
    products: number;
    observations: number;
    last_collected_at: string | null;
  };
  top_increases: PriceRow[];
  top_decreases: PriceRow[];
  recently_updated: PriceRow[];
}

export interface PriceHistory {
  product: PriceProduct;
  observations: PriceObservation[];
}

export interface BrandComparison {
  category: string;
  unit: string;
  rows: PriceRow[];
}

export interface CityComparison {
  city: string;
  product_name: string;
  unit: string;
  price: number;
  source_name: string;
  collected_at: string;
}

export const prices = {
  list(
    options: {
      category?: string;
      city?: string;
      brand?: string;
      source?: string;
      movement?: PriceMovement;
      since?: string;
      until?: string;
      search?: string;
      limit?: number;
      offset?: number;
    } = {},
  ): Promise<PricePage> {
    return apiRequest<PricePage>(`/api/v1/prices${query({ ...options })}`);
  },

  overview(limit = 5): Promise<PriceOverview> {
    return apiRequest<PriceOverview>(`/api/v1/prices/overview${query({ limit })}`);
  },

  facets(): Promise<PriceFacets> {
    return apiRequest<PriceFacets>("/api/v1/prices/facets");
  },

  history(productId: string): Promise<PriceHistory> {
    return apiRequest<PriceHistory>(`/api/v1/prices/${productId}/history`);
  },

  compareBrands(category: string, unit?: string): Promise<BrandComparison> {
    return apiRequest<BrandComparison>(
      `/api/v1/prices/compare/brands${query({ category, unit })}`,
    );
  },

  compareCities(category: string): Promise<CityComparison[]> {
    return apiRequest<CityComparison[]>(`/api/v1/prices/compare/cities${query({ category })}`);
  },
};

// --- Project announcements & competitors ------------------------------------

export type ProjectStatus =
  | "announced"
  | "proposed"
  | "approved"
  | "tendered"
  | "under_construction"
  | "completed"
  | "unknown";

export type BusinessImpact = "positive" | "negative" | "mixed" | "neutral";

export interface Project {
  id: string;
  title: string;
  organisation: string | null;
  summary: string;
  project_category: string | null;
  city_key: string | null;
  region_keys: string[];
  status: ProjectStatus;
  announced_on: string | null;
  /** Present only when the report stated a figure. Never currency-converted. */
  investment_amount: number | null;
  investment_currency: string | null;
  investment_text: string | null;
  size_text: string | null;
  timeline_text: string | null;
  source_name: string;
  source_url: string;
  origin: DataOrigin;
  producer: string;
  created_at: string;
}

export interface ProjectImpact {
  id: string;
  impact: BusinessImpact;
  impact_level: ImpactLevel;
  reasoning: string;
  affected_operations: string[];
  opportunities: string[];
  risks: string[];
  recommended_actions: RecommendedAction[];
  confidence: number | null;
  producer: string;
  created_at: string;
}

export interface ProjectWithImpact {
  project: Project;
  /** Null until the analyst has assessed this project for this business. */
  impact: ProjectImpact | null;
}

export interface ProjectPage {
  items: ProjectWithImpact[];
  total: number;
  limit: number;
  offset: number;
}

export interface ProjectSummary {
  total: number;
  by_status: Record<string, number>;
  opportunities: number;
  threats: number;
  mixed: number;
  neutral: number;
  assessed: number;
}

export interface CompetitorMention {
  id: string;
  matched_text: string;
  context: string | null;
  article_title: string | null;
  article_url: string | null;
  source_name: string | null;
  published_at: string | null;
}

export interface Competitor {
  id: string;
  name: string;
  discovery_source: "osm" | "manual";
  city_key: string | null;
  category_key: string | null;
  address: string | null;
  confirmed: boolean;
  dismissed: boolean;
  mention_count: number;
  created_at: string;
}

export interface CompetitorDetail {
  competitor: Competitor;
  mentions: CompetitorMention[];
}

export const projects = {
  list(
    options: {
      status?: ProjectStatus;
      category?: string;
      city?: string;
      impact?: BusinessImpact;
      limit?: number;
      offset?: number;
    } = {},
  ): Promise<ProjectPage> {
    return apiRequest<ProjectPage>(`/api/v1/projects${query({ ...options })}`);
  },

  summary(): Promise<ProjectSummary> {
    return apiRequest<ProjectSummary>("/api/v1/projects/summary");
  },

  get(id: string): Promise<ProjectWithImpact> {
    return apiRequest<ProjectWithImpact>(`/api/v1/projects/${id}`);
  },
};

export const competitors = {
  list(includeDismissed = false): Promise<Competitor[]> {
    return apiRequest<Competitor[]>(
      `/api/v1/competitors${query({ include_dismissed: includeDismissed })}`,
    );
  },

  add(payload: {
    name: string;
    city_key?: string;
    category_key?: string;
    address?: string;
  }): Promise<Competitor> {
    return apiRequest<Competitor>("/api/v1/competitors", {
      method: "POST",
      // `apiRequest` serialises the body itself; stringifying here as well
      // posts a JSON *string* where the endpoint expects an object, and the
      // request fails validation.
      body: payload,
    });
  },

  get(id: string): Promise<CompetitorDetail> {
    return apiRequest<CompetitorDetail>(`/api/v1/competitors/${id}`);
  },

  dismiss(id: string): Promise<Competitor> {
    return apiRequest<Competitor>(`/api/v1/competitors/${id}/dismiss`, { method: "POST" });
  },
};

// ---------------------------------------------------------------------------
// AI layer
//
// Two shapes travel with every finding and the UI is required to keep them
// apart: `facts`, copied from a row the backend actually retrieved, and
// `interpretation`, written by the model from those facts and the business
// profile. They arrive as separate objects so a component cannot render one
// as the other by accident.
// ---------------------------------------------------------------------------

export type FindingStance = "opportunity" | "threat" | "mixed" | "neutral";
export type RunStatus = "running" | "completed" | "skipped" | "failed";

export interface OnboardingTurn {
  session_id: string;
  reply: string;
  suggestions: string[];
  collected: Record<string, unknown>;
  skipped: string[];
  missing: string[];
  completeness: number;
  ready: boolean;
  can_complete: boolean;
  turns: number;
}

export interface OnboardingMessage {
  role: "user" | "assistant";
  content: string;
  at?: string;
}

export interface OnboardingState {
  session_id: string;
  status: string;
  messages: OnboardingMessage[];
  collected: Record<string, unknown>;
  skipped: string[];
  missing: string[];
  completeness: number;
  can_complete: boolean;
  turns: number;
}

export interface OnboardingResult {
  business_id: string;
  name: string;
  category_key: string;
  city_key: string;
  catalog_mapped: boolean;
  config_version: number | null;
  config_generated: boolean;
  note: string | null;
}

export interface BusinessProfile {
  business_id: string;
  industry: string | null;
  sub_industry: string | null;
  description: string | null;
  operating_cities: string[];
  operating_regions: string[];
  products_services: string[];
  suppliers: string[];
  competitors: string[];
  major_expenses: string[];
  risks: string[];
  goals: string[];
  market_dependencies: string[];
  revenue_range: string | null;
  historical_revenue: string[];
  category_key: string | null;
  category_confidence: number | null;
  category_rationale: string | null;
  skipped_fields: string[];
  completeness: number;
  producer: string;
  model: string | null;
  updated_at: string | null;
}

export interface WatchedItem {
  name: string;
  reason: string;
}

export interface IntelligencePlan {
  summary: string;
  industry_categories: string[];
  commodities: WatchedItem[];
  competitors: WatchedItem[];
  government_departments: WatchedItem[];
  news_sources: WatchedItem[];
  economic_indicators: WatchedItem[];
  regulatory_changes: WatchedItem[];
  project_categories: WatchedItem[];
  tender_categories: WatchedItem[];
  threats: WatchedItem[];
  opportunities: WatchedItem[];
  geographical_regions: string[];
  monitoring_frequency_hours: number;
  monitoring_frequency_reason: string;
  search_terms: string[];
  priority: "low" | "normal" | "high";
}

export interface IntelligenceConfig {
  id: string;
  version: number;
  is_active: boolean;
  payload: IntelligencePlan;
  category_keys: string[];
  region_keys: string[];
  monitoring_frequency_hours: number;
  producer: string;
  model: string | null;
  created_at: string;
}

export interface FindingFacts {
  what_happened: string;
  who_announced: string | null;
  happened_on: string | null;
  source_name: string;
  source_url: string;
  evidence: { kind?: string; url?: string; title?: string; tool?: string }[];
}

export interface FindingInterpretation {
  industry: string | null;
  affected_cities: string[];
  why_it_matters: string;
  positive_impact: string | null;
  negative_impact: string | null;
  recommended_action: string | null;
  assumptions: string[];
  stance: FindingStance;
  impact_level: ImpactLevel;
  confidence: number | null;
  producer: string;
  model: string | null;
}

export interface Finding {
  id: string;
  facts: FindingFacts;
  interpretation: FindingInterpretation;
  created_at: string;
  read_at: string | null;
  dismissed_at: string | null;
}

export interface FindingPage {
  items: Finding[];
  total: number;
  limit: number;
  offset: number;
}

export interface IntelligenceRun {
  id: string;
  status: RunStatus;
  trigger: string;
  started_at: string;
  finished_at: string | null;
  tool_calls: number;
  rows_returned: number;
  findings_created: number;
  findings_rejected: number;
  duplicates_skipped: number;
  prompt_tokens: number;
  completion_tokens: number;
  note: string | null;
}

export interface AIToolCall {
  id: string;
  name: string;
  arguments: Record<string, unknown>;
  ok: boolean;
  result_count: number;
  duration_ms: number;
  error: string | null;
  created_at: string;
}

export interface AIStatus {
  llm_enabled: boolean;
  has_profile: boolean;
  has_config: boolean;
  config_version: number | null;
  monitoring_frequency_hours: number | null;
  findings_total: number;
  unread_findings: number;
  last_run_at: string | null;
  last_run_status: RunStatus | null;
  last_run_note: string | null;
}

export const ai = {
  startOnboarding(): Promise<OnboardingState> {
    return apiRequest<OnboardingState>("/api/v1/ai/onboarding/start", { method: "POST" });
  },

  sendOnboardingMessage(message: string): Promise<OnboardingTurn> {
    return apiRequest<OnboardingTurn>("/api/v1/ai/onboarding/message", {
      method: "POST",
      body: { message },
    });
  },

  completeOnboarding(): Promise<OnboardingResult> {
    return apiRequest<OnboardingResult>("/api/v1/ai/onboarding/complete", { method: "POST" });
  },

  /** Resolves to null when this business was set up through the form. */
  async profile(): Promise<BusinessProfile | null> {
    try {
      return await apiRequest<BusinessProfile>("/api/v1/ai/profile");
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 404) return null;
      throw caught;
    }
  },

  updateProfile(patch: Partial<BusinessProfile>): Promise<BusinessProfile> {
    return apiRequest<BusinessProfile>("/api/v1/ai/profile", { method: "PATCH", body: patch });
  },

  /** Resolves to null before the first configuration has been generated. */
  async config(): Promise<IntelligenceConfig | null> {
    try {
      return await apiRequest<IntelligenceConfig>("/api/v1/ai/config");
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 404) return null;
      throw caught;
    }
  },

  regenerateConfig(): Promise<IntelligenceConfig> {
    return apiRequest<IntelligenceConfig>("/api/v1/ai/config/regenerate", { method: "POST" });
  },

  findings(options: { stance?: string; limit?: number; offset?: number } = {}): Promise<FindingPage> {
    return apiRequest<FindingPage>(
      `/api/v1/ai/findings${query({
        stance: options.stance,
        limit: options.limit,
        offset: options.offset,
      })}`,
    );
  },

  finding(id: string): Promise<Finding> {
    return apiRequest<Finding>(`/api/v1/ai/findings/${id}`);
  },

  dismissFinding(id: string): Promise<Finding> {
    return apiRequest<Finding>(`/api/v1/ai/findings/${id}/dismiss`, { method: "POST" });
  },

  runs(): Promise<IntelligenceRun[]> {
    return apiRequest<IntelligenceRun[]>("/api/v1/ai/runs");
  },

  toolCalls(limit = 25): Promise<AIToolCall[]> {
    return apiRequest<AIToolCall[]>(`/api/v1/ai/tool-calls${query({ limit })}`);
  },

  monitor(force = false): Promise<IntelligenceRun> {
    return apiRequest<IntelligenceRun>(`/api/v1/ai/monitor${query({ force })}`, {
      method: "POST",
    });
  },

  status(): Promise<AIStatus> {
    return apiRequest<AIStatus>("/api/v1/ai/status");
  },
};

// ---------------------------------------------------------------------------
// Social intelligence
//
// `SocialPlatform.collectable` is the field the UI must respect. Most major
// platforms prohibit automated collection in their terms, so they arrive with
// `collectable: false` and an `unavailable_reason`. Rendering those as an
// empty feed would imply a quiet week; the page shows the reason instead.
//
// Nothing here carries likes, shares, views or follower counts. None of the
// permitted sources supply them, so no field exists to hold them.
// ---------------------------------------------------------------------------

export type SocialSentiment = "positive" | "negative" | "mixed" | "neutral" | "unclear";
export type SocialWatchKind = "channel" | "hashtag" | "feed" | "query" | "link";
export type SocialWatchOrigin = "config" | "manual";
export type PlatformStatus = "supported" | "key_required" | "unavailable";

export interface SocialPlatform {
  key: string;
  label: string;
  status: PlatformStatus;
  method: string;
  checked_on: string;
  basis: string;
  limitations: string;
  stores: string[];
  never_stores: string[];
  collectable: boolean;
  unavailable_reason: string | null;
  watch_count: number;
}

export interface SocialWatch {
  id: string;
  platform: string;
  kind: SocialWatchKind;
  value: string;
  label: string;
  reason: string | null;
  subject: string | null;
  origin: SocialWatchOrigin;
  enabled: boolean;
  disabled_reason: string | null;
  last_collected_at: string | null;
  consecutive_failures: number;
  created_at: string;
}

export interface SocialFacts {
  title: string;
  platform: string;
  source_url: string;
  posted_at: string | null;
  collected_at: string;
  author_name: string | null;
  author_handle: string | null;
  source_name: string | null;
  excerpt: string | null;
  method: string | null;
}

export interface SocialInterpretation {
  summary: string;
  category: string;
  sentiment: SocialSentiment;
  stance: FindingStance;
  importance: number;
  confidence: number | null;
  impact_level: ImpactLevel;
  business_impact: string | null;
  recommended_action: string | null;
  assumptions: string[];
  subject: string | null;
  location: string | null;
  producer: string;
  model: string | null;
}

export interface SocialFinding {
  id: string;
  facts: SocialFacts;
  interpretation: SocialInterpretation;
  created_at: string;
  read_at: string | null;
  dismissed_at: string | null;
}

export interface SocialFeed {
  items: SocialFinding[];
  total: number;
  limit: number;
  offset: number;
}

export interface SocialCount {
  key: string;
  label: string;
  count: number;
}

export interface SentimentPoint {
  day: string;
  positive: number;
  negative: number;
  mixed: number;
  neutral: number;
  unclear: number;
}

export interface SocialTrends {
  by_platform: SocialCount[];
  by_category: SocialCount[];
  by_subject: SocialCount[];
  sentiment_by_day: SentimentPoint[];
  emerging_subjects: SocialCount[];
  window_days: number;
}

export interface SocialCollectionRun {
  id: string;
  platform: string;
  status: string;
  started_at: string;
  finished_at: string | null;
  items_seen: number;
  items_new: number;
  items_duplicate: number;
  http_status: number | null;
  note: string | null;
}

export interface SocialStatus {
  llm_enabled: boolean;
  search_provider_configured: boolean;
  platforms: SocialPlatform[];
  watches_enabled: number;
  watches_disabled: number;
  findings_total: number;
  unread_findings: number;
  posts_collected: number;
  last_collection_at: string | null;
}

export interface SocialRunResult {
  watches: number;
  collected: number;
  new_posts: number;
  duplicates: number;
  refused: number;
  failed: number;
  skipped: number;
  findings_written: number;
  note: string | null;
  detail: Record<string, number>;
}

export interface SocialFeedFilters {
  platform?: string;
  category?: string;
  sentiment?: string;
  subject?: string;
  location?: string;
  competitor_id?: string;
  impact_level?: string;
  /** Matched against the stored title and excerpt, not sent to a search engine. */
  keyword?: string;
  since_days?: number;
  limit?: number;
  offset?: number;
}

export const social = {
  platforms(): Promise<SocialPlatform[]> {
    return apiRequest<SocialPlatform[]>("/api/v1/social/platforms");
  },

  status(): Promise<SocialStatus> {
    return apiRequest<SocialStatus>("/api/v1/social/status");
  },

  feed(filters: SocialFeedFilters = {}): Promise<SocialFeed> {
    return apiRequest<SocialFeed>(`/api/v1/social/feed${query({ ...filters })}`);
  },

  finding(id: string): Promise<SocialFinding> {
    return apiRequest<SocialFinding>(`/api/v1/social/feed/${id}`);
  },

  dismiss(id: string): Promise<SocialFinding> {
    return apiRequest<SocialFinding>(`/api/v1/social/feed/${id}/dismiss`, { method: "POST" });
  },

  trends(windowDays = 30): Promise<SocialTrends> {
    return apiRequest<SocialTrends>(`/api/v1/social/trends${query({ window_days: windowDays })}`);
  },

  watches(): Promise<SocialWatch[]> {
    return apiRequest<SocialWatch[]>("/api/v1/social/watches");
  },

  addWatch(payload: {
    platform: string;
    kind: SocialWatchKind;
    value: string;
    label?: string;
    reason?: string;
  }): Promise<SocialWatch> {
    return apiRequest<SocialWatch>("/api/v1/social/watches", { method: "POST", body: payload });
  },

  removeWatch(id: string): Promise<void> {
    return apiRequest<void>(`/api/v1/social/watches/${id}`, { method: "DELETE" });
  },

  enableWatch(id: string): Promise<SocialWatch> {
    return apiRequest<SocialWatch>(`/api/v1/social/watches/${id}/enable`, { method: "POST" });
  },

  runs(limit = 25): Promise<SocialCollectionRun[]> {
    return apiRequest<SocialCollectionRun[]>(`/api/v1/social/runs${query({ limit })}`);
  },

  collect(): Promise<SocialRunResult> {
    return apiRequest<SocialRunResult>("/api/v1/social/collect", { method: "POST" });
  },
};

// --- Social reports and competitor activity ---------------------------------
//
// A report is the unit a person should read: several posts about one
// development, with the dates kept so "five posts in an hour" and "five over
// a fortnight" stay distinguishable. Alerts fire per report, not per post.

export interface SocialEvent {
  id: string;
  subject: string | null;
  category: string;
  title: string;
  summary: string;
  stance: FindingStance;
  impact_level: ImpactLevel;
  importance: number;
  finding_count: number;
  first_seen: string;
  last_seen: string;
  alerted_at: string | null;
  competitor_id: string | null;
  competitor_name: string | null;
}

export interface CompetitorActivity {
  competitor_id: string | null;
  name: string;
  confirmed: boolean;
  findings: number;
  reports: number;
  last_seen: string | null;
  /** Counts per week, oldest first. */
  weekly: number[];
  top_category: string | null;
}

export const socialReports = {
  events(includeDismissed = false): Promise<SocialEvent[]> {
    return apiRequest<SocialEvent[]>(
      `/api/v1/social/events${query({ include_dismissed: includeDismissed })}`,
    );
  },

  dismissEvent(id: string): Promise<SocialEvent> {
    return apiRequest<SocialEvent>(`/api/v1/social/events/${id}/dismiss`, { method: "POST" });
  },

  competitorActivity(weeks = 8): Promise<CompetitorActivity[]> {
    return apiRequest<CompetitorActivity[]>(`/api/v1/social/competitors${query({ weeks })}`);
  },
};

// --- Business impact and forecasting -----------------------------------------
//
// The shapes here keep the product's central distinction on the wire, not
// only in the UI. `facts` is what was collected and can be checked against a
// source; `estimate` is what was projected and carries its own uncertainty.
//
// Two rules a client must not break:
//
//  * A `null` money field is NOT a zero. It means there was no turnover on
//    file to compute from, which `estimate_basis` names and
//    `money_unavailable_reason` explains. Render "Insufficient data".
//  * `kind: "estimated"` series must never be drawn as though observed, and
//    must never be concatenated onto an `"observed"` one.

export type ImpactWindow = "7d" | "30d" | "3m" | "6m" | "1y" | "all";

export const IMPACT_WINDOWS: { value: ImpactWindow; label: string }[] = [
  { value: "7d", label: "7 days" },
  { value: "30d", label: "30 days" },
  { value: "3m", label: "3 months" },
  { value: "6m", label: "6 months" },
  { value: "1y", label: "1 year" },
  { value: "all", label: "All" },
];

export type EstimateBasis = "owner_revenue" | "no_revenue_baseline" | "model_only";
export type EventImpactDirection = "positive" | "negative" | "neutral";
export type SupplyStatus = "healthy" | "watch" | "strained" | "disrupted" | "unknown";

export interface ImpactSeriesPoint {
  at: string;
  value: number | null;
}

export interface ImpactSeries {
  key: string;
  label: string;
  points: ImpactSeriesPoint[];
  unit: string | null;
  /** "observed" came from collected rows; "estimated" is a projection. */
  kind: "observed" | "estimated";
  source: string | null;
}

export interface MoneyTotal {
  amount: number | null;
  low: number | null;
  high: number | null;
  /** How many events in the window carried a rupee figure, and how many did not. */
  priced_events: number;
  unpriced_events: number;
  complete: boolean;
}

export interface ImpactSupplyLink {
  id: string;
  kind: string;
  name: string;
  change_pct: number | null;
  availability: string | null;
  delay_days: number | null;
  alternative: string | null;
  note: string | null;
  /** True when the figure came from a stored price observation. */
  observed: boolean;
}

export interface ImpactScenario {
  name: string;
  revenue_pct: number | null;
  probability: number | null;
  narrative: string | null;
}

/** Collected. Every field was copied from a stored row. */
export interface ImpactEventFacts {
  finding_id: string;
  what_happened: string;
  who_announced: string | null;
  happened_on: string | null;
  source_name: string;
  source_url: string;
  industry: string | null;
}

/** Projected. Every field is an estimate. */
export interface ImpactEventEstimate {
  direction: EventImpactDirection;
  severity: string;
  horizon: string;
  duration_note: string | null;

  revenue_pct: number | null;
  revenue_pct_low: number | null;
  revenue_pct_high: number | null;
  profit_pct: number | null;
  operating_cost_pct: number | null;
  supply_chain_pct: number | null;

  revenue_amount_pkr: number | null;
  revenue_amount_low_pkr: number | null;
  revenue_amount_high_pkr: number | null;
  cost_amount_pkr: number | null;
  estimate_basis: EstimateBasis;
  baseline_annual_revenue_pkr: number | null;
  baseline_note: string | null;

  supply_status: SupplyStatus;
  delivery_delay_days: number | null;
  supply_note: string | null;

  scenarios: ImpactScenario[];
  reasoning: string;
  assumptions: string[];
  recommended_actions: string[];
  data_gaps: string[];
  confidence: number;
  /** When the estimate was made — not the event's own date. */
  analysed_at: string;
  producer: string;
  model: string | null;
}

export interface ImpactEvent {
  id: string;
  facts: ImpactEventFacts;
  estimate: ImpactEventEstimate;
  supply_links: ImpactSupplyLink[];
}

export interface ImpactCoverage {
  findings: number;
  analysed: number;
  pending: number;
}

export interface ImpactSummary {
  window: ImpactWindow;
  has_data: boolean;
  events: number;

  positive_events: number;
  negative_events: number;
  neutral_events: number;

  gains: MoneyTotal;
  losses: MoneyTotal;
  net: MoneyTotal;
  money_available: boolean;
  money_unavailable_reason: string | null;

  average_revenue_pct: number | null;
  worst_revenue_pct: number | null;
  best_revenue_pct: number | null;
  average_confidence: number | null;

  severity_counts: Record<string, number>;
  horizon_counts: Record<string, number>;

  supply_status: SupplyStatus;
  supply_score: number | null;
  supply_links_affected: number;
  max_delivery_delay_days: number | null;

  coverage: ImpactCoverage;
}

export interface ImpactCharts {
  commodities: ImpactSeries[];
  events: ImpactSeries[];
  projection: ImpactSeries[];
  /** History of the outlook, not of outcomes: every point is an estimate. */
  cumulative_estimate: ImpactSeries[];
  /**
   * Forecast against collected outcome — the one chart where an observed
   * and an estimated series legitimately share an axis. Empty until a
   * forecast has actually been scored; a single line here would imply a
   * comparison that was never made.
   */
  realised_vs_projected: ImpactSeries[];
}

/** One scored forecast: what was predicted, and what was then collected. */
export interface ForecastCheck {
  id: string;
  subject: string;
  metric: string;
  status: "pending" | "resolved" | "unverifiable";
  horizon: string;
  /** An estimate. */
  predicted_pct: number;
  /** An observation. Null until the check has been settled. */
  observed_pct: number | null;
  absolute_error: number | null;
  direction_correct: boolean | null;
  baseline_price: number | null;
  observed_price: number | null;
  predicted_at: string;
  due_at: string;
  observed_at: string | null;
  resolved_at: string | null;
  source_note: string | null;
}

/**
 * The forecasting track record.
 *
 * `has_data` false with a non-zero `pending` means forecasts exist but none
 * has come due. That is not a 0% hit rate, and must not be rendered as one.
 *
 * `scope_note` is rendered verbatim: the hit rate covers input-price
 * forecasts only, and letting a reader take it for the accuracy of the
 * revenue estimates would overstate what was measured.
 */
export interface ImpactAccuracy {
  window: ImpactWindow;
  has_data: boolean;
  scored: number;
  pending: number;
  unverifiable: number;
  /** Mean |predicted - observed|, in percentage points. */
  mean_absolute_error: number | null;
  median_absolute_error: number | null;
  /** Share of scored forecasts that called the direction right, 0..1. */
  direction_hit_rate: number | null;
  mean_signed_error: number | null;
  by_horizon: Record<string, Record<string, number>>;
  scope_note: string;
  checks: ForecastCheck[];
}

export interface ImpactDashboard {
  summary: ImpactSummary;
  accuracy: ImpactAccuracy;
  charts: ImpactCharts;
  events: ImpactEvent[];
  supply: ImpactSupplyLink[];
  /** Set when the feature cannot run yet. Shown instead of empty charts. */
  note: string | null;
}

export interface ImpactAnalyseResult {
  analysed: number;
  stored: number;
  skipped_irrelevant: number;
  rejected: number;
  note: string | null;
}

export const impact = {
  dashboard(window: ImpactWindow = "30d"): Promise<ImpactDashboard> {
    return apiRequest<ImpactDashboard>(`/api/v1/impact/dashboard${query({ window })}`);
  },

  charts(window: ImpactWindow = "30d"): Promise<ImpactCharts> {
    return apiRequest<ImpactCharts>(`/api/v1/impact/charts${query({ window })}`);
  },

  events(
    filters: { window?: ImpactWindow; direction?: EventImpactDirection; limit?: number } = {},
  ): Promise<ImpactEvent[]> {
    return apiRequest<ImpactEvent[]>(`/api/v1/impact/events${query({ ...filters })}`);
  },

  event(id: string): Promise<ImpactEvent> {
    return apiRequest<ImpactEvent>(`/api/v1/impact/events/${id}`);
  },

  accuracy(window: ImpactWindow = "30d", limit?: number): Promise<ImpactAccuracy> {
    return apiRequest<ImpactAccuracy>(`/api/v1/impact/accuracy${query({ window, limit })}`);
  },

  supply(window: ImpactWindow = "30d"): Promise<ImpactSupplyLink[]> {
    return apiRequest<ImpactSupplyLink[]>(`/api/v1/impact/supply${query({ window })}`);
  },

  analyse(payload: { force?: boolean; limit?: number } = {}): Promise<ImpactAnalyseResult> {
    return apiRequest<ImpactAnalyseResult>("/api/v1/impact/analyse", {
      method: "POST",
      body: payload,
    });
  },
};

/* -------------------------------------------------------------------------
 * The business-event taxonomy
 *
 * The second classification axis: what KIND of thing happened, independently
 * of the industry it happened in. Loaded once and reused by the search
 * filters and the alert-rule editor, both of which need the labels.
 * ---------------------------------------------------------------------- */

export interface BusinessEventGroup {
  key: string;
  label: string;
  label_ur: string | null;
}

export interface BusinessEventType {
  key: string;
  label: string;
  label_ur: string | null;
  group: string;
  /** The direction the type carries by definition, never a reading of one story. */
  polarity: "positive" | "negative" | "neutral" | "mixed";
  insight_category: InsightCategory;
  /** Says what the type excludes as well as what it covers. Shown as help text. */
  description: string;
  phrase_count: number;
}

export interface EventTaxonomy {
  version: number;
  groups: BusinessEventGroup[];
  types: BusinessEventType[];
}

/* -------------------------------------------------------------------------
 * Historical search
 * ---------------------------------------------------------------------- */

export type SearchScope = "mine" | "market";
export type SearchSort = "relevance" | "newest" | "oldest" | "credibility";

export interface FacetValue {
  key: string;
  label: string;
  count: number;
}

export interface SearchHit {
  insight: Insight;
  /** Null in market scope: nothing matched it to this business. */
  relevance: number | null;
  reasons: MatchReason[];
  read_at: string | null;
  dismissed_at: string | null;
  source_tier: string | null;
  source_credibility: number;
  source_credibility_reason: string;
}

export interface SearchPage {
  items: SearchHit[];
  total: number;
  limit: number;
  offset: number;
  scope: SearchScope;
  facets: Record<string, FacetValue[]>;
  /** The relevance cliff fired: a short page is a fact, not a bug. */
  truncated_by_relevance: boolean;
  /** More rows matched than one search reads. Narrow the query. */
  pool_exhausted: boolean;
  /**
   * Set only when a personalised search found nothing: how many rows the
   * market-wide archive holds for the same query. Nothing happened and
   * nothing reached you are different facts that look identical.
   */
  market_total: number | null;
}

export interface SearchQuery {
  q?: string;
  scope?: SearchScope;
  eventTypes?: string[];
  categories?: InsightCategory[];
  categoryKeys?: string[];
  regions?: string[];
  inputKeys?: string[];
  sourceTiers?: string[];
  publishedFrom?: string;
  publishedTo?: string;
  includeDismissed?: boolean;
  sort?: SearchSort;
  limit?: number;
  offset?: number;
}

function searchParams(options: SearchQuery): string {
  const search = new URLSearchParams();
  const single: Record<string, string | number | boolean | undefined> = {
    q: options.q,
    scope: options.scope,
    published_from: options.publishedFrom,
    published_to: options.publishedTo,
    include_dismissed: options.includeDismissed,
    sort: options.sort,
    limit: options.limit,
    offset: options.offset,
  };
  for (const [key, value] of Object.entries(single)) {
    if (value !== undefined && value !== "") search.set(key, String(value));
  }
  // Repeated keys rather than one comma-joined value: the endpoint declares
  // these as list parameters, and a comma inside a label would otherwise
  // split one value into two.
  const repeated: Array<[string, string[] | undefined]> = [
    ["event_type", options.eventTypes],
    ["category", options.categories],
    ["category_key", options.categoryKeys],
    ["region", options.regions],
    ["input_key", options.inputKeys],
    ["source_tier", options.sourceTiers],
  ];
  for (const [key, values] of repeated) {
    for (const value of values ?? []) search.append(key, value);
  }
  const rendered = search.toString();
  return rendered ? `?${rendered}` : "";
}

/* -------------------------------------------------------------------------
 * Watch topics
 * ---------------------------------------------------------------------- */

export type WatchKind =
  | "competitor"
  | "supplier"
  | "customer"
  | "entity"
  | "keyword"
  | "topic";

/** The kinds that name an organisation, and so may cross the industry gate. */
export const NAMED_PARTY_KINDS: readonly WatchKind[] = [
  "competitor",
  "supplier",
  "customer",
  "entity",
];

export const WATCH_KIND_LABELS: Record<WatchKind, string> = {
  competitor: "Competitor",
  supplier: "Supplier",
  customer: "Customer",
  entity: "Organisation",
  keyword: "Keyword",
  topic: "Topic",
};

export interface WatchTopic {
  id: string;
  kind: WatchKind;
  label: string;
  term: string;
  notify: boolean;
  active: boolean;
  /** generated is replaced on the next configuration rebuild; owner is not. */
  origin: "owner" | "generated";
  match_count: number;
  last_matched_at: string | null;
  created_at: string;
}

export interface Watchlist {
  topics: WatchTopic[];
  max_topics: number;
  active_count: number;
}

/* -------------------------------------------------------------------------
 * Alert rules and the inbox
 * ---------------------------------------------------------------------- */

export type AlertChannel = "in_app" | "email" | "whatsapp";
export type AlertStatus = "pending" | "sent" | "read" | "dismissed";

export interface AlertRuleInput {
  name: string;
  enabled: boolean;
  channel: AlertChannel;
  min_impact: ImpactLevel;
  /** Empty means do not filter on this, not match nothing. */
  event_taxonomy_keys: string[];
  categories: string[];
  region_keys: string[];
  input_keys: string[];
  requires_watch_topic: boolean;
  max_per_day: number;
}

export interface AlertRule extends AlertRuleInput {
  id: string;
  last_fired_at: string | null;
  fired_count: number;
  created_at: string;
  /** False when the channel has no provider. The rule still works in-app. */
  channel_can_deliver: boolean;
}

export interface ServerAlert {
  id: string;
  insight_id: string | null;
  channel: AlertChannel;
  status: AlertStatus;
  title: string;
  body: string | null;
  created_at: string;
  delivered_at: string | null;
  read_at: string | null;
  failure_reason: string | null;
  /** Null for alerts the monitoring agent or the social reader produced. */
  rule_name: string | null;
  reasons: MatchReason[];
}

export interface AlertPage {
  items: ServerAlert[];
  total: number;
  unread: number;
  limit: number;
  offset: number;
}

/* -------------------------------------------------------------------------
 * The AI business analyst
 * ---------------------------------------------------------------------- */

export interface CitedFact {
  statement: string;
  /** Verified against the retrieval ledger before it reached here. */
  source_url: string;
}

export interface AnalystEstimate {
  statement: string;
  reasoning: string;
  assumptions: string[];
}

export interface Citation {
  url: string;
  title: string;
  source_name: string;
  published_on: string | null;
  kind: string;
}

export interface Answer {
  conversation_id: string;
  message_id: string;
  question: string;
  answer: string;
  /** Attributed to a retrieved row. Rendered apart from estimates. */
  facts: CitedFact[];
  /** The analyst own inference, with its assumptions. Never a fact. */
  estimates: AnalystEstimate[];
  citations: Citation[];
  insufficient_evidence: boolean;
  follow_up: string | null;
  rows_retrieved: number;
  tool_calls: number;
  /** Claims dropped for citing something the run never retrieved. */
  rejected_citations: number;
  prompt_tokens: number;
  completion_tokens: number;
  retrieval_note: string;
}

export interface ConversationTurn {
  id: string;
  role: "user" | "assistant" | "system";
  content: string;
  citations: Citation[];
  insufficient_evidence: boolean;
  created_at: string;
}

export interface Conversation {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
  message_count: number;
}

export interface ConversationDetail extends Conversation {
  messages: ConversationTurn[];
}

export const search = {
  eventTaxonomy(): Promise<EventTaxonomy> {
    return apiRequest<EventTaxonomy>("/api/v1/catalog/event-taxonomy");
  },

  run(options: SearchQuery = {}): Promise<SearchPage> {
    return apiRequest<SearchPage>(`/api/v1/intelligence/search${searchParams(options)}`);
  },
};

export const watchlist = {
  list(): Promise<Watchlist> {
    return apiRequest<Watchlist>("/api/v1/watchlist");
  },

  add(topic: { kind: WatchKind; label: string; notify?: boolean }): Promise<WatchTopic> {
    return apiRequest<WatchTopic>("/api/v1/watchlist", {
      method: "POST",
      body: { kind: topic.kind, label: topic.label, notify: topic.notify ?? false },
    });
  },

  update(id: string, changes: { notify?: boolean; active?: boolean }): Promise<WatchTopic> {
    return apiRequest<WatchTopic>(`/api/v1/watchlist/${id}`, {
      method: "PATCH",
      body: changes,
    });
  },

  remove(id: string): Promise<void> {
    return apiRequest<void>(`/api/v1/watchlist/${id}`, { method: "DELETE" });
  },
};

export const alerts = {
  rules(): Promise<AlertRule[]> {
    return apiRequest<AlertRule[]>("/api/v1/alert-rules");
  },

  createRule(rule: AlertRuleInput): Promise<AlertRule> {
    return apiRequest<AlertRule>("/api/v1/alert-rules", { method: "POST", body: rule });
  },

  replaceRule(id: string, rule: AlertRuleInput): Promise<AlertRule> {
    return apiRequest<AlertRule>(`/api/v1/alert-rules/${id}`, { method: "PUT", body: rule });
  },

  deleteRule(id: string): Promise<void> {
    return apiRequest<void>(`/api/v1/alert-rules/${id}`, { method: "DELETE" });
  },

  list(
    options: { unreadOnly?: boolean; limit?: number; offset?: number } = {},
  ): Promise<AlertPage> {
    return apiRequest<AlertPage>(
      `/api/v1/alerts${query({
        unread_only: options.unreadOnly,
        limit: options.limit,
        offset: options.offset,
      })}`,
    );
  },

  markRead(id: string): Promise<ServerAlert> {
    return apiRequest<ServerAlert>(`/api/v1/alerts/${id}/read`, { method: "POST" });
  },

  markAllRead(): Promise<AlertPage> {
    return apiRequest<AlertPage>("/api/v1/alerts/read-all", { method: "POST" });
  },

  /** Run the rules over what is already collected, so a new rule can be tried. */
  evaluate(): Promise<AlertPage> {
    return apiRequest<AlertPage>("/api/v1/alerts/evaluate", { method: "POST" });
  },
};

export const analyst = {
  ask(question: string, conversationId?: string): Promise<Answer> {
    return apiRequest<Answer>("/api/v1/ai/ask", {
      method: "POST",
      body: { question, conversation_id: conversationId ?? null },
    });
  },

  conversations(): Promise<Conversation[]> {
    return apiRequest<Conversation[]>("/api/v1/ai/conversations");
  },

  conversation(id: string): Promise<ConversationDetail> {
    return apiRequest<ConversationDetail>(`/api/v1/ai/conversations/${id}`);
  },

  deleteConversation(id: string): Promise<void> {
    return apiRequest<void>(`/api/v1/ai/conversations/${id}`, { method: "DELETE" });
  },
};
