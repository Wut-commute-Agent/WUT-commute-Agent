<template>
  <view v-if="visible" class="ds-mask" @click="emit('close')">
    <view class="sheet" @click.stop>
      <view class="ds-head">
        <view class="ds-head-main">
          <text class="ds-kicker mono">DATA // EXPLAINER</text>
          <text class="ds-title">数据说明</text>
        </view>
        <view class="ds-close" hover-class="ds-close-hover" @click="emit('close')">
          <UiIcon name="close" :size="17" color="#e6f7ff" />
        </view>
        <view class="ds-head-accent">
          <view class="ha-y"></view>
          <view class="ha-c"></view>
        </view>
      </view>

      <view class="ds-body wut-scroll">
        <!-- 运行状态 -->
        <view class="ds-banner" :class="mode === 'mock' ? 'is-mock' : 'is-agent'">
          <UiIcon :name="mode === 'mock' ? 'info' : 'spark'" :size="15" :color="mode === 'mock' ? '#8a5a00' : '#0c5d43'" />
          <view class="banner-texts">
            <text class="banner-title">{{ mode === "mock" ? "离线演示模式（MOCK）" : "直连 Agent 模式" }}</text>
            <text class="banner-sub">{{ modeLine }}</text>
          </view>
        </view>

        <!-- 本次结果 -->
        <view class="ds-sec">
          <view class="sec-head">
            <view class="sec-bar"></view>
            <text class="sec-title">本次响应</text>
            <text class="sec-kicker mono">RESPONSE</text>
          </view>
          <view v-if="!payload" class="empty-box">
            <text>还没有收到响应。发送一条问路或天气指令后，这里会显示对应的合同字段与来源。</text>
          </view>
          <view v-else class="info-card">
            <view class="kv-grid">
              <view class="kv">
                <text class="k">会话阶段 stage</text>
                <text class="v mono">{{ payload.stage || "—" }}</text>
              </view>
              <view class="kv">
                <text class="k">响应状态 status</text>
                <text class="v mono">{{ response?.status || "—" }}</text>
              </view>
              <view class="kv">
                <text class="k">合同版本</text>
                <text class="v mono">{{ response?.schema_version || "0.2" }}</text>
              </view>
              <view class="kv">
                <text class="k">生成时间 generated_at</text>
                <text class="v mono">{{ fmtIso(response?.generated_at) }}</text>
              </view>
              <view class="kv">
                <text class="k">意图 intent</text>
                <text class="v">{{ intentText }}</text>
              </view>
              <view class="kv">
                <text class="k">数据模式</text>
                <text class="v">{{ payload.mock ? "离线 Mock 固定样例" : mode === "mock" ? "离线 Mock" : "Agent 接口" }}</text>
              </view>
            </view>
            <view v-if="payload.mock_note" class="mock-note">
              <text>· {{ payload.mock_note }}</text>
            </view>

            <view class="sub-head">
              <text class="sub-title">数据新鲜度 data_freshness</text>
            </view>
            <view v-if="freshness" class="kv-grid dense">
              <view class="kv">
                <text class="k">graph_version</text>
                <text class="v mono">{{ freshness.graph_version || "—" }}</text>
              </view>
              <view class="kv">
                <text class="k">graph_updated_at</text>
                <text class="v mono">{{ fmtIso(freshness.graph_updated_at) }}</text>
              </view>
              <view class="kv">
                <text class="k">realtime_available</text>
                <text class="v mono">{{ freshness.realtime_available ? "true" : "false" }}</text>
              </view>
              <view class="kv">
                <text class="k">weather_source</text>
                <text class="v mono">{{ freshness.weather_source || "—" }}</text>
              </view>
              <view class="kv">
                <text class="k">weather_valid_at</text>
                <text class="v mono">{{ fmtIso(freshness.weather_valid_at) }}</text>
              </view>
            </view>
            <text v-else class="muted">本响应未携带 data_freshness（例如纯天气回复）。</text>

            <view v-if="echoRows.length" class="sub-head">
              <text class="sub-title">请求回显 request_echo</text>
            </view>
            <view v-if="echoRows.length" class="echo-grid">
              <view v-for="r in echoRows" :key="r.k" class="echo-row">
                <text class="k">{{ r.k }}</text>
                <text class="v">{{ r.v }}</text>
              </view>
            </view>

            <view v-if="warnings.length" class="sub-head">
              <text class="sub-title">接口警告 warnings</text>
            </view>
            <view v-if="warnings.length" class="warn-list">
              <view v-for="(w, i) in warnings" :key="i" class="warn-item">
                <UiIcon name="warning" :size="12" color="#a06a0e" />
                <text>{{ w }}</text>
              </view>
            </view>
          </view>
        </view>

        <!-- 当前方案 -->
        <view v-if="journey" class="ds-sec">
          <view class="sec-head">
            <view class="sec-bar"></view>
            <text class="sec-title">当前选中方案</text>
            <text class="sec-kicker mono">JOURNEY</text>
          </view>
          <view class="info-card">
            <view class="kv-grid dense">
              <view class="kv">
                <text class="k">journey_id</text>
                <text class="v mono">{{ journey.journey_id }}</text>
              </view>
              <view class="kv">
                <text class="k">label / is_best</text>
                <text class="v mono">{{ journey.label }} / {{ journey.is_best ? "true" : "false" }}</text>
              </view>
              <view class="kv">
                <text class="k">confidence</text>
                <text class="v mono">{{ journey.confidence || "—" }}</text>
              </view>
              <view class="kv">
                <text class="k">on_time</text>
                <text class="v mono">{{ journey.on_time?.level || "—" }} / {{ probabilityLabel }}</text>
              </view>
            </view>
            <view v-if="assumptions.length" class="sub-head">
              <text class="sub-title">准时假设 on_time.assumptions</text>
            </view>
            <view v-if="assumptions.length" class="bullet-list">
              <text v-for="(a, i) in assumptions" :key="i" class="bullet">· {{ a }}</text>
            </view>
            <view v-if="journey.unverified_conditions?.length" class="sub-head">
              <text class="sub-title">未验证条件 unverified_conditions</text>
            </view>
            <view v-if="journey.unverified_conditions?.length" class="bullet-list">
              <text v-for="(u, i) in journey.unverified_conditions" :key="i" class="bullet warn">· {{ u }}</text>
            </view>
            <view v-if="journey.weather_adjustment?.notes?.length" class="sub-head">
              <text class="sub-title">天气修正 weather_adjustment</text>
            </view>
            <view v-if="journey.weather_adjustment?.notes?.length" class="bullet-list">
              <text v-for="(n, i) in journey.weather_adjustment.notes" :key="i" class="bullet">· {{ n }}</text>
            </view>
          </view>
        </view>

        <!-- 天气快照 -->
        <view v-if="weatherSnap && weatherSnap.provided !== false" class="ds-sec">
          <view class="sec-head">
            <view class="sec-bar"></view>
            <text class="sec-title">天气快照</text>
            <text class="sec-kicker mono">WEATHER</text>
          </view>
          <view class="info-card">
            <view class="kv-grid dense">
              <view class="kv">
                <text class="k">condition / label</text>
                <text class="v mono">{{ weatherSnap.condition || "—" }} / {{ weatherSnap.label || "—" }}</text>
              </view>
              <view class="kv">
                <text class="k">valid_at</text>
                <text class="v mono">{{ fmtIso(weatherSnap.valid_at) }}</text>
              </view>
              <view class="kv">
                <text class="k">气温</text>
                <text class="v mono">{{ tempRange(weatherSnap.temperature_c, weatherSnap.feels_like_c) }}</text>
              </view>
              <view class="kv">
                <text class="k">source</text>
                <text class="v mono">{{ weatherSnap.source || "—" }}</text>
              </view>
              <view class="kv">
                <text class="k">walk_speed_factor</text>
                <text class="v mono">{{ weatherSnap.walk_speed_factor ?? "—" }}</text>
              </view>
              <view class="kv">
                <text class="k">bus_ride_delay_minutes</text>
                <text class="v mono">{{ weatherSnap.bus_ride_delay_minutes ?? "—" }}</text>
              </view>
            </view>
            <view v-if="weatherSnap.impacts?.length" class="bullet-list">
              <text v-for="(im, i) in weatherSnap.impacts" :key="i" class="bullet">· {{ im }}</text>
            </view>
            <text class="muted">规划器只使用这一次传入的天气快照；天气卡片中的建议由前端本地生成。</text>
          </view>
        </view>

        <!-- 字段语义 -->
        <view class="ds-sec">
          <view class="sec-head">
            <view class="sec-bar"></view>
            <text class="sec-title">字段怎么读</text>
            <text class="sec-kicker mono">FIELDS</text>
          </view>
          <view class="field-list">
            <view v-for="f in FIELDS" :key="f.k" class="field">
              <text class="field-k mono">{{ f.k }}</text>
              <text class="field-v">{{ f.v }}</text>
            </view>
          </view>
        </view>

        <!-- 数据边界 -->
        <view class="ds-sec">
          <view class="sec-head">
            <view class="sec-bar"></view>
            <text class="sec-title">数据边界与诚实声明</text>
            <text class="sec-kicker mono">LIMITS</text>
          </view>
          <view class="limit-list">
            <view v-for="(b, i) in BOUNDARIES" :key="i" class="limit-item">
              <view class="limit-dot"></view>
              <text>{{ b }}</text>
            </view>
          </view>
          <view class="quote-card">
            <text class="quote-k mono">NO FIELD MEASUREMENT</text>
            <text class="quote-text">本项目没有实地实测数据；所有步行/乘车时间都是基于公开路网、速度假设与 L0 级估算。实时路况与实时到站不可用，请勿将结果当作准点承诺。</text>
          </view>
        </view>

        <!-- 地图数据 -->
        <view class="ds-sec">
          <view class="sec-head">
            <view class="sec-bar"></view>
            <text class="sec-title">地图与坐标</text>
            <text class="sec-kicker mono">MAP</text>
          </view>
          <view class="info-card">
            <view class="kv-grid dense">
              <view class="kv">
                <text class="k">map version</text>
                <text class="v mono">{{ manifest?.version || "—" }}</text>
              </view>
              <view class="kv">
                <text class="k">coordinate_system</text>
                <text class="v mono">{{ manifest?.coordinate_system || "WGS84 (EPSG:4326)" }}</text>
              </view>
              <view class="kv">
                <text class="k">graph_version</text>
                <text class="v mono">{{ manifest?.graph_version || "—" }}</text>
              </view>
            </view>
            <view v-if="mapLayers.length" class="layer-list">
              <view v-for="l in mapLayers" :key="l.id" class="layer-row">
                <text class="layer-name">{{ l.name }}</text>
                <text class="layer-count mono">{{ l.count ?? "—" }}</text>
              </view>
            </view>
            <text v-if="manifest?.coordinate_note" class="muted block">{{ manifest.coordinate_note }}</text>
            <view v-if="manifest?.attribution?.length" class="attr-list">
              <text v-for="(a, i) in manifest.attribution" :key="i" class="attr">· {{ a }}</text>
            </view>
            <text class="muted">地图为本地 GeoJSON 示意底图：不请求高德/百度瓦片，也不需要 API key；385 个官方建筑热点仅作展示，不能用于路线规划。</text>
          </view>
        </view>

        <!-- Mock 说明 -->
        <view class="ds-sec">
          <view class="sec-head">
            <view class="sec-bar"></view>
            <text class="sec-title">离线 Mock 说明</text>
            <text class="sec-kicker mono">MOCK</text>
          </view>
          <view class="limit-list">
            <view v-for="(m, i) in MOCK_LINES" :key="i" class="limit-item">
              <view class="limit-dot yellow"></view>
              <text>{{ m }}</text>
            </view>
          </view>
        </view>

        <view class="ds-foot">
          <text class="mono">WUT CAMPUS TRANSIT · CONTRACT v0.2 · uni-app (Vue3 + TS)</text>
          <text class="ds-foot-sub">前端只消费接口返回值，不重排候选、不重算时间、不伪造数据。</text>
        </view>
      </view>
    </view>
  </view>
</template>

<script setup lang="ts">
import { computed } from "vue";
import type { ChatPayload, DataSourceMode, Journey } from "../types/contract";
import type { AgentHealth } from "../api/http";
import type { MapManifest } from "../types/map";
import { clockHM, dateMD, probabilityText } from "../utils/format";
import UiIcon from "./UiIcon.vue";

const props = defineProps<{
  visible: boolean;
  payload: ChatPayload | null;
  journey?: Journey | null;
  mode: DataSourceMode;
  apiBase: string;
  health?: AgentHealth | null;
  manifest?: MapManifest | null;
}>();

const emit = defineEmits<{
  (e: "close"): void;
}>();

const FIELDS = [
  { k: "status", v: "OK 表示规划完成；NO_ROUTE 表示无路线；INVALID_REQUEST 表示请求不合法；PLANNER_ERROR 表示规划器异常。" },
  { k: "best_journey_id", v: "算法推荐方案的 journey_id；前端用它决定默认选中项，不重新排序。" },
  { k: "is_best", v: "方案是否为推荐方案。推荐与备选都来自算法，卡片顺序不改变算法结论。" },
  {
    k: "on_time.level",
    v: "safe 余量充足 / tight 时间偏紧 / late 无法准时 / unknown 无截止时间。unknown 时 probability 为 null，不能当成 safe。",
  },
  { k: "score", v: "total 是总评分，breakdown 包含 time、walk、wait、boarding、weather；reasons 是算法给出的事实理由。" },
  { k: "confidence", v: "可信度等级（样例中纯步行 L1、含公交 L0），是估算等级，不是实测认证。" },
  { k: "legs[].mode", v: "只有 walk、wait、campus_bus 三种；wait 段没有 geometry，campus_bus 段缺少线路几何时地图以浅蓝直线虚线连接起终点（示意，不代表真实线路）。" },
  { k: "fastest_partial", v: "赶不上截止时间时，算法仍返回最快可达方案作为参考，不代表能准时到达。" },
  { k: "cost_cny", v: "为 null 表示没有计费/未提供费用，不等于 0 元。" },
  { k: "data_freshness", v: "realtime_available=false 表示没有实时到站或路况；graph_version 对应离线图数据版本。" },
  { k: "error.code", v: "DEADLINE_INFEASIBLE、NO_EDGE、BAD_REQUEST、PLANNER_ERROR 等；message/hint 由接口给出，前端原样展示。" },
];

const BOUNDARIES = [
  "步行耗时由 OpenStreetMap 路网距离与速度假设估算（含绕行/通道假设），不是实地实测。",
  "校园叮叮车的班次、候车与乘车时长为 L0 级估算；周日停运等规则来自算法模型，可能随校方调整变化。",
  "接口不提供实时到站与实时路况；data_freshness.realtime_available=false 时所有时间为离线估算。",
  "天气来自 Open-Meteo 的单次快照（valid_at 为生效时间）；天气对路线的影响由规划器在打分与时间上折算。",
  "天气卡片中的“通勤建议”是前端本地按报告阈值生成，不属于规划结果，也不会改变路线或评分。",
  "地图数据：校园边界/功能区/学院/食堂/校门/建筑热点来自武汉理工大学校园地图服务系统公开页面（版权归学校）；道路与建筑轮廓 © OpenStreetMap contributors（ODbL）。",
  "官方 GIS 的 OCN 坐标通过同名建筑锚点仿射拟合到 WGS84，误差约 10–50 m；高德/腾讯底图为 GCJ-02，混用必须转换。",
  "385 个官方建筑热点只有点位、没有路网信息，只能用于展示，不能用于路线规划。",
  "无高德/百度 API key：本页不加载任何在线瓦片，底图完全由本地 GeoJSON 绘制。",
];

const MOCK_LINES = [
  "Mock 使用 contract/v0.2 示例改写的固定数据，内置样例时间不随本机时间变化。",
  "只能匹配内置问题：爱特楼→博学主楼（晴/雨/少步行）、爱特楼→学海楼、爱特楼→马房山图书馆 16:05、今天/明天天气；其余输入会直接说明不支持，不会编造结果。",
  "Mock 的“今天已过时间”按 07:00 判断；真实接口以服务端时间为准。",
  "切到 AGENT 模式后会请求 /chat 与 /plan；若服务不可达，界面会显示离线与错误，不会自动回退到 Mock。",
];

const response = computed(() => props.payload?.response || null);
const freshness = computed(() => response.value?.data_freshness || null);
const weatherSnap = computed(() => props.payload?.weather || response.value?.weather || null);

const modeLine = computed(() => {
  if (props.mode === "mock") {
    return "数据来自前端内置样例，不会发起网络请求；仅用于演示合同与交互。";
  }
  if (props.health) {
    const parts: string[] = [];
    if (props.health.version) parts.push(`agent v${props.health.version}`);
    if (props.health.planner_backend) parts.push(`规划后端 ${props.health.planner_backend}`);
    if (props.health.graph?.version) parts.push(`图 ${props.health.graph.version}`);
    if (props.health.graph?.nodes != null) parts.push(`${props.health.graph.nodes} 节点`);
    return `${parts.join(" · ") || "已连接"} · 接口 ${props.apiBase}`;
  }
  return `未连接或未检测 · 接口 ${props.apiBase}`;
});

const intentText = computed(() => {
  const p = props.payload;
  if (!p) return "—";
  const intent = p.intent || p.parsed?.intent;
  if (intent === "route") return "路线规划 route";
  if (intent === "weather") return "天气查询 weather";
  if (intent === "unknown") return "未识别 unknown";
  return intent || "—";
});

const probabilityLabel = computed(() => {
  const j = props.journey;
  if (!j) return "—";
  if (!j.on_time) return "未提供";
  if (j.on_time.probability == null) return "null";
  return probabilityText(j.on_time.probability) || "—";
});

const assumptions = computed(() => props.journey?.on_time?.assumptions || []);

const echoRows = computed(() => {
  const out: { k: string; v: string }[] = [];
  const e: any = response.value?.request_echo;
  if (e) {
    if (e.origin) out.push({ k: "origin", v: placeLabel(e.origin) });
    if (e.destination) out.push({ k: "destination", v: placeLabel(e.destination) });
    if (e.time_mode) out.push({ k: "time_mode", v: String(e.time_mode) });
    if (e.deadline) out.push({ k: "deadline", v: String(e.deadline) });
    if (e.time && e.time.mode) out.push({ k: "time.mode", v: String(e.time.mode) });
    if (e.time_value) out.push({ k: "time.value", v: String(e.time_value) });
    if (typeof e.weather_used === "boolean") out.push({ k: "weather_used", v: e.weather_used ? "true" : "false" });
    if (Array.isArray(e.preferences) && e.preferences.length) out.push({ k: "preferences", v: e.preferences.join(", ") });
    const known = ["origin", "destination", "time_mode", "deadline", "time", "time_value", "weather_used", "preferences"];
    Object.keys(e).forEach((key) => {
      if (known.includes(key)) return;
      const v = e[key];
      if (v == null) return;
      const text = typeof v === "object" ? JSON.stringify(v) : String(v);
      if (text.length <= 120) out.push({ k: key, v: text });
    });
    return out;
  }
  const q = props.payload?.query;
  if (q) {
    if (q.origin) out.push({ k: "origin", v: placeLabel(q.origin) });
    if (q.destination) out.push({ k: "destination", v: placeLabel(q.destination) });
    if (q.time?.mode) out.push({ k: "time.mode", v: String(q.time.mode) });
    if (q.time?.value) out.push({ k: "time.value", v: String(q.time.value) });
    if (q.weather) out.push({ k: "weather_used", v: "true" });
  }
  return out;
});

const warnings = computed(() => {
  const list: string[] = [];
  const add = (w: any) => {
    const s = String(w || "").trim();
    if (s && !list.includes(s)) list.push(s);
  };
  if (response.value?.warnings?.length) response.value.warnings.forEach(add);
  if (props.payload?.render_warnings?.length) props.payload.render_warnings.forEach(add);
  if (props.payload?.weather_error) add(`天气：${props.payload.weather_error}`);
  return list;
});

const mapLayers = computed(() => {
  const list = props.manifest?.layers || [];
  return list.filter((l) => l.id !== "preview");
});

function placeLabel(v: any): string {
  if (!v) return "—";
  if (typeof v === "string") return v;
  const name = v.name || v.node_id || "";
  const id = v.node_id && v.name ? ` (${v.node_id})` : "";
  return `${name}${id}`;
}

function fmtIso(v?: string | null): string {
  if (!v) return "—";
  const s = String(v);
  const date = dateMD(s);
  if (s.includes("T")) return `${date} ${clockHM(s)}`;
  return date === "--" ? s : date;
}

function tempRange(temp?: number, feels?: number): string {
  const a = temp != null ? `${temp}℃` : "—";
  const b = feels != null ? ` / 体感 ${feels}℃` : "";
  return `${a}${b}`;
}
</script>

<style scoped>
.ds-mask {
  position: fixed;
  inset: 0;
  z-index: 2000;
  background: rgba(3, 15, 30, 0.58);
  backdrop-filter: blur(4px);
  display: flex;
  justify-content: flex-end;
  align-items: stretch;
  animation: fade-in 0.18s ease-out;
}

@keyframes fade-in {
  from {
    opacity: 0;
  }
  to {
    opacity: 1;
  }
}

.sheet {
  width: 492px;
  max-width: 94vw;
  height: 100%;
  display: flex;
  flex-direction: column;
  background: #f4f9ff;
  box-shadow: -24px 0 60px rgba(2, 16, 34, 0.45);
  animation: slide-in 0.22s ease-out;
  overflow: hidden;
}

@keyframes slide-in {
  from {
    transform: translateX(36px);
    opacity: 0.4;
  }
  to {
    transform: translateX(0);
    opacity: 1;
  }
}

.ds-head {
  position: relative;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 16px 18px 14px;
  background: linear-gradient(120deg, #06182d 0%, #0b2e53 60%, #0b3b69 100%);
  border-bottom: 1px solid rgba(111, 227, 255, 0.38);
  overflow: hidden;
}

.ds-head::before {
  content: "";
  position: absolute;
  inset: 0;
  background-image:
    linear-gradient(rgba(111, 227, 255, 0.055) 1px, transparent 1px),
    linear-gradient(90deg, rgba(111, 227, 255, 0.055) 1px, transparent 1px);
  background-size: 24px 24px;
  pointer-events: none;
}

.ds-head-main {
  position: relative;
  z-index: 1;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.ds-kicker {
  font-size: 9.5px;
  font-weight: 700;
  letter-spacing: 0.2em;
  color: var(--cyan);
}

.ds-title {
  font-size: 21px;
  font-weight: 700;
  color: #ffffff;
  letter-spacing: 0.06em;
}

.ds-close {
  position: relative;
  z-index: 2;
  width: 32px;
  height: 32px;
  border: 1px solid rgba(111, 227, 255, 0.35);
  background: rgba(6, 26, 49, 0.55);
  border-radius: 8px;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  flex-shrink: 0;
}

.ds-close-hover {
  background: rgba(31, 122, 224, 0.45);
}

.ds-head-accent {
  position: absolute;
  right: 0;
  bottom: 0;
  display: flex;
  gap: 2px;
}

.ha-y {
  width: 58px;
  height: 3px;
  background: var(--yellow);
}

.ha-c {
  width: 14px;
  height: 3px;
  background: var(--cyan);
}

.ds-body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 14px 16px 24px;
}

.ds-banner {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 9px 11px;
  border-radius: 10px;
  border: 1px solid #f0d9a8;
  background: linear-gradient(120deg, #fffaf0, #fff5df);
}

.ds-banner.is-agent {
  border-color: #b8e3d1;
  background: linear-gradient(120deg, #f1fbf7, #e6f7ef);
}

.banner-texts {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.banner-title {
  font-size: 12.5px;
  font-weight: 700;
  color: #6e4b0a;
}

.ds-banner.is-agent .banner-title {
  color: #0c5d43;
}

.banner-sub {
  font-size: 11px;
  line-height: 1.55;
  color: #7d673e;
  word-break: break-all;
}

.ds-banner.is-agent .banner-sub {
  color: #3d6f5c;
}

.ds-sec {
  margin-top: 16px;
}

.sec-head {
  display: flex;
  align-items: center;
  gap: 7px;
  margin: 0 2px 7px;
}

.sec-bar {
  width: 3px;
  height: 13px;
  background: linear-gradient(180deg, var(--blue-bright), #8bcbff);
  border-radius: 1px;
}

.sec-title {
  font-size: 13px;
  font-weight: 700;
  color: #10365a;
  letter-spacing: 0.04em;
}

.sec-kicker {
  margin-left: auto;
  font-size: 9px;
  font-weight: 700;
  letter-spacing: 0.14em;
  color: #98adc1;
}

.empty-box {
  padding: 12px;
  background: #ffffff;
  border: 1px dashed #cfdfef;
  border-radius: 10px;
  font-size: 12px;
  line-height: 1.65;
  color: #6a829a;
}

.info-card {
  padding: 11px 12px 10px;
  background: #ffffff;
  border: 1px solid #d8e8f8;
  border-radius: 10px;
}

.kv-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px 12px;
}

.kv-grid.dense {
  gap: 7px 10px;
}

.kv {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.k {
  font-size: 9.5px;
  color: #8aa0b6;
  letter-spacing: 0.03em;
}

.v {
  font-size: 11.5px;
  font-weight: 600;
  color: #2d5073;
  word-break: break-all;
  line-height: 1.45;
}

.mock-note {
  margin-top: 8px;
  padding: 5px 8px;
  background: #fff9ea;
  border-left: 2px solid var(--yellow-deep);
  font-size: 11px;
  line-height: 1.55;
  color: #7b5a17;
  border-radius: 6px;
}

.sub-head {
  margin-top: 11px;
  padding-top: 9px;
  border-top: 1px dashed #e0ecf8;
}

.sub-title {
  font-size: 11.5px;
  font-weight: 700;
  color: #3c658d;
  letter-spacing: 0.03em;
}

.mono {
  font-family: var(--font-mono);
}

.muted {
  display: block;
  font-size: 10.5px;
  line-height: 1.6;
  color: #8198ae;
}

.muted.block {
  margin-top: 8px;
}

.echo-grid {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin-top: 6px;
}

.echo-row {
  display: flex;
  gap: 8px;
  align-items: flex-start;
}

.echo-row .k {
  width: 78px;
  flex-shrink: 0;
  line-height: 1.6;
}

.echo-row .v {
  flex: 1;
  font-weight: 500;
  font-family: var(--font-mono);
  font-size: 11px;
}

.warn-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin-top: 6px;
}

.warn-item {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  font-size: 11px;
  line-height: 1.55;
  color: #84601c;
}

.bullet-list {
  display: flex;
  flex-direction: column;
  gap: 2px;
  margin-top: 5px;
}

.bullet {
  font-size: 11px;
  line-height: 1.6;
  color: #557493;
}

.bullet.warn {
  color: #8a6a22;
}

.field-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.field {
  display: flex;
  gap: 10px;
  padding: 8px 10px;
  background: #ffffff;
  border: 1px solid #dbeaf8;
  border-radius: 10px;
}

.field-k {
  width: 104px;
  flex-shrink: 0;
  font-size: 10.5px;
  font-weight: 700;
  color: #1e6fb5;
  letter-spacing: 0.02em;
  line-height: 1.6;
  word-break: break-all;
}

.field-v {
  flex: 1;
  font-size: 11px;
  line-height: 1.65;
  color: #4f6f8d;
}

.limit-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.limit-item {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  font-size: 11.5px;
  line-height: 1.65;
  color: #506f8c;
}

.limit-dot {
  width: 5px;
  height: 5px;
  margin-top: 7px;
  background: var(--blue-bright);
  transform: rotate(45deg);
  flex-shrink: 0;
}

.limit-dot.yellow {
  background: var(--yellow-deep);
}

.quote-card {
  margin-top: 10px;
  padding: 10px 12px;
  background: linear-gradient(145deg, #071a30, #0b2f55);
  border: 1px solid rgba(111, 227, 255, 0.32);
  border-radius: 10px;
}

.quote-k {
  display: block;
  font-size: 9px;
  font-weight: 700;
  letter-spacing: 0.18em;
  color: var(--yellow);
  margin-bottom: 4px;
}

.quote-text {
  font-size: 11px;
  line-height: 1.65;
  color: #d9ecfb;
}

.layer-list {
  margin-top: 8px;
  padding-top: 7px;
  border-top: 1px dashed #e0ecf8;
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.layer-row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.layer-name {
  flex: 1;
  font-size: 11px;
  color: #446686;
}

.layer-count {
  font-size: 11px;
  font-weight: 600;
  color: #2b5d8c;
}

.attr-list {
  display: flex;
  flex-direction: column;
  gap: 3px;
  margin-top: 7px;
}

.attr {
  font-size: 10px;
  line-height: 1.55;
  color: #7c93a9;
}

.ds-foot {
  margin-top: 20px;
  padding-top: 12px;
  border-top: 1px solid #dfecfa;
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 9px;
  letter-spacing: 0.12em;
  color: #a1b4c7;
}

.ds-foot-sub {
  font-size: 10px;
  letter-spacing: 0;
  line-height: 1.55;
  color: #8aa0b6;
}

@media (max-width: 640px) {
  .ds-mask {
    align-items: flex-end;
    justify-content: center;
  }
  .sheet {
    width: 100%;
    max-width: 100%;
    height: 88vh;
    border-radius: 16px 16px 0 0;
    animation: sheet-up 0.22s ease-out;
  }
  @keyframes sheet-up {
    from {
      transform: translateY(36px);
      opacity: 0.5;
    }
    to {
      transform: translateY(0);
      opacity: 1;
    }
  }
  .ds-head {
    padding: 14px 14px 12px;
  }
  .ds-body {
    padding: 12px 12px 20px;
  }
  .kv-grid {
    grid-template-columns: 1fr 1fr;
  }
  .field {
    flex-direction: column;
    gap: 3px;
  }
  .field-k {
    width: auto;
  }
}
</style>
