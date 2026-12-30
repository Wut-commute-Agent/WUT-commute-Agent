<template>
  <view class="detail">
    <view class="d-head">
      <view class="d-head-main">
        <text class="d-kicker mono">ROUTE // DETAIL</text>
        <view class="d-title-row">
          <text class="d-title">{{ journey ? journey.title : "路线详情" }}</text>
          <view v-if="journey" class="d-label" :class="`label-${journey.label}`">
            <text>{{ journeyLabelText(journey.label) }}</text>
          </view>
        </view>
      </view>
      <view v-if="collapsible" class="d-close d-collapse" hover-class="d-close-hover" tabindex="0" @click="emit('collapse')">
        <CollapseArrow direction="left" />
      </view>
      <view v-if="closable" class="d-close" hover-class="d-close-hover" @click="emit('close')">
        <UiIcon name="close" :size="16" color="#12375c" />
      </view>
      <view class="d-head-accent">
        <view class="acc-y"></view>
        <view class="acc-c"></view>
      </view>
    </view>

    <!-- 空态 -->
    <view v-if="!journey" class="d-empty">
      <view class="empty-orb">
        <view class="orb-ring"></view>
        <view class="orb-ring delay"></view>
        <UiIcon name="route" :size="54" color="#2e7dc9" />
      </view>
      <text class="empty-title">等待规划指令</text>
      <text class="empty-sub">在右侧对话框输入出发地、目的地与时间，或直接点选一个示例。</text>
      <view class="examples">
        <!-- From Uiverse.io by gharsh11032000 - https://uiverse.io/gharsh11032000/foolish-sloth-90
             MIT License, Copyright (c) gharsh11032000 (Harsh Gupta) -->
        <view
          v-for="(ex, i) in EXAMPLES"
          :key="i"
          class="example"
          hover-class="example-hover"
          @click="emit('example', ex)"
        >
          <text class="example-no mono">{{ String(i + 1).padStart(2, "0") }}</text>
          <text class="example-text">{{ ex }}</text>
          <UiIcon name="arrowRight" :size="13" color="#4c8fcd" />
        </view>
      </view>
      <view class="empty-note">
        <UiIcon name="info" :size="14" color="#6b8dab" />
        <text>页面只渲染算法给出的方案，不自行排序或推算时间；地图为示意底图。</text>
      </view>
    </view>

    <!-- 详情 -->
    <view v-else class="d-body wut-scroll">
      <view class="d-top">
        <view class="top-time">
          <text class="mini-kicker mono">DEPART → ARRIVE</text>
          <view class="top-times">
            <text class="top-start mono">{{ clockHM(summary.depart_at) }}</text>
            <UiIcon name="arrowRight" :size="16" color="#2e7dc9" />
            <text class="top-end mono">{{ clockHM(summary.arrive_at) }}</text>
          </view>
          <text class="top-date">{{ dateMD(summary.depart_at) }} · 全程 {{ durationText(summary.total_minutes) }}</text>
        </view>
        <view class="top-score">
          <text class="mini-kicker mono">SCORE</text>
          <view class="top-score-row">
            <text class="score-total mono">{{ score ? score.total : "—" }}</text>
            <text v-if="score" class="score-unit">分</text>
          </view>
        </view>
        <view class="top-ot" :class="`tone-${tone}`">
          <view class="top-ot-dot"></view>
          <text class="top-ot-label">{{ onTimeLabel(journey.on_time?.level) }}</text>
          <text v-if="probText" class="top-ot-prob mono">{{ probText }}</text>
        </view>
      </view>

      <view class="ot-strip" :class="`tone-${tone}`">
        <view class="ot-main">
          <UiIcon name="clock" :size="14" :color="toneColor" />
          <text class="ot-text">{{ onTimeDetail(journey) }}</text>
        </view>
        <view class="ot-times">
          <text v-if="journey.on_time?.deadline" class="ot-chip mono">到达截止 {{ clockHM(journey.on_time?.deadline) }}</text>
          <text v-if="journey.on_time?.latest_depart_at" class="ot-chip mono">最晚出发 {{ clockHM(journey.on_time?.latest_depart_at) }}</text>
        </view>
      </view>
      <view v-if="journey.on_time?.assumptions?.length" class="assumptions">
        <text class="assume-k mono">ASSUMPTIONS</text>
        <view class="assume-list">
          <text v-for="(a, i) in journey.on_time?.assumptions || []" :key="i" class="assume-item">· {{ a }}</text>
        </view>
      </view>

      <view class="metric-grid">
        <view class="mg lift">
          <text class="mg-k">步行距离</text>
          <text class="mg-v mono">{{ metersText(summary.walk_meters) }}</text>
          <text class="mg-s">{{ walkSub }}</text>
        </view>
        <view class="mg lift">
          <text class="mg-k">候车</text>
          <text class="mg-v mono">{{ minutesDisplay(summary.wait_minutes) }}<text v-if="summary.wait_minutes != null" class="mg-u"> 分钟</text></text>
          <text class="mg-s">{{ waitSub }}</text>
        </view>
        <view class="mg lift">
          <text class="mg-k">乘车</text>
          <text class="mg-v mono">{{ minutesDisplay(summary.ride_minutes) }}<text v-if="summary.ride_minutes != null" class="mg-u"> 分钟</text></text>
          <text class="mg-s">{{ rideSub }}</text>
        </view>
        <view class="mg lift">
          <text class="mg-k">费用</text>
          <text class="mg-v mono">{{ costText }}</text>
          <text class="mg-s">预估费用</text>
        </view>
      </view>

      <view class="sec-head">
        <view class="sec-title-wrap">
          <view class="sec-bar"></view>
          <text class="sec-title">行程时间线</text>
        </view>
        <text class="sec-sub mono">{{ journey.legs.length }} LEGS</text>
      </view>

      <view class="timeline">
        <view v-for="(leg, i) in journey.legs" :key="i" class="leg lift" :class="`mode-${leg.mode}`">
          <view class="leg-time">
            <text class="lt-a mono">{{ clockHM(leg.start_at) }}</text>
            <view class="lt-track">
              <view class="lt-dot"></view>
              <view class="lt-line"></view>
            </view>
            <text class="lt-b mono">{{ clockHM(leg.end_at) }}</text>
          </view>

          <view class="leg-body">
            <view class="leg-head">
              <view class="leg-mode">
                <UiIcon :name="legIcon(leg.mode)" :size="14" color="#1f6fb8" />
                <text class="leg-mode-name">{{ modeLabel(leg.mode) }}</text>
              </view>
              <text class="leg-min mono">{{ leg.minutes }} 分钟</text>
              <text class="leg-conf mono" :class="`conf-${leg.confidence || 'unknown'}`">{{ leg.confidence || "--" }}</text>
            </view>
            <text class="leg-route">{{ leg.from?.name || "--" }} → {{ leg.to?.name || "--" }}</text>

            <!-- 步行 -->
            <view v-if="leg.mode === 'walk'" class="leg-extra">
              <view v-if="leg.road_names && leg.road_names.length" class="roads-row">
                <text class="extra-k">途经</text>
                <text class="extra-v">{{ leg.road_names.join(" → ") }}</text>
              </view>
              <text v-if="leg.distance_m != null" class="leg-sub">约 {{ metersText(leg.distance_m) }}</text>
              <view v-if="leg.steps && leg.steps.length" class="steps">
                <view v-for="s in visibleSteps(leg, i)" :key="s.index" class="step">
                  <text class="step-no mono">{{ String(s.index + 1).padStart(2, "0") }}</text>
                  <text class="step-text">{{ stepText(s) }}</text>
                </view>
                <view v-if="leg.steps.length > 2" class="step-toggle" @click="toggleLeg(i)">
                  <text>{{ expanded[i] ? "收起步骤" : `展开全部 ${leg.steps.length} 步` }}</text>
                  <UiIcon :name="expanded[i] ? 'chevronDown' : 'chevronRight'" :size="12" color="#2d7fc9" />
                </view>
              </view>
            </view>

            <!-- 候车 -->
            <view v-else-if="leg.mode === 'wait'" class="leg-extra">
              <text class="leg-sub">等待约 {{ leg.minutes }} 分钟{{ leg.notes ? ` · ${leg.notes}` : "" }}</text>
            </view>

            <!-- 叮叮车 -->
            <view v-else-if="leg.mode === 'campus_bus'" class="leg-extra">
              <view class="bus-line-row">
                <text class="bus-line">{{ leg.line_name || "校园巴士" }}</text>
                <text v-if="leg.direction" class="bus-tag">{{ leg.direction }}</text>
                <text v-if="leg.vehicle" class="bus-tag">{{ leg.vehicle }}</text>
              </view>
              <view v-if="leg.stops && leg.stops.length" class="stops">
                <view v-for="(s, si) in leg.stops" :key="si" class="stop">
                  <view class="stop-dot" :class="{ first: si === 0, last: si === leg.stops.length - 1 }"></view>
                  <text class="stop-name" :class="{ first: si === 0, last: si === leg.stops.length - 1 }">{{ s }}</text>
                  <view v-if="si < leg.stops.length - 1" class="stop-link"></view>
                </view>
              </view>
              <text v-if="leg.distance_m != null" class="leg-sub">区间距离约 {{ metersText(leg.distance_m) }}</text>
            </view>

            <view v-else class="leg-extra">
              <text class="leg-sub">{{ leg.notes || "路段信息未提供" }}</text>
            </view>

            <view v-if="leg.notes && leg.mode !== 'wait'" class="leg-notes">
              <UiIcon name="info" :size="12" color="#7d9ab5" />
              <text>{{ leg.notes }}</text>
            </view>

            <view class="leg-foot">
              <text class="leg-source">来源 {{ sourceText(leg) }}</text>
              <text v-if="leg.source?.updated_at" class="leg-updated mono">{{ dateMD(leg.source.updated_at) }} 更新</text>
            </view>
          </view>
        </view>
      </view>

      <view v-if="journey.path && journey.path.waypoints && journey.path.waypoints.length" class="sec">
        <view class="sec-head">
          <view class="sec-title-wrap">
            <view class="sec-bar"></view>
            <text class="sec-title">路径节点</text>
          </view>
          <text class="sec-sub mono">{{ journey.path?.nodes?.length ?? 0 }} NODES</text>
        </view>
        <view class="path-box">
          <view v-for="(w, wi) in journey.path.waypoints" :key="wi" class="path-item">
            <view class="path-idx mono">{{ String(wi + 1).padStart(2, "0") }}</view>
            <text class="path-name">{{ w }}</text>
            <view v-if="wi < journey.path.waypoints.length - 1" class="path-arrow">›</view>
          </view>
        </view>
        <view v-if="journey.path.road_names && journey.path.road_names.length" class="path-roads">
          <text class="extra-k">道路</text>
          <text class="extra-v">{{ journey.path.road_names.join(" → ") }}</text>
        </view>
      </view>

      <view v-if="journey.score" class="sec">
        <view class="sec-head">
          <view class="sec-title-wrap">
            <view class="sec-bar"></view>
            <text class="sec-title">评分构成</text>
          </view>
          <text class="sec-sub mono">TOTAL {{ score?.total ?? "—" }}</text>
        </view>
        <view class="score-box">
          <view v-for="row in scoreRows" :key="row.key" class="score-row">
            <text class="sr-label">{{ row.label }}</text>
            <view class="sr-bar">
              <view class="sr-fill" :style="{ width: `${row.pct}%` }"></view>
            </view>
            <text class="sr-val mono">{{ row.value }}</text>
          </view>
          <view v-if="score?.reasons && score.reasons.length" class="reason-list">
            <view v-for="(r, ri) in score.reasons" :key="ri" class="reason-item">
              <view class="reason-dot"></view>
              <text class="reason-text">{{ r }}</text>
            </view>
          </view>
          <text class="fine">评分为算法输出的原始值，仅用于方案排序展示。</text>
        </view>
      </view>

      <view class="sec">
        <view class="sec-head">
          <view class="sec-title-wrap">
            <view class="sec-bar"></view>
            <text class="sec-title">天气与可信度</text>
          </view>
          <text class="sec-sub mono">CONF {{ journey.confidence || "--" }}</text>
        </view>
        <view class="trust-box">
          <view class="trust-row">
            <UiIcon name="cloud" :size="14" color="#2b74b8" />
            <text class="trust-title">天气修正{{ journey.weather_adjustment ? (journey.weather_adjustment.applied ? "已应用" : "未应用") : "未提供" }}</text>
            <text v-if="journey.weather_adjustment?.applied" class="trust-pill">APPLIED</text>
          </view>
          <view v-if="journey.weather_adjustment?.notes && journey.weather_adjustment.notes.length" class="trust-notes">
            <text v-for="(n, ni) in journey.weather_adjustment.notes" :key="ni" class="trust-note">· {{ n }}</text>
          </view>
          <text v-else class="trust-note">{{ journey.weather_adjustment ? "该方案未叠加天气修正。" : "未提供天气修正信息。" }}</text>
          <view class="trust-divider"></view>
          <view class="trust-row">
            <UiIcon name="warning" :size="14" color="#b07a12" />
            <text class="trust-title">未验证条件（{{ journey.unverified_conditions?.length || 0 }}）</text>
          </view>
          <view v-if="journey.unverified_conditions && journey.unverified_conditions.length" class="trust-notes">
            <text v-for="(u, ui) in journey.unverified_conditions" :key="ui" class="trust-note warn">· {{ u }}</text>
          </view>
          <text v-else class="trust-note">未列出额外未验证条件，仍请以实际运营为准。</text>
        </view>
      </view>

      <view class="d-foot">
        <text class="d-foot-text">WUT TRANSIT AGENT · 数据边界与假设见「数据说明」</text>
      </view>
    </view>
  </view>
</template>

<script setup lang="ts">
import { computed, reactive, watch } from "vue";
import type { Journey, Leg, LegStep } from "../types/contract";
import {
  clockHM,
  dateMD,
  durationText,
  journeyLabelText,
  metersText,
  modeLabel,
  onTimeDetail,
  onTimeLabel,
  onTimeTone,
  probabilityText,
} from "../utils/format";
import UiIcon from "./UiIcon.vue";
import CollapseArrow from "./CollapseArrow.vue";

const props = withDefaults(
  defineProps<{
    journey: Journey | null;
    closable?: boolean;
    collapsible?: boolean;
  }>(),
  { closable: false, collapsible: false }
);

const emit = defineEmits<{
  (e: "close"): void;
  (e: "collapse"): void;
  (e: "example", text: string): void;
}>();

const EXAMPLES = [
  "从爱特楼到博学主楼，晚上7点前到",
  "下雨天从爱特楼到博学主楼，晚上7点前到",
  "从爱特楼到学海楼怎么走",
  "今天天气怎么样",
];

const expanded = reactive<Record<number, boolean>>({});

watch(
  () => props.journey?.journey_id,
  () => {
    Object.keys(expanded).forEach((k) => delete expanded[Number(k)]);
  }
);

const summary = computed(() => props.journey!.summary);
const score = computed(() => props.journey?.score || null);
const tone = computed(() => onTimeTone(props.journey?.on_time?.level));
const probText = computed(() => probabilityText(props.journey?.on_time?.probability));

const walkSub = computed(() =>
  summary.value.walk_minutes == null ? "步行用时未提供" : `步行 ${summary.value.walk_minutes} 分钟`
);
const waitSub = computed(() =>
  summary.value.boardings == null ? "登车次数未提供" : `登车 ${summary.value.boardings} 次`
);
const rideSub = computed(() =>
  summary.value.transfers == null ? "换乘次数未提供" : `换乘 ${summary.value.transfers} 次`
);

function minutesDisplay(v?: number | null): string {
  return v == null ? "—" : String(v);
}

const toneColor = computed(() => {
  switch (tone.value) {
    case "safe":
      return "#13976a";
    case "tight":
      return "#b07a12";
    case "late":
      return "#d2314f";
    default:
      return "#54718e";
  }
});

const costText = computed(() => {
  const v = summary.value.cost_cny;
  if (v == null) return "—";
  return `¥${v}`;
});

const BREAKDOWN_LABEL: Record<string, string> = {
  time: "时间成本",
  walk: "步行成本",
  wait: "候车成本",
  boarding: "上下车成本",
  weather: "天气修正",
};

const scoreRows = computed(() => {
  const b = props.journey?.score?.breakdown || {};
  const keys = Object.keys(b);
  const ordered = ["time", "walk", "wait", "boarding", "weather"].filter((k) => keys.includes(k));
  const extra = keys.filter((k) => !ordered.includes(k));
  const all = [...ordered, ...extra];
  const values = all.map((k) => Number(b[k] ?? 0));
  const max = Math.max(1, ...values);
  return all.map((k, i) => ({
    key: k,
    label: BREAKDOWN_LABEL[k] || k,
    value: values[i],
    pct: Math.max(4, Math.round((values[i] / max) * 100)),
  }));
});

function legIcon(mode: string): string {
  if (mode === "walk") return "walk";
  if (mode === "wait") return "clock";
  if (mode === "campus_bus") return "bus";
  return "route";
}

function toggleLeg(index: number) {
  expanded[index] = !expanded[index];
}

function visibleSteps(leg: Leg, index: number): LegStep[] {
  const steps = leg.steps || [];
  if (expanded[index]) return steps;
  return steps.slice(0, 2);
}

function stepText(step: LegStep): string {
  if (step.instruction) return step.instruction;
  const parts = [step.road_name, step.turn, step.distance_m != null ? metersText(step.distance_m) : ""].filter(Boolean);
  return parts.join(" · ") || "直行";
}

function sourceText(leg: Leg): string {
  const t = leg.source?.type;
  if (t === "openstreetmap") return "OpenStreetMap";
  if (t === "manual-estimate") return "人工估算";
  return t || "未标注";
}
</script>

<style scoped>
.detail {
  height: 100%;
  display: flex;
  flex-direction: column;
  background: #f6faff;
  overflow: hidden;
  position: relative;
}

.d-head {
  position: relative;
  flex-shrink: 0;
  padding: 16px 18px 13px;
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
  background: linear-gradient(120deg, #071c33 0%, #0b2f55 55%, #0b3a68 100%);
  border-bottom: 1px solid rgba(111, 227, 255, 0.35);
  overflow: hidden;
}

.d-head::before {
  content: "";
  position: absolute;
  inset: 0;
  background-image:
    linear-gradient(rgba(111, 227, 255, 0.06) 1px, transparent 1px),
    linear-gradient(90deg, rgba(111, 227, 255, 0.06) 1px, transparent 1px);
  background-size: 22px 22px;
  pointer-events: none;
}

.d-head-main {
  position: relative;
  z-index: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.d-kicker {
  color: var(--cyan);
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.2em;
}

.d-title-row {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.d-title {
  font-size: 19px;
  font-weight: 700;
  color: #ffffff;
  letter-spacing: 0.01em;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.d-label {
  flex-shrink: 0;
  font-size: 10px;
  font-weight: 700;
  padding: 2px 6px;
  border-radius: 6px;
  letter-spacing: 0.06em;
}

.d-label.label-recommended {
  color: #08203a;
  background: var(--yellow);
}

.d-label.label-alternative {
  color: #cfe9ff;
  background: rgba(31, 122, 224, 0.45);
  border: 1px solid rgba(111, 227, 255, 0.45);
}

.d-label.label-fastest {
  color: #ffd7e5;
  background: rgba(255, 77, 141, 0.32);
  border: 1px solid rgba(255, 77, 141, 0.55);
}

.d-label.label-route,
.d-label:not(.label-recommended):not(.label-alternative):not(.label-fastest) {
  color: #d9efff;
  background: rgba(63, 169, 255, 0.25);
  border: 1px solid rgba(111, 227, 255, 0.35);
}

.d-close {
  position: relative;
  z-index: 2;
  width: 30px;
  height: 30px;
  border: 1px solid rgba(150, 205, 238, 0.6);
  background: linear-gradient(105deg, #eaf6fd 0%, #eaf6fd 36%, #ffffff 50%, #eaf6fd 64%, #e2f1fb 100%);
  border-radius: 8px;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  cursor: pointer;
  overflow: hidden;
  box-shadow: 0 2px 8px rgba(9, 40, 74, 0.28);
}

.d-close::after {
  content: "";
  position: absolute;
  left: -40%;
  right: -40%;
  top: 50%;
  z-index: 1;
  height: 42%;
  transform: translateY(-50%) skewX(-24deg);
  background: rgba(255, 255, 255, 0.55);
  pointer-events: none;
  transition: opacity 0.2s ease;
}

.d-close.d-collapse::before {
  content: "";
  position: absolute;
  inset: 0;
  z-index: 0;
  background: #111111;
  opacity: 0;
  pointer-events: none;
  transition: opacity 0.2s ease;
}

.d-close.d-collapse :deep(.ca-wrap) {
  position: relative;
  z-index: 2;
}

@media (hover: hover) and (pointer: fine) {
  .d-close.d-collapse:hover::before {
    opacity: 1;
  }

  .d-close.d-collapse:hover::after {
    opacity: 0.16;
  }
}

.d-close.d-collapse:focus-visible::before {
  opacity: 1;
}

.d-close.d-collapse:focus-visible::after {
  opacity: 0.16;
}

.d-close.d-collapse:focus-visible {
  outline: 2px solid #2e7dc9;
  outline-offset: 2px;
}

.d-close-hover {
  filter: brightness(1.06);
}

.d-head-accent {
  position: absolute;
  right: 0;
  bottom: 0;
  display: flex;
  gap: 2px;
}

.acc-y {
  width: 52px;
  height: 3px;
  background: var(--yellow);
}

.acc-c {
  width: 14px;
  height: 3px;
  background: var(--cyan);
}

/* ---------- 空态 ---------- */
.d-empty {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 24px 22px;
  text-align: center;
  background:
    radial-gradient(circle at 50% 32%, rgba(111, 227, 255, 0.14), transparent 46%),
    linear-gradient(180deg, #f7fbff 0%, #eef6ff 100%);
}

.empty-orb {
  position: relative;
  width: 110px;
  height: 110px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  background: radial-gradient(circle at 38% 30%, #ffffff, #dcefff);
  border: 1px solid #c3e1fb;
  box-shadow: inset 0 0 26px rgba(63, 169, 255, 0.16), 0 12px 30px rgba(20, 80, 140, 0.1);
  margin-bottom: 18px;
}

.orb-ring {
  position: absolute;
  inset: -8px;
  border-radius: 50%;
  border: 1px dashed rgba(63, 169, 255, 0.36);
  animation: spin 26s linear infinite;
}

.orb-ring.delay {
  inset: -18px;
  border-color: rgba(255, 210, 74, 0.34);
  animation-direction: reverse;
  animation-duration: 38s;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}

.empty-title {
  font-size: 19px;
  font-weight: 700;
  color: #10365a;
  letter-spacing: 0.04em;
}

.empty-sub {
  margin-top: 7px;
  font-size: 12.5px;
  line-height: 1.7;
  color: #5b7b99;
  max-width: 340px;
}

.examples {
  margin-top: 20px;
  width: 100%;
  max-width: 360px;
  display: flex;
  flex-direction: column;
  gap: 7px;
}

/* From Uiverse.io by gharsh11032000 - https://uiverse.io/gharsh11032000/foolish-sloth-90
   MIT License, Copyright (c) gharsh11032000 (Harsh Gupta) */
.example {
  position: relative;
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 9px 11px;
  background: rgba(255, 255, 255, 0.86);
  border: 1px solid #d2e5f8;
  border-radius: 8px;
  cursor: pointer;
  overflow: hidden;
  transition: transform 0.3s cubic-bezier(0.23, 1, 0.32, 1), box-shadow 0.3s cubic-bezier(0.23, 1, 0.32, 1),
    border-color 0.3s ease;
  text-align: left;
}

.example::before {
  content: "";
  position: absolute;
  inset: 0;
  margin: auto;
  width: 50px;
  height: 50px;
  border-radius: inherit;
  z-index: 0;
  background-color: #c7e6ff;
  transform: scale(0);
  pointer-events: none;
  transition: transform 0.6s cubic-bezier(0.23, 1, 0.32, 1);
}

.example-no,
.example-text,
.example :deep(.ui-icon) {
  position: relative;
  z-index: 1;
}

@media (hover: hover) and (pointer: fine) {
  .example:hover::before {
    transform: scale(9);
  }

  .example:hover {
    transform: scale(1.1);
    border-color: var(--blue-bright);
    box-shadow: 0 0 20px rgba(63, 169, 255, 0.4);
    z-index: 1;
  }
}

.example-hover::before {
  transform: scale(9);
}

.example-hover {
  border-color: var(--blue-bright);
  box-shadow: 0 0 20px rgba(63, 169, 255, 0.4);
}

.example:active {
  transform: scale(1);
}

.example-no {
  font-size: 11px;
  font-weight: 700;
  color: var(--blue);
  letter-spacing: 0.08em;
  flex-shrink: 0;
}

.example-text {
  flex: 1;
  font-size: 12.5px;
  color: #2c4d6e;
  line-height: 1.4;
}

.empty-note {
  display: flex;
  align-items: flex-start;
  gap: 7px;
  margin-top: 20px;
  max-width: 340px;
  font-size: 11px;
  line-height: 1.65;
  color: #6f8aa4;
  text-align: left;
}

/* ---------- 详情主体 ---------- */
.d-body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 15px 16px 18px;
}

.d-top {
  display: flex;
  align-items: flex-end;
  gap: 14px;
  flex-wrap: wrap;
  padding: 14px 14px 13px;
  background: #ffffff;
  border: 1px solid #d5e7fa;
  border-radius: 10px;
  box-shadow: 0 4px 14px rgba(12, 52, 100, 0.05);
}

.top-time {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin-right: auto;
}

.mini-kicker {
  font-size: 9.5px;
  font-weight: 700;
  letter-spacing: 0.16em;
  color: #6d90b1;
}

.top-times {
  display: flex;
  align-items: center;
  gap: 8px;
}

.top-start,
.top-end {
  font-size: 27px;
  font-weight: 600;
  line-height: 1;
  color: #0a2542;
}

.top-end {
  color: #16558f;
}

.top-date {
  font-size: 11px;
  color: #6f8aa4;
}

.top-score {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 4px;
}

.top-score-row {
  display: flex;
  align-items: baseline;
  gap: 3px;
}

.score-total {
  font-size: 27px;
  font-weight: 600;
  color: #143e6a;
  line-height: 1;
}

.score-unit {
  font-size: 11px;
  color: #6b86a2;
}

.top-ot {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 5px 9px;
  border-radius: 6px;
  border: 1px solid transparent;
  flex-shrink: 0;
}

.top-ot.tone-safe {
  color: #0b6b49;
  background: #e6f9f1;
  border-color: #b3e6d0;
}

.top-ot.tone-tight {
  color: #8a5a00;
  background: #fff6e0;
  border-color: #f4d391;
}

.top-ot.tone-late {
  color: #a3223c;
  background: #ffe9ee;
  border-color: #ffb8c6;
}

.top-ot.tone-unknown {
  color: #4c6884;
  background: #eef5fc;
  border-color: #c8dcef;
}

.top-ot-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
}

.top-ot-label {
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.03em;
}

.top-ot-prob {
  font-size: 13px;
  font-weight: 700;
}

.ot-strip {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  flex-wrap: wrap;
  margin-top: 9px;
  padding: 9px 11px;
  border-radius: 8px;
  border: 1px solid #d5e7fa;
  background: #ffffff;
}

.ot-strip.tone-safe {
  border-left: 3px solid var(--green);
}

.ot-strip.tone-tight {
  border-left: 3px solid var(--amber);
}

.ot-strip.tone-late {
  border-left: 3px solid var(--red);
}

.ot-strip.tone-unknown {
  border-left: 3px solid #9db6cd;
}

.ot-main {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.ot-text {
  font-size: 12.5px;
  font-weight: 600;
  color: #21486e;
}

.ot-times {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.ot-chip {
  font-size: 10.5px;
  color: #4c6d8c;
  background: #eff6fd;
  border: 1px solid #d5e6f6;
  border-radius: 6px;
  padding: 2px 6px;
  letter-spacing: 0.02em;
  white-space: nowrap;
}

.assumptions {
  margin-top: 8px;
  padding: 0 4px;
  display: flex;
  align-items: flex-start;
  gap: 8px;
}

.assume-k {
  flex-shrink: 0;
  font-size: 9px;
  font-weight: 700;
  color: #7f9ab4;
  letter-spacing: 0.1em;
  line-height: 1.9;
}

.assume-list {
  display: flex;
  flex-direction: column;
  gap: 1px;
}

.assume-item {
  font-size: 10.5px;
  line-height: 1.55;
  color: #7b94ac;
}

.metric-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 8px;
  margin-top: 10px;
}

.mg {
  padding: 9px 10px;
  background: #ffffff;
  border: 1px solid #d9e9f9;
  border-radius: 10px;
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}

.mg-k {
  font-size: 10.5px;
  color: #7c94ad;
  letter-spacing: 0.04em;
}

.mg-v {
  font-size: 19px;
  font-weight: 600;
  color: #123f6c;
  line-height: 1.15;
  white-space: nowrap;
}

.mg-u {
  font-size: 10.5px;
  font-weight: 500;
  color: #6f89a3;
  font-family: var(--font-sans);
}

.mg-s {
  font-size: 10px;
  color: #8aa1b8;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.sec {
  margin-top: 16px;
}

.sec-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin: 16px 2px 8px;
}

.sec-title-wrap {
  display: flex;
  align-items: center;
  gap: 7px;
}

.sec-bar {
  width: 3px;
  height: 13px;
  background: linear-gradient(180deg, var(--blue-bright), #8bcbff);
  border-radius: 1px;
}

.sec-title {
  font-size: 13.5px;
  font-weight: 700;
  color: #10365a;
  letter-spacing: 0.04em;
}

.sec-sub {
  font-size: 9.5px;
  font-weight: 700;
  letter-spacing: 0.12em;
  color: #8fa8be;
}

/* ----- 时间线 ----- */
.timeline {
  display: flex;
  flex-direction: column;
  gap: 9px;
}

.leg {
  display: flex;
  gap: 9px;
  background: #ffffff;
  border: 1px solid #d8e8f8;
  border-radius: 10px;
  padding: 10px 11px 9px 9px;
}

.leg-time {
  width: 46px;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 0;
  padding-top: 1px;
}

.lt-a,
.lt-b {
  font-size: 12.5px;
  font-weight: 600;
  color: #234f7c;
  line-height: 1.1;
  letter-spacing: 0.02em;
}

.lt-b {
  color: #6b86a2;
}

.lt-track {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 2px;
  padding: 3px 0;
}

.lt-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--blue-bright);
  box-shadow: 0 0 0 2px rgba(63, 169, 255, 0.18);
}

.leg.mode-wait .lt-dot {
  background: var(--yellow-deep);
  box-shadow: 0 0 0 2px rgba(255, 176, 32, 0.18);
}

.leg.mode-campus_bus .lt-dot {
  background: var(--pink);
  box-shadow: 0 0 0 2px rgba(255, 77, 141, 0.16);
}

.lt-line {
  width: 1px;
  flex: 1;
  min-height: 16px;
  background: linear-gradient(180deg, #b5d6f6, #dcecfb);
}

.leg-body {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.leg-head {
  display: flex;
  align-items: center;
  gap: 7px;
}

.leg-mode {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 6px;
  background: #edf6ff;
  border: 1px solid #cfe5fa;
  border-radius: 6px;
}

.leg-mode-name {
  font-size: 10.5px;
  font-weight: 700;
  color: #1f64a8;
  letter-spacing: 0.04em;
}

.leg-min {
  font-size: 12px;
  font-weight: 600;
  color: #1a4c7e;
}

.leg-conf {
  margin-left: auto;
  font-size: 9.5px;
  font-weight: 700;
  color: #50708f;
  border: 1px solid #c7dcef;
  border-radius: 6px;
  padding: 1px 4px;
  background: #f4faff;
}

.leg-conf.conf-L0 {
  color: #8a5a00;
  border-color: #f0cf85;
  background: #fff8e8;
}

.leg-route {
  font-size: 12.5px;
  font-weight: 600;
  color: #234969;
  line-height: 1.45;
}

.leg-extra {
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding-top: 1px;
}

.roads-row {
  display: flex;
  gap: 6px;
  align-items: flex-start;
}

.extra-k {
  flex-shrink: 0;
  font-size: 10px;
  color: #7c94ad;
  line-height: 1.7;
  letter-spacing: 0.04em;
}

.extra-v {
  font-size: 11px;
  line-height: 1.6;
  color: #4f6f8e;
  word-break: break-all;
}

.leg-sub {
  font-size: 11px;
  line-height: 1.55;
  color: #607f9d;
}

.steps {
  margin-top: 3px;
  padding: 4px 7px 3px;
  background: #f5faff;
  border: 1px solid #e0eefb;
  border-radius: 6px;
}

.step {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  padding: 3px 0;
}

.step-no {
  font-size: 9.5px;
  font-weight: 700;
  color: #3f86c9;
  line-height: 1.9;
  flex-shrink: 0;
}

.step-text {
  font-size: 11px;
  line-height: 1.65;
  color: #436480;
}

.step-toggle {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  margin-top: 2px;
  padding: 2px 0;
  font-size: 10.5px;
  font-weight: 600;
  color: #2d7fc9;
  cursor: pointer;
}

.bus-line-row {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.bus-line {
  font-size: 13px;
  font-weight: 700;
  color: #a12659;
}

.bus-tag {
  font-size: 10px;
  color: #8a4c66;
  background: #fff0f6;
  border: 1px solid #ffd0e2;
  border-radius: 6px;
  padding: 1px 5px;
}

.stops {
  margin-top: 3px;
  padding: 3px 0 1px 3px;
  display: flex;
  flex-direction: column;
  gap: 0;
}

.stop {
  position: relative;
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 2px 0;
}

.stop-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  border: 1.5px solid #c07b98;
  background: #ffffff;
  flex-shrink: 0;
  z-index: 1;
}

.stop-dot.first {
  border-color: var(--pink);
  background: var(--pink);
}

.stop-dot.last {
  border-color: #1f7ae0;
  background: #1f7ae0;
}

.stop-name {
  font-size: 11px;
  color: #58708a;
  line-height: 1.5;
}

.stop-name.first {
  color: #a12659;
  font-weight: 600;
}

.stop-name.last {
  color: #1a5e9e;
  font-weight: 600;
}

.stop-link {
  position: absolute;
  left: 3px;
  top: 11px;
  width: 1px;
  height: 8px;
  background: #e4bfce;
}

.leg-notes {
  display: flex;
  align-items: flex-start;
  gap: 5px;
  font-size: 10.5px;
  line-height: 1.55;
  color: #7991a8;
}

.leg-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-top: 1px;
  flex-wrap: wrap;
}

.leg-source {
  font-size: 10px;
  color: #8ba2b8;
}

.leg-updated {
  font-size: 9.5px;
  color: #9bb0c4;
}

/* ----- 路径 / 评分 / 可信度 ----- */
.path-box {
  background: #ffffff;
  border: 1px solid #d8e8f8;
  border-radius: 10px;
  padding: 6px 10px;
}

.path-item {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 4px 0;
  border-bottom: 1px dashed #e3eefb;
}

.path-item:last-child {
  border-bottom: none;
}

.path-idx {
  font-size: 9.5px;
  font-weight: 700;
  color: #7fa4c7;
  letter-spacing: 0.05em;
  flex-shrink: 0;
}

.path-name {
  font-size: 11.5px;
  color: #34587a;
  line-height: 1.5;
  flex: 1;
}

.path-arrow {
  color: #b4cbe0;
  font-size: 13px;
  line-height: 1;
}

.path-roads {
  display: flex;
  gap: 6px;
  margin: 6px 4px 0;
}

.score-box {
  background: #ffffff;
  border: 1px solid #d8e8f8;
  border-radius: 10px;
  padding: 11px 12px 9px;
}

.score-row {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 3px 0;
}

.sr-label {
  width: 68px;
  flex-shrink: 0;
  font-size: 11px;
  color: #557493;
}

.sr-bar {
  flex: 1;
  height: 5px;
  background: #eaf3fc;
  border-radius: 8px;
  overflow: hidden;
}

.sr-fill {
  height: 100%;
  background: linear-gradient(90deg, #6fc2ff, #1f7ae0);
  border-radius: 8px;
}

.sr-val {
  width: 34px;
  text-align: right;
  flex-shrink: 0;
  font-size: 11.5px;
  font-weight: 600;
  color: #2b567f;
}

.reason-list {
  margin-top: 8px;
  padding-top: 7px;
  border-top: 1px dashed #e0edfa;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.reason-item {
  display: flex;
  align-items: flex-start;
  gap: 6px;
}

.reason-dot {
  width: 4px;
  height: 4px;
  margin-top: 7px;
  background: #7db9ed;
  transform: rotate(45deg);
  flex-shrink: 0;
}

.reason-text {
  font-size: 11px;
  line-height: 1.65;
  color: #486987;
}

.fine {
  display: block;
  margin-top: 7px;
  font-size: 9.5px;
  line-height: 1.5;
  color: #93a9bd;
}

.trust-box {
  background: #ffffff;
  border: 1px solid #d8e8f8;
  border-radius: 10px;
  padding: 10px 12px;
}

.trust-row {
  display: flex;
  align-items: center;
  gap: 6px;
}

.trust-title {
  font-size: 12px;
  font-weight: 600;
  color: #335779;
}

.trust-pill {
  margin-left: auto;
  font-family: var(--font-mono);
  font-size: 9px;
  font-weight: 700;
  letter-spacing: 0.1em;
  color: #0b2239;
  background: var(--cyan);
  border-radius: 6px;
  padding: 1px 5px;
}

.trust-notes {
  display: flex;
  flex-direction: column;
  gap: 2px;
  margin-top: 5px;
  padding-left: 20px;
}

.trust-note {
  font-size: 10.5px;
  line-height: 1.6;
  color: #64829f;
}

.trust-note.warn {
  color: #8a6a22;
}

.trust-divider {
  height: 1px;
  margin: 9px 0;
  background-image: linear-gradient(90deg, #d9e8f6 55%, transparent 45%);
  background-size: 8px 1px;
}

.d-foot {
  margin-top: 16px;
  padding: 10px 2px 4px;
  border-top: 1px solid #e1edf9;
}

.d-foot-text {
  font-family: var(--font-mono);
  font-size: 9.5px;
  letter-spacing: 0.12em;
  color: #a3b6c8;
}

@media (max-width: 640px) {
  .d-head {
    padding: 12px 13px 10px;
  }
  .d-title {
    font-size: 16px;
  }
  .d-body {
    padding: 12px 11px 16px;
  }
  .metric-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .top-start,
  .top-end {
    font-size: 24px;
  }
  .top-score {
    display: none;
  }
}
</style>
