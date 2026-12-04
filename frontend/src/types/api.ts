/** Shapes returned by the backend (see backend/app/api/v1). */
export type Role = "VIEWER" | "OPERATOR" | "ADMIN";
export type Category = "LOW" | "MODERATE" | "HIGH" | "CRITICAL" | "NO_DATA";
export type AlertStatus = "ACTIVE" | "ACKNOWLEDGED" | "RESOLVED";
export type Severity = Exclude<Category, "NO_DATA" | "LOW"> | "LOW";
export type SourceStatus = "OK" | "STALE" | "ERROR" | "NO_DATA";
export type SpoolState = "PENDING" | "PROCESSED" | "FAILED" | "DEAD";

export interface Envelope<T> {
  data: T;
  meta?: PageMeta;
  disclaimer: string;
}

export interface PageMeta {
  page: number;
  page_size: number;
  total: number;
  total_pages: number;
  sort: string | null;
}

export interface User {
  id: number;
  email: string;
  full_name: string;
  roles: Role[];
  is_active: boolean;
  preferred_language: "en" | "mr";
}

export interface TokenResponse {
  access_token: string;
  refresh_token: string;
  token_type: "bearer";
  expires_in: number;
  user: User;
}

export interface Summary {
  city: { slug: string; name: string; is_synthetic: boolean };
  mode: "demo" | "production";
  total_grids: number;
  risk_counts: Record<Category, number>;
  max_score: number | null;
  average_confidence: number | null;
  low_confidence_grids: number;
  last_calculated_at: string | null;
  open_alerts: { ACTIVE: number; ACKNOWLEDGED: number; condition_eased: number };
  sources: { total: number; unhealthy: number };
  offline_buffer: SpoolHealth;
}

export interface SpoolHealth {
  counts: Record<SpoolState, number>;
  oldest_pending_age_seconds: number | null;
  next_retry_at: string | null;
  backlog: number;
}

export interface FactorRow {
  factor: string;
  status: "OK" | "STALE" | "MISSING";
  raw: Record<string, unknown>;
  factor_score: number | null;
  weight_configured: number;
  weight_effective: number;
  contribution: number;
  age_seconds: number | null;
  freshness: number;
  note: string | null;
}

export interface RiskItem {
  h3_index: string;
  grid_id: number;
  score: number | null;
  category: Category;
  confidence: number;
  low_confidence: boolean;
  flags: string[];
  calculated_at: string;
  model_name: string;
  model_version: string;
  explanation: { en?: string; mr?: string };
  is_synthetic: boolean;
  factors?: FactorRow[];
  inputs_snapshot?: Record<string, unknown>;
  config_id?: number;
}

export interface GridFeatureProps {
  h3_index: string;
  score: number | null;
  category: Category;
  confidence: number | null;
  low_confidence: boolean;
  calculated_at: string | null;
}

export interface GridFeatureCollection {
  type: "FeatureCollection";
  features: {
    type: "Feature";
    id: string;
    geometry: GeoJSON.Polygon;
    properties: GridFeatureProps;
  }[];
}

export interface GridDetail {
  h3_index: string;
  resolution: number;
  centroid: { lat: number; lon: number };
  risk: RiskItem | null;
  open_alert: {
    id: number;
    status: AlertStatus;
    severity: Category;
    score: number;
    condition_eased: boolean;
  } | null;
}

export interface AlertHistoryEntry {
  id: number;
  from_status: AlertStatus | null;
  to_status: AlertStatus;
  actor_id: number | null;
  note: string | null;
  at: string;
}

export interface AlertItem {
  id: number;
  h3_index: string;
  grid_id: number;
  score: number;
  severity: Category;
  trigger_reason: string;
  confidence: number;
  low_confidence: boolean;
  status: AlertStatus;
  assigned_operator_id: number | null;
  condition_eased: boolean;
  is_synthetic: boolean;
  created_at: string;
  history?: AlertHistoryEntry[];
}

export interface ModelConfig {
  id: number;
  version: number;
  weights: Record<string, number>;
  factor_params: Record<string, unknown>;
  is_active: boolean;
  note: string | null;
  created_by: number | null;
  created_by_name?: string | null;
  created_at: string;
  recalculation?: string;
}

export interface Thresholds {
  id: number;
  low_max: number;
  moderate_max: number;
  high_max: number;
  alert_min_category: string;
  alert_delta: number;
  low_confidence_threshold: number;
}

export interface CityInfo {
  slug: string;
  name: string;
  is_synthetic: boolean;
  disclaimer: string | null;
  water_stations: { id: string; kind: string; name: string; lat: number; lon: number; danger_level_m: number }[];
}

export interface DataSource {
  id: number;
  key: string;
  name: string;
  category: string;
  kind: string;
  is_synthetic: boolean;
  enabled: boolean;
  status: SourceStatus;
  freshness_seconds: number | null;
  max_age_seconds: number;
  error_count: number;
  last_success_at: string | null;
  last_record_at: string | null;
  last_error_at: string | null;
  last_error: string | null;
}

export interface SimulatorStatus {
  available: boolean;
  running: boolean;
  interval_seconds: number;
  ticks: number;
  cycle_length_ticks: number;
  phase: number;
  storm_intensity: number;
  started_at: string | null;
  last_tick_at: string | null;
  last_error: string | null;
  label: string;
}

export interface DemoSeedSummary {
  records: number;
  scored_cells: number;
  alerts_created: number;
  rejected: number;
}

export interface SpoolRecord {
  event_id: string;
  category: string;
  source: string | null;
  state: SpoolState;
  attempts: number;
  received_at: string;
  next_retry_at: string | null;
  failure_class: string | null;
  last_error: string | null;
  outcome: string | null;
}
