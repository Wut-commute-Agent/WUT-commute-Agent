import type {
  ChatPayload,
  ClarifyAmbiguous,
  ClarifyCandidate,
  ClarifyPayload,
  PlanRequest,
  PlanResponse,
} from "../types/contract";
import { clip } from "../utils/format";
import { withBase } from "./config";

const CHAT_DIR = withBase("/static/mock/chat");
const PLAN_DIR = withBase("/static/mock/plan");

const cache = new Map<string, Promise<any>>();

function deepClone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value));
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function loadStaticJson<T>(path: string): Promise<T> {
  if (!cache.has(path)) {
    const task = new Promise<T>((resolve, reject) => {
      uni.request({
        url: path,
        method: "GET",
        timeout: 15000,
        header: { Accept: "application/json" },
        success: (res: any) => {
          const status = Number(res?.statusCode ?? 0);
          let data = res?.data;
          if (typeof data === "string") {
            try {
              data = JSON.parse(data);
            } catch (e) {
              reject(new Error(`解析 ${path} 失败`));
              return;
            }
          }
          if (status >= 200 && status < 300) resolve(data as T);
          else reject(new Error(`加载 ${path} 失败（HTTP ${status}）`));
        },
        fail: (err: any) => {
          reject(new Error(err?.errMsg || `加载 ${path} 失败`));
        },
      });
    });
    cache.set(path, task);
    task.catch(() => cache.delete(path));
  }
  return cache.get(path)!;
}

function compact(text: string): string {
  return String(text || "").replace(/\s+/g, "");
}

const BOHU_CANDIDATES: ClarifyCandidate[] = [
  { node_id: "nh_bohu_zhu", name: "博学主楼" },
  { node_id: "nh_bohu_e", name: "博学东楼" },
  { node_id: "nh_bohu_w", name: "博学西楼" },
  { node_id: "nh_bohu_n", name: "博学北楼" },
];

const LIBRARY_CANDIDATES: ClarifyCandidate[] = [
  { node_id: "nh_library", name: "南湖图书馆" },
  { node_id: "mfs_library", name: "马房山图书馆" },
  { node_id: "mfs_w_library", name: "西院图书馆" },
];

const PLACE_WORDS = [
  "爱特楼",
  "学海楼",
  "博学主楼",
  "博学东楼",
  "博学西楼",
  "博学北楼",
  "南湖图书馆",
  "马房山图书馆",
  "西院图书馆",
  "图书馆",
  "博学楼",
];

function findAmbiguities(t: string): ClarifyAmbiguous[] {
  const out: ClarifyAmbiguous[] = [];
  const bohuResolved = BOHU_CANDIDATES.some((c) => t.includes(c.name));
  if (!bohuResolved && t.includes("博学楼")) {
    out.push({
      slot: t.includes("从博学楼") ? "origin" : "destination",
      matched: "博学楼",
      candidates: BOHU_CANDIDATES,
    });
  }
  const libResolved = LIBRARY_CANDIDATES.some((c) => t.includes(c.name));
  if (!libResolved && t.includes("图书馆")) {
    out.push({
      slot: t.includes("从图书馆") ? "origin" : "destination",
      matched: "图书馆",
      candidates: LIBRARY_CANDIDATES,
    });
  }
  return out;
}

function detectMissing(t: string): string[] {
  const hasFromWord = t.includes("从");
  const hasDeparturePattern = PLACE_WORDS.some((p) => new RegExp(`${p}(?:出发|到|去|至)`).test(t));
  const hasOrigin = hasFromWord || hasDeparturePattern;
  const hasDestinationMarker = /(到|去|至|怎么走|怎么去|如何走|咋走)/.test(t);
  const missing: string[] = [];
  if (!hasOrigin) missing.push("origin");
  if (!hasDestinationMarker) missing.push("destination");
  return missing;
}

function looksLikeRoute(t: string): boolean {
  if (/(到|去|至|怎么走|怎么去|如何走|咋走|出发|路线|通勤)/.test(t)) return true;
  return PLACE_WORDS.some((p) => t.includes(p));
}

function pastTodayTime(t: string): string | null {
  if (!t.includes("今天") && !t.includes("今日")) return null;
  const colon = t.match(/(\d{1,2})[:：](\d{2})/);
  const dian = t.match(/(\d{1,2})点/);
  let hour = NaN;
  let minute = 0;
  if (colon) {
    hour = Number(colon[1]);
    minute = Number(colon[2]);
  } else if (dian) {
    hour = Number(dian[1]);
  }
  if (!Number.isFinite(hour)) return null;
  if (hour >= 7) return null; // 离线样例固定 now = 2026-12-20T07:00+08:00
  return `${String(hour).padStart(2, "0")}:${String(minute).padStart(2, "0")}`;
}

function detectSamePlace(t: string): boolean {
  const m = t.match(/从([^，。；?？]+?)(?:到|去|至)([^，。；?？]+)/);
  if (!m) return false;
  const clean = (s: string) => s.replace(/(出发|怎么走|怎么去|如何走|咋走)/g, "");
  return clean(m[1]) === clean(m[2]);
}

function buildClarifyReply(c: ClarifyPayload, pastTime: string | null): string {
  const parts: string[] = [];
  for (const a of c.ambiguous || []) {
    parts.push(
      `你说的「${a.matched}」${a.slot === "origin" ? "起点" : "终点"}是指哪一个：${a.candidates
        .map((x) => x.name)
        .join("、")}？`
    );
  }
  if (c.time_in_past_today && pastTime) {
    parts.push(`今天 ${pastTime} 已经过了，要查明天 ${pastTime} 吗？请换个时间，或直接说“明天${pastTime}出发”。`);
  }
  if (c.same_place) parts.push("起点和终点相同，请换一个终点。");
  if (c.missing?.includes("origin")) parts.push("你从哪里出发？");
  if (c.missing?.includes("destination")) parts.push("你要去哪里？");
  if (!parts.length) parts.push("请补充一下起点、终点或时间。");
  return parts.join(" ");
}

function buildClarify(text: string, t: string): ChatPayload | null {
  if (!looksLikeRoute(t)) return null;
  const ambiguous = findAmbiguities(t);
  const missing = detectMissing(t);
  const past = pastTodayTime(t);
  const samePlace = detectSamePlace(t);
  if (!ambiguous.length && !missing.length && !past && !samePlace) return null;
  const clarify: ClarifyPayload = {
    missing,
    ambiguous,
    time_in_past_today: Boolean(past),
    same_place: samePlace,
  };
  return {
    stage: "need_clarification",
    intent: "route",
    reply: buildClarifyReply(clarify, past),
    parsed: {
      intent: "route",
      query: {
        time: { mode: "depart_now", value: null },
        preferences: [],
        options: { max_candidates: 5, include_modes: ["walk", "campus_bus"] },
      },
      weather_target: {},
      missing,
      ambiguous,
      confidence: 0.35,
      notes: ["没提到时间，默认按现在出发"],
      raw_text: text,
      time_in_past_today: Boolean(past),
      same_place: samePlace,
      time: { mode: "depart_now", value: null },
      time_mode: "depart_now",
      time_value: null,
    },
    need_confirmation: false,
    clarify,
    weather: null,
    weather_report: null,
    weather_status: "not_requested",
    weather_error: null,
    query: null,
    response: null,
    journeys: [],
    best_journey_id: null,
    error: null,
    mock: true,
  };
}

interface RouteMatch {
  file: string;
  note: string;
}

function matchRoute(t: string): RouteMatch | null {
  const hasAite = t.includes("爱特楼");
  if (hasAite && t.includes("博学主楼")) {
    if (/(下雨|雨天|有雨|小雨|中雨|大雨|阵雨|雨|降水)/.test(t)) {
      return { file: "route-02.json", note: "离线样例：2026-12-20 小雨 · 19:00 前到达" };
    }
    if (/(少走路|少步行|最少步行|least_walk)/.test(t)) {
      return { file: "route-05.json", note: "离线样例：偏好少步行 · 19:00 前到达" };
    }
    return { file: "route-01.json", note: "离线样例：2026-12-20 19:00 前到达" };
  }
  if (hasAite && t.includes("学海楼")) {
    return { file: "route-03.json", note: "离线样例：2026-12-20 16:00 出发" };
  }
  if (hasAite && t.includes("马房山图书馆")) {
    if (/(16[:：]05|16点05|16点5分|来不及|赶不上)/.test(t)) {
      return { file: "route-04.json", note: "离线样例：2026-12-20 16:05 前到达（赶不上）" };
    }
    return null;
  }
  return null;
}

function unsupportedText(text: string): string {
  return [
    `离线 Mock 只内置固定示例，暂时无法回答「${clip(text, 40)}」。`,
    "可以试试：",
    "· 从爱特楼到博学主楼，晚上7点前到",
    "· 下雨天从爱特楼到博学主楼，晚上7点前到",
    "· 从爱特楼到学海楼怎么走",
    "· 从爱特楼到马房山图书馆，16:05前到",
    "· 今天天气怎么样 / 明天天气怎么样",
    "或切换 AGENT 模式直连本地 agent 接口。",
  ].join("\n");
}

function localNote(text: string, message: string): ChatPayload {
  return {
    stage: "mock_miss",
    intent: "unknown",
    reply: message,
    mock: true,
    local_note: true,
    journeys: [],
    weather_status: "not_requested",
  };
}

async function routePayload(text: string, match: RouteMatch): Promise<ChatPayload> {
  const payload = deepClone(await loadStaticJson<ChatPayload>(`${CHAT_DIR}/${match.file}`));
  if (payload.parsed) payload.parsed.raw_text = text;
  payload.mock = true;
  payload.mock_note = match.note;
  return payload;
}

async function weatherPayload(text: string, file: string, note: string): Promise<ChatPayload> {
  const payload = deepClone(await loadStaticJson<ChatPayload>(`${CHAT_DIR}/${file}`));
  if (payload.parsed) payload.parsed.raw_text = text;
  payload.mock = true;
  payload.mock_note = note;
  return payload;
}

/** 离线 Mock 对话：规则匹配固定样例；无法命中时返回本地说明，不会编造数据。 */
export async function mockChat(rawText: string): Promise<ChatPayload> {
  await sleep(420);
  const text = String(rawText || "").trim();
  const t = compact(text);
  if (!t) {
    return localNote(text, "请先告诉我你的出行需求，或点击下方示例。");
  }

  // 1) 天气意图
  if (t.includes("天气")) {
    if (t.includes("后天") || t.includes("大后天")) {
      return localNote(text, "离线 Mock 只内置今天/明天天气（样例日期 2026-12-20）。可切换 AGENT 模式查询其它日期。");
    }
    if (t.includes("明天") || t.includes("明日")) {
      return weatherPayload(text, "weather-tomorrow.json", "离线样例：2026-12-21 天气");
    }
    return weatherPayload(text, "weather-today.json", "离线样例：2026-12-20 天气");
  }

  // 2) 澄清（缺槽 / 歧义 / 过去时间）
  const clarify = buildClarify(text, t);
  if (clarify) return clarify;

  // 3) 路线样例
  const match = matchRoute(t);
  if (match) return routePayload(text, match);

  // 4) 兜底
  return localNote(text, unsupportedText(text));
}

/** 离线 Mock /plan：按 OD + 偏好 + 天气选择固定响应样例。 */
export async function mockPlan(request: PlanRequest): Promise<PlanResponse> {
  await sleep(260);
  const origin = String(request?.origin?.node_id || "");
  const dest = String(request?.destination?.node_id || "");
  const condition = String(request?.weather?.condition || "").toLowerCase();
  const prefs: string[] = Array.isArray(request?.preferences) ? request!.preferences! : [];
  const wet = ["rain", "drizzle", "shower", "thunderstorm", "snow", "sleet"].some((c) => condition.includes(c)) || Boolean(request?.weather?.provided && condition);
  let file = "";
  if (origin === "jh_aite" && dest === "nh_bohu_zhu") {
    if (wet) file = "resp-02.json";
    else if (prefs.includes("least_walk")) file = "resp-05.json";
    else file = "resp-01.json";
  } else if (origin === "jh_aite" && dest === "jh_xuehai") {
    file = "resp-03.json";
  } else if (origin === "jh_aite" && dest === "mfs_library") {
    file = "resp-04.json";
  }
  if (file) {
    const resp = deepClone(await loadStaticJson<PlanResponse>(`${PLAN_DIR}/${file}`));
    return resp;
  }
  return {
    schema_version: "0.2",
    status: "NO_ROUTE",
    generated_at: "2026-12-20T16:00:00+08:00",
    journeys: [],
    best_journey_id: null,
    error: {
      code: "NO_EDGE",
      message: "Mock 未内置该出发地/目的地样例",
      hint: "可使用内置示例，或切换到 AGENT 模式请求真实规划（POST /plan）。",
    },
    warnings: ["Mock 固定样例数据，不代表真实规划结果"],
  };
}
