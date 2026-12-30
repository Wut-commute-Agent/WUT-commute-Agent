/**
 * 合同 v0.2 前端类型（只声明前端实际读取的字段，其余用索引签名兜底）。
 * 权威定义见 contract/v0.2/json-schema/response.schema.json 与 request.schema.json。
 */

export type ConfidenceLevel = "L0" | "L1" | "L2" | (string & {});

export interface PlaceRef {
  node_id: string;
  name: string;
  lon?: number;
  lat?: number;
}

export interface PlanRequest {
  origin?: PlaceRef;
  destination?: PlaceRef;
  time?: { mode: "depart_now" | "arrive_by" | "depart_at" | (string & {}); value?: string | null };
  preferences?: string[];
  options?: Record<string, any>;
  weather?: Partial<WeatherSnapshot> | null;
  [key: string]: any;
}

export interface WeatherSnapshot {
  provided?: boolean;
  reason?: string;
  valid_at?: string;
  condition?: string;
  label?: string;
  temperature_c?: number;
  feels_like_c?: number;
  precipitation_probability?: number;
  precipitation_mm?: number;
  wind_speed_kmh?: number;
  wind_direction_deg?: number;
  humidity?: number;
  uv_index?: number;
  aqi?: number;
  source?: string;
  fetched_at?: string;
  is_forecast?: boolean;
  walk_speed_factor?: number;
  bus_ride_delay_minutes?: number;
  bus_reliability?: number;
  exposure_weights?: Record<string, number>;
  impacts?: string[];
}

export interface WeatherPeriod {
  key: string;
  name: string;
  hours_label: string;
  condition: string;
  label: string;
  temperature_min_c?: number;
  temperature_max_c?: number;
  feels_like_min_c?: number;
  feels_like_max_c?: number;
  precipitation_probability?: number;
  wind_speed_kmh?: number;
}

export interface WeatherHour {
  time: string;
  label?: string;
  condition?: string;
  temperature_c?: number;
  feels_like_c?: number;
  precipitation_probability?: number;
  precipitation_mm?: number;
  wind_speed_kmh?: number;
  uv_index?: number;
}

export interface WeatherReport {
  date: string;
  day_label?: string;
  weekday?: number;
  weekday_label?: string;
  condition?: string;
  label?: string;
  temperature_min_c?: number;
  temperature_max_c?: number;
  feels_like_c?: number;
  feels_like_min_c?: number;
  feels_like_max_c?: number;
  precipitation_probability?: number;
  precipitation_mm?: number;
  wind_speed_kmh?: number;
  wind_direction_deg?: number;
  wind_direction_label?: string;
  wind_level?: number;
  humidity?: number;
  uv_index?: number;
  aqi?: number;
  aqi_label?: string;
  sunrise?: string;
  sunset?: string;
  periods?: WeatherPeriod[];
  hourly?: WeatherHour[];
  [key: string]: any;
}

export interface LegSource {
  type?: string;
  updated_at?: string | null;
  [key: string]: any;
}

export interface LegStep {
  index: number;
  turn?: string | null;
  direction?: string | null;
  road_name?: string | null;
  distance_m?: number | null;
  minutes?: number;
  instruction?: string;
}

export type LegMode = "walk" | "wait" | "campus_bus" | (string & {});

export interface Leg {
  mode: LegMode;
  from: PlaceRef;
  to: PlaceRef;
  start_at: string;
  end_at: string;
  minutes: number;
  distance_m: number | null;
  confidence?: ConfidenceLevel | null;
  source?: LegSource | null;
  notes?: string | null;
  road_names?: string[];
  steps?: LegStep[];
  geometry?: [number, number][];
  line_id?: string;
  line_name?: string;
  vehicle?: string | null;
  direction?: string | null;
  stops?: string[];
}

export interface JourneySummary {
  depart_at: string;
  arrive_at: string;
  total_minutes: number;
  walk_minutes: number | null;
  wait_minutes: number | null;
  ride_minutes: number | null;
  walk_meters?: number | null;
  boardings: number | null;
  transfers: number | null;
  cost_cny: number | null;
}

export type OnTimeLevel = "safe" | "tight" | "late" | "unknown";

export interface OnTime {
  probability: number | null;
  level: OnTimeLevel;
  deadline: string | null;
  latest_depart_at: string | null;
  assumptions: string[];
}

export interface ScoreBreakdown {
  time?: number;
  walk?: number;
  wait?: number;
  boarding?: number;
  weather?: number;
  [key: string]: number | undefined;
}

export interface JourneyScore {
  total: number;
  breakdown: ScoreBreakdown;
  reasons: string[];
}

export interface JourneyPath {
  nodes: string[];
  waypoints: string[];
  road_names: string[];
}

export interface WeatherAdjustment {
  applied: boolean;
  walk_speed_factor: number;
  bus_ride_delay_minutes: number;
  notes: string[];
}

export type JourneyLabel = "recommended" | "alternative" | "fastest" | (string & {});

export interface Journey {
  journey_id: string;
  label: JourneyLabel;
  title: string;
  is_best: boolean;
  modes: string[];
  summary: JourneySummary;
  on_time: OnTime | null;
  score: JourneyScore | null;
  legs: Leg[];
  path: JourneyPath | null;
  weather_adjustment: WeatherAdjustment | null;
  confidence?: ConfidenceLevel | null;
  unverified_conditions?: string[];
}

export interface PlanError {
  code: string;
  message: string;
  hint?: string;
  details?: any;
}

export interface DataFreshness {
  graph_version?: string;
  graph_updated_at?: string;
  realtime_available?: boolean;
  weather_source?: string | null;
  weather_valid_at?: string | null;
}

export interface PlanResponse {
  schema_version?: string;
  status?: "OK" | "NO_ROUTE" | "INVALID_REQUEST" | "PLANNER_ERROR" | (string & {});
  generated_at?: string;
  request_echo?: Record<string, any>;
  weather?: WeatherSnapshot | null;
  best_journey_id?: string | null;
  journeys?: Journey[];
  fastest_partial?: Journey | null;
  error?: PlanError | null;
  data_freshness?: DataFreshness;
  warnings?: string[];
}

export interface ClarifyCandidate {
  node_id: string;
  name: string;
}

export interface ClarifyAmbiguous {
  slot: "origin" | "destination" | (string & {});
  matched: string;
  candidates: ClarifyCandidate[];
}

export interface ClarifyPayload {
  missing: string[];
  ambiguous: ClarifyAmbiguous[];
  time_in_past_today: boolean;
  same_place: boolean;
  [key: string]: any;
}

export interface ParsedQuery {
  intent?: string;
  query?: PlanRequest | null;
  weather_target?: Record<string, any>;
  missing?: string[];
  ambiguous?: ClarifyAmbiguous[];
  confidence?: number;
  notes?: string[];
  raw_text?: string;
  time_in_past_today?: boolean;
  same_place?: boolean;
  time?: { mode?: string; value?: string | null };
  time_mode?: string;
  time_value?: string | null;
  [key: string]: any;
}

export type ChatStage =
  | "ok"
  | "late"
  | "no_route"
  | "invalid_request"
  | "need_clarification"
  | "weather_ok"
  | "weather_error"
  | "weather_disabled"
  | "error";

export interface ChatPayload {
  stage: ChatStage | (string & {});
  intent?: string;
  reply?: string;
  parsed?: ParsedQuery;
  need_confirmation?: boolean;
  clarify?: ClarifyPayload | null;
  weather?: WeatherSnapshot | null;
  weather_report?: WeatherReport | null;
  weather_status?: string;
  weather_error?: string | null;
  weather_used?: boolean;
  weather_target?: Record<string, any>;
  query?: PlanRequest | null;
  response?: PlanResponse | null;
  journeys?: Journey[];
  best_journey_id?: string | null;
  error?: PlanError | null;
  render_mode?: string;
  render_warnings?: string[];
  night_hint?: string | null;
  /** 以下字段仅前端 mock / 本地提示使用 */
  mock?: boolean;
  mock_note?: string;
  local_note?: boolean;
}

/** 前端内部消息模型 */
export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  text?: string;
  /** 发送这条用户输入时的原始文本（用于澄清选项改写） */
  sourceText?: string;
  payload?: ChatPayload;
  pending?: boolean;
  /** 本地生成的提示消息（mock 无法匹配 / 网络错误） */
  local?: boolean;
  /** 本地错误时可以一键切回 mock 重试 */
  retryText?: string;
  /** 消息生成时间（HH:MM，本地时间） */
  time?: string;
}

export type DataSourceMode = "mock" | "agent";
