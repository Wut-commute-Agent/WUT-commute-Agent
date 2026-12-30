<template>
  <view class="mp-root">
    <view class="mp-bar">
      <view class="mp-bar-main">
        <view class="mp-dot" :class="barTone"></view>
        <text class="mp-bar-text">{{ barText }}</text>
      </view>
      <view class="mp-bar-btns">
        <view class="mp-icon-btn" :class="{ disabled: loadingPlaces }" title="重新加载地点目录" @click="reload">
          <UiIcon name="fit" :size="13" color="#1f6fb8" />
        </view>
        <view class="mp-icon-btn" :class="{ active: configOpen }" title="接口配置" @click="configOpen = !configOpen">
          <UiIcon name="layers" :size="13" color="#1f6fb8" />
        </view>
      </view>
    </view>

    <view v-if="configOpen" class="mp-config">
      <text class="mp-k mono">JAVA API BASE</text>
      <view class="mp-config-row">
        <input
          class="mp-config-input"
          type="text"
          v-model="javaInput"
          placeholder="/api"
          placeholder-style="color:#93aac2"
        />
        <view class="mp-mini-btn primary" @click="applyConfig">应用</view>
        <view class="mp-mini-btn" @click="configOpen = false">取消</view>
      </view>
      <text class="mp-config-hint">默认走 Vite 代理 /api → http://127.0.0.1:8080；也可填完整地址，如 http://127.0.0.1:8080。</text>
    </view>

    <scroll-view class="mp-body wut-scroll" scroll-y>
      <view class="mp-form">
        <view class="mp-places">
          <view class="mp-place-field" :class="{ active: pickerFor === 'origin' }" @click="openPicker('origin')">
            <view class="mp-place-mark origin"><text>A</text></view>
            <view class="mp-place-main">
              <text class="mp-place-k mono">ORIGIN // 起点</text>
              <text class="mp-place-name" :class="{ empty: !originId }">{{ originName }}</text>
            </view>
            <text v-if="originCampus" class="mp-campus">{{ originCampus }}</text>
          </view>

          <view class="mp-swap" title="交换起终点" @click="swapPlaces">
            <UiIcon name="swap" :size="15" color="#1f6fb8" />
          </view>

          <view class="mp-place-field" :class="{ active: pickerFor === 'destination' }" @click="openPicker('destination')">
            <view class="mp-place-mark dest"><text>B</text></view>
            <view class="mp-place-main">
              <text class="mp-place-k mono">DESTINATION // 终点</text>
              <text class="mp-place-name" :class="{ empty: !destinationId }">{{ destinationName }}</text>
            </view>
            <text v-if="destinationCampus" class="mp-campus">{{ destinationCampus }}</text>
          </view>
        </view>

        <view v-if="pickerFor" class="mp-picker">
          <view class="mp-picker-head">
            <text class="mp-picker-title">选择{{ pickerFor === "origin" ? "起点" : "终点" }}</text>
            <view class="mp-picker-close" @click="pickerFor = null">
              <UiIcon name="close" :size="13" color="#5c7894" />
            </view>
          </view>
          <view class="mp-search-wrap">
            <UiIcon name="pin" :size="13" color="#6c8cab" />
            <input
              class="mp-search"
              type="text"
              v-model="placeKeyword"
              placeholder="搜索地点名称…"
              placeholder-style="color:#93aac2"
            />
          </view>
          <scroll-view class="mp-campus-strip" scroll-x>
            <view
              v-for="c in campusOptions"
              :key="c"
              class="mp-campus-chip"
              :class="{ active: campusFilter === c }"
              @click="campusFilter = c"
            >
              <text>{{ c }}</text>
            </view>
          </scroll-view>
          <scroll-view v-if="filteredPlaces.length" class="mp-place-list" scroll-y>
            <view
              v-for="p in filteredPlaces"
              :key="p.id"
              class="mp-place-opt"
              :class="{ picked: p.id === currentPickedId }"
              @click="choosePlace(p)"
            >
              <text class="mp-place-opt-name">{{ p.name }}</text>
              <text class="mp-place-opt-campus">{{ p.campus }}</text>
              <UiIcon v-if="p.id === currentPickedId" name="check" :size="13" color="#1f7ae0" />
            </view>
          </scroll-view>
          <view v-else class="mp-empty-line">没有匹配的地点，换个关键词或校区试试。</view>
        </view>

        <view class="mp-time">
          <text class="mp-k mono">TIME MODE // 时间</text>
          <view class="mp-seg">
            <view class="mp-seg-item" :class="{ active: timeMode === 'depart_now' }" @click="setTimeMode('depart_now')">
              <UiIcon name="clock" :size="12" :color="timeMode === 'depart_now' ? '#0b3d6d' : '#6e8cab'" />
              <text>现在出发</text>
            </view>
            <view class="mp-seg-item" :class="{ active: timeMode === 'arrive_by' }" @click="setTimeMode('arrive_by')">
              <UiIcon name="pin" :size="12" :color="timeMode === 'arrive_by' ? '#0b3d6d' : '#6e8cab'" />
              <text>指定时间到达</text>
            </view>
          </view>

          <view v-if="timeMode === 'arrive_by'" class="mp-arrive">
            <view class="mp-dt">
              <view class="mp-dt-top">
                <view class="mp-dt-top-main">
                  <view class="mp-dt-k-row">
                    <UiIcon name="clock" :size="12" color="#2e7dc9" />
                    <text class="mp-dt-k mono">ARRIVAL // 到达时间</text>
                  </view>
                  <view class="mp-dt-value-row">
                    <text class="mp-dt-date">{{ arriveDateLabel }}</text>
                    <text class="mp-dt-time mono">{{ arriveTime }}</text>
                  </view>
                </view>
                <view class="mp-dt-quick">
                  <view class="mp-dt-quick-btn" @click="quickArrive(1)">+1h</view>
                  <view class="mp-dt-quick-btn" @click="quickArrive(2)">+2h</view>
                </view>
              </view>

              <view class="mp-dt-section">
                <view class="mp-dt-section-head">
                  <text class="mp-k mono">DATE // 日期</text>
                  <text class="mp-dt-tip">未来 72 小时</text>
                </view>
                <view class="mp-dt-days">
                  <view
                    v-for="d in dateChoices"
                    :key="d.date"
                    class="mp-dt-day"
                    :class="{ active: d.date === arriveDate }"
                    @click="pickDate(d.date)"
                  >
                    <text class="mp-dt-day-rel">{{ d.rel }}</text>
                    <text class="mp-dt-day-date mono">{{ d.mmdd }}</text>
                    <text class="mp-dt-day-week">{{ d.week }}</text>
                  </view>
                </view>
              </view>

              <view class="mp-dt-section">
                <view class="mp-dt-section-head">
                  <text class="mp-k mono">HOUR // 小时</text>
                  <text class="mp-dt-tip">24 小时制 · 北京时间</text>
                </view>
                <view class="mp-dt-hours">
                  <view
                    v-for="h in HOURS"
                    :key="h"
                    class="mp-dt-cell"
                    :class="{ active: h === arriveHour, disabled: hourDisabled(h) }"
                    @click="pickHour(h)"
                  >
                    {{ h }}
                  </view>
                </view>
              </view>

              <view class="mp-dt-section">
                <view class="mp-dt-section-head">
                  <text class="mp-k mono">MINUTE // 分钟</text>
                  <text class="mp-dt-tip">5 分钟步进</text>
                </view>
                <view class="mp-dt-minutes">
                  <view
                    v-for="m in MINUTES"
                    :key="m"
                    class="mp-dt-cell"
                    :class="{ active: m === arriveMinute, disabled: minuteDisabled(m) }"
                    @click="pickMinute(m)"
                  >
                    {{ m }}
                  </view>
                </view>
              </view>
            </view>
            <text v-if="timeError" class="mp-inline-error">{{ timeError }}</text>
          </view>
        </view>

        <view v-if="inlineError" class="mp-inline-error mp-inline-block">{{ inlineError }}</view>

        <view class="mp-submit-row">
          <view
            class="mp-submit"
            :class="{ disabled: submitDisabled }"
            @click="search"
          >
            <view v-if="busy" class="mp-spinner"></view>
            <UiIcon v-else name="route" :size="15" color="#ffffff" />
            <text class="mp-submit-text">{{ busy ? "查询中…" : "开始查询" }}</text>
          </view>
          <text class="mp-submit-note">JAVA → 常驻 C++ 规划器</text>
        </view>
      </view>

      <view v-if="loadingPlaces" class="mp-pending">
        <view class="typing">
          <view class="typing-dot"></view>
          <view class="typing-dot"></view>
          <view class="typing-dot"></view>
        </view>
        <text class="mp-pending-text">正在加载 Java 地点目录…</text>
      </view>

      <view v-else-if="loadError" class="mp-error">
        <view class="mp-error-head">
          <view class="mp-error-ic"><UiIcon name="warning" :size="15" color="#c0392b" /></view>
          <text class="mp-error-title">{{ loadError.title }}</text>
          <text v-if="loadError.code" class="mp-badge mono">{{ loadError.code }}</text>
        </view>
        <text class="mp-error-msg">{{ loadError.message }}</text>
        <text class="mp-error-hint">{{ loadError.hint }}</text>
        <view class="mp-error-actions">
          <view class="mp-retry" @click="reload">重新加载地点</view>
          <text v-if="loadError.requestId" class="mp-err-meta mono">REQ {{ loadError.requestId }}</text>
        </view>
      </view>

      <view v-else-if="busy" class="mp-pending">
        <view class="typing">
          <view class="typing-dot"></view>
          <view class="typing-dot"></view>
          <view class="typing-dot"></view>
        </view>
        <text class="mp-pending-text">Java 正在调用常驻规划器计算路线…</text>
      </view>

      <view v-else-if="error" class="mp-error">
        <view class="mp-error-head">
          <view class="mp-error-ic"><UiIcon name="warning" :size="15" color="#c0392b" /></view>
          <text class="mp-error-title">{{ error.title }}</text>
          <text v-if="error.code" class="mp-badge mono">{{ error.code }}</text>
        </view>
        <text class="mp-error-msg">{{ error.message }}</text>
        <text class="mp-error-hint">{{ error.hint }}</text>
        <view class="mp-error-actions">
          <view class="mp-retry" @click="search">重新查询</view>
          <text class="mp-err-meta mono">HTTP {{ error.status || "NETWORK" }}</text>
        </view>
        <text v-if="error.requestId" class="mp-err-req mono">REQUEST {{ error.requestId }}</text>
      </view>

      <template v-else-if="result">
        <view v-if="journeyList.length" class="mp-result">
          <view class="mp-result-head">
            <text class="mp-result-title">查询结果</text>
            <text class="mp-result-sub mono">{{ result.graphVersion || graphVersion || "JAVA" }} · {{ journeyList.length }} 个方案</text>
          </view>
          <view v-if="warnings.length" class="mp-warnings">
            <text v-for="(w, wi) in warnings" :key="wi" class="mp-warning">· {{ w }}</text>
          </view>
          <view class="mp-cards">
            <JourneyCard
              v-for="j in journeyList"
              :key="j.journey_id"
              :journey="j"
              :selected="j.journey_id === selectedId"
              :expanded="j.journey_id === expandedCardId"
              @select="(id) => emit('select', id)"
              @toggle="toggleCard"
            />
          </view>
          <text class="mp-foot">来源：Java /api/v1/route-queries · 图 {{ result.graphVersion || graphVersion || "--" }}</text>
        </view>

        <template v-else>
          <view v-if="noRouteError" class="mp-error is-warn">
            <view class="mp-error-head">
              <view class="mp-error-ic warn"><UiIcon name="warning" :size="15" color="#a06a0e" /></view>
              <text class="mp-error-title">{{ noRouteError.title }}</text>
              <text v-if="noRouteError.code" class="mp-badge warn mono">{{ noRouteError.code }}</text>
            </view>
            <text class="mp-error-msg">{{ noRouteError.message }}</text>
            <text class="mp-error-hint">{{ noRouteError.hint }}</text>
          </view>

          <view v-if="partialJourney" class="mp-partial">
            <view class="mp-partial-note">
              <UiIcon name="warning" :size="13" color="#a06a0e" />
              <text>以下为 fastest_partial「最快参考」，只表示当前条件下的最快可达结果，不代表能准时到达。</text>
            </view>
            <JourneyCard
              :journey="partialJourney"
              :selected="partialJourney.journey_id === selectedId"
              :expanded="partialJourney.journey_id === expandedCardId"
              @select="selectPartial"
              @toggle="toggleCard"
            />
          </view>

          <view v-if="warnings.length" class="mp-warnings">
            <text v-for="(w, wi) in warnings" :key="wi" class="mp-warning">· {{ w }}</text>
          </view>
        </template>
      </template>

      <view v-else class="mp-hint">
        <view class="mp-hint-orb">
          <UiIcon name="route" :size="30" color="#2e7dc9" />
        </view>
        <text class="mp-hint-title">手动查询校园路线</text>
        <text class="mp-hint-sub">选择起点与终点，可选择“现在出发”或“指定时间到达”。结果会同时联动左侧详情与地图。</text>
        <view class="mp-flow">
          <text class="mp-flow-step mono">GET /api/v1/places</text>
          <text class="mp-flow-arrow">→</text>
          <text class="mp-flow-step mono">POST /api/v1/route-queries</text>
          <text class="mp-flow-arrow">→</text>
          <text class="mp-flow-step mono">Java 常驻 C++</text>
        </view>
      </view>
    </scroll-view>
  </view>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import type { Journey } from "../types/contract";
import UiIcon from "./UiIcon.vue";
import JourneyCard from "./JourneyCard.vue";
import { readJavaApiBase, saveJavaApiBase } from "../api/config";
import {
  javaHealth,
  javaPlaces,
  javaQueryRoute,
  parseJavaRouteError,
  type JavaHealth,
  type JavaPlace,
  type JavaRouteQuery,
  type JavaRouteResponse,
  type JavaTimeMode,
  type JavaUiError,
} from "../api/manualRoute";
import {
  arriveDateRange,
  beijingParts,
  beijingIsoFromParts,
  defaultArriveParts,
  validateArriveByParts,
} from "../utils/beijingTime";

type PickerFor = "origin" | "destination";
type PanelTone = "checking" | "online" | "offline";

const props = withDefaults(
  defineProps<{
    selectedId?: string | null;
  }>(),
  { selectedId: null }
);

const emit = defineEmits<{
  (e: "route", journeys: Journey[], selectedId: string): void;
  (e: "select", journeyId: string): void;
  (e: "clear"): void;
  (e: "status", payload: { tone: PanelTone; text: string }): void;
}>();

const base = ref(readJavaApiBase());
const javaInput = ref(base.value);
const configOpen = ref(false);

const places = ref<JavaPlace[]>([]);
const graphVersion = ref("");
const health = ref<JavaHealth | null>(null);
const loadingPlaces = ref(false);
const placesLoaded = ref(false);
const loadError = ref<JavaUiError | null>(null);
let loadSeq = 0;

const originId = ref("");
const destinationId = ref("");
const pickerFor = ref<PickerFor | null>(null);
const placeKeyword = ref("");
const campusFilter = ref("全部");

const timeMode = ref<JavaTimeMode>("depart_now");
const initialArrive = defaultArriveParts();
const arriveDate = ref(initialArrive.date);
const arriveTime = ref(initialArrive.time);
const dateRange = ref(arriveDateRange());
const timeError = ref("");
const inlineError = ref("");

const HOURS = Array.from({ length: 24 }, (_, i) => (i < 10 ? `0${i}` : String(i)));
const MINUTES = Array.from({ length: 12 }, (_, i) => (i * 5 < 10 ? `0${i * 5}` : String(i * 5)));
const WEEKDAYS = ["周日", "周一", "周二", "周三", "周四", "周五", "周六"];

function parseDateParts(dateStr: string): [number, number, number] {
  const [y, m, d] = dateStr.split("-").map(Number);
  return [y, m, d];
}

function weekdayOf(dateStr: string): string {
  const [y, m, d] = parseDateParts(dateStr);
  return WEEKDAYS[new Date(Date.UTC(y, m - 1, d)).getUTCDay()] || "";
}

function relDayLabel(dateStr: string): string {
  const now = Date.now();
  const today = beijingParts(now).date;
  const tomorrow = beijingParts(now + 86400000).date;
  const after = beijingParts(now + 2 * 86400000).date;
  if (dateStr === today) return "今天";
  if (dateStr === tomorrow) return "明天";
  if (dateStr === after) return "后天";
  return weekdayOf(dateStr);
}

function enumerateDateRange(start: string, end: string): string[] {
  const [sy, sm, sd] = parseDateParts(start);
  const [ey, em, ed] = parseDateParts(end);
  const out: string[] = [];
  let cur = Date.UTC(sy, sm - 1, sd);
  const endMs = Date.UTC(ey, em - 1, ed);
  while (cur <= endMs && out.length < 6) {
    const d = new Date(cur);
    out.push(
      `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, "0")}-${String(d.getUTCDate()).padStart(2, "0")}`
    );
    cur += 86400000;
  }
  return out;
}

const dateChoices = computed(() =>
  enumerateDateRange(dateRange.value.start, dateRange.value.end).map((date) => ({
    date,
    rel: relDayLabel(date),
    mmdd: date.slice(5).replace("-", "/"),
    week: weekdayOf(date),
  }))
);

const arriveHour = computed(() => arriveTime.value.slice(0, 2));
const arriveMinute = computed(() => arriveTime.value.slice(3, 5));
const arriveDateLabel = computed(() => {
  const [, m, d] = parseDateParts(arriveDate.value);
  return `${m}月${d}日 ${weekdayOf(arriveDate.value)}`;
});

function isValidArrive(date: string, time: string): boolean {
  return validateArriveByParts(date, time) === null;
}

function hourDisabled(hour: string): boolean {
  return !MINUTES.some((m) => isValidArrive(arriveDate.value, `${hour}:${m}`));
}

function minuteDisabled(minute: string): boolean {
  return !isValidArrive(arriveDate.value, `${arriveHour.value}:${minute}`);
}

function snapTimeForDate(date: string, preferred: string): string {
  if (isValidArrive(date, preferred)) return preferred;
  let best = "";
  let bestDiff = Infinity;
  const prefMin = Number(preferred.slice(0, 2)) * 60 + Number(preferred.slice(3, 5));
  for (const h of HOURS) {
    for (const m of MINUTES) {
      const t = `${h}:${m}`;
      if (!isValidArrive(date, t)) continue;
      const cur = Number(h) * 60 + Number(m);
      const diff = Math.abs(cur - prefMin);
      if (diff < bestDiff) {
        bestDiff = diff;
        best = t;
      }
    }
  }
  return best || preferred;
}

function clearTimeMessage() {
  timeError.value = "";
  inlineError.value = "";
}

function pickDate(date: string) {
  const fixed = snapTimeForDate(date, arriveTime.value);
  arriveDate.value = date;
  arriveTime.value = fixed;
  timeError.value = validateArriveByParts(date, fixed) || "";
  inlineError.value = "";
}

function pickHour(hour: string) {
  if (hourDisabled(hour)) return;
  let next = `${hour}:${arriveMinute.value}`;
  if (!isValidArrive(arriveDate.value, next)) {
    next = `${hour}:${MINUTES.find((m) => isValidArrive(arriveDate.value, `${hour}:${m}`)) || arriveMinute.value}`;
  }
  arriveTime.value = next;
  clearTimeMessage();
  timeError.value = validateArriveByParts(arriveDate.value, next) || "";
}

function pickMinute(minute: string) {
  if (minuteDisabled(minute)) return;
  arriveTime.value = `${arriveHour.value}:${minute}`;
  clearTimeMessage();
  timeError.value = validateArriveByParts(arriveDate.value, arriveTime.value) || "";
}

function quickArrive(hoursAhead: number) {
  const p = defaultArriveParts(Date.now() + (hoursAhead - 1) * 3600 * 1000);
  dateRange.value = arriveDateRange();
  const fixed = snapTimeForDate(p.date, p.time);
  arriveDate.value = p.date;
  arriveTime.value = fixed;
  clearTimeMessage();
  timeError.value = validateArriveByParts(p.date, fixed) || "";
}

const busy = ref(false);
const error = ref<JavaUiError | null>(null);
const result = ref<JavaRouteResponse | null>(null);
const expandedCardId = ref<string | null>(null);
let requestSeq = 0;

function toggleCard(journeyId: string) {
  expandedCardId.value = expandedCardId.value === journeyId ? null : journeyId;
}

const barTone = computed<PanelTone>(() => {
  if (loadError.value) return "offline";
  if (loadingPlaces.value || !placesLoaded.value) return "checking";
  if (health.value && (health.value.dataReady === false || health.value.plannerReady === false)) return "checking";
  return "online";
});

const barText = computed(() => {
  if (loadingPlaces.value) return "正在加载 Java 地点目录…";
  if (loadError.value) return `${loadError.value.title} · 点击右侧重新加载`;
  if (!placesLoaded.value) return "Java 地点目录未加载";
  const gv = graphVersion.value ? `图 ${graphVersion.value}` : "JAVA API";
  const count = places.value.length ? ` · ${places.value.length} 地点` : "";
  const notReady = health.value && health.value.plannerReady === false ? " · 规划器未就绪" : "";
  return `Java 已连接 · ${gv}${count}${notReady}`;
});

watch(
  [barTone, barText],
  () => {
    emit("status", { tone: barTone.value, text: barText.value });
  },
  { immediate: true }
);

const submitDisabled = computed(() => busy.value || loadingPlaces.value || !placesLoaded.value);

const originPlace = computed(() => places.value.find((p) => p.id === originId.value) || null);
const destinationPlace = computed(() => places.value.find((p) => p.id === destinationId.value) || null);
const originName = computed(() => originPlace.value?.name || "请选择起点");
const destinationName = computed(() => destinationPlace.value?.name || "请选择终点");
const originCampus = computed(() => originPlace.value?.campus || "");
const destinationCampus = computed(() => destinationPlace.value?.campus || "");

const campusOptions = computed(() => {
  const seen: string[] = [];
  for (const p of places.value) {
    const c = String(p.campus || "未分区");
    if (!seen.includes(c)) seen.push(c);
  }
  return ["全部", ...seen];
});

const filteredPlaces = computed(() => {
  const kw = placeKeyword.value.trim().toLowerCase();
  return places.value.filter((p) => {
    const campus = String(p.campus || "未分区");
    if (campusFilter.value !== "全部" && campus !== campusFilter.value) return false;
    if (!kw) return true;
    return `${p.name} ${campus} ${p.id}`.toLowerCase().includes(kw);
  });
});

const currentPickedId = computed(() => (pickerFor.value === "origin" ? originId.value : pickerFor.value === "destination" ? destinationId.value : ""));

const journeyList = computed<Journey[]>(() => {
  const r = result.value;
  if (!r || r.status !== "OK" || !Array.isArray(r.journeys)) return [];
  return r.journeys;
});

const partialJourney = computed<Journey | null>(() => (result.value?.fastest_partial ? result.value.fastest_partial : null));

const warnings = computed(() => result.value?.warnings || []);

const noRouteError = computed(() => {
  const r = result.value;
  if (!r || r.status === "OK") return null;
  const code = r.error?.code || "";
  if (code === "DEADLINE_INFEASIBLE") {
    return {
      code,
      title: "无法在截止时间前到达",
      message: r.error?.message || "按当前条件赶不上到达截止时间。",
      hint: "可以改用「现在出发」，或调整到达时间后重新查询。",
    };
  }
  return {
    code: code || "NO_EDGE",
    title: "暂无可行路线",
    message: r.error?.message || "没有找到符合条件的校园通勤路线。",
    hint: "请检查起终点或时间后重试。",
  };
});

function openPicker(which: PickerFor) {
  pickerFor.value = pickerFor.value === which ? null : which;
  placeKeyword.value = "";
  campusFilter.value = "全部";
}

function choosePlace(p: JavaPlace) {
  if (pickerFor.value === "origin") originId.value = p.id;
  if (pickerFor.value === "destination") destinationId.value = p.id;
  pickerFor.value = null;
  inlineError.value = "";
}

function swapPlaces() {
  const a = originId.value;
  originId.value = destinationId.value;
  destinationId.value = a;
  inlineError.value = "";
}

function setTimeMode(next: JavaTimeMode) {
  timeMode.value = next;
  inlineError.value = "";
  timeError.value = "";
  if (next === "arrive_by") {
    dateRange.value = arriveDateRange();
    const inRange = arriveDate.value >= dateRange.value.start && arriveDate.value <= dateRange.value.end;
    if (!inRange || !isValidArrive(arriveDate.value, arriveTime.value)) {
      const p = defaultArriveParts();
      arriveDate.value = p.date;
      arriveTime.value = snapTimeForDate(p.date, p.time);
    }
    timeError.value = validateArriveByParts(arriveDate.value, arriveTime.value) || "";
  }
}

async function load() {
  const seq = ++loadSeq;
  loadingPlaces.value = true;
  loadError.value = null;
  placesLoaded.value = false;
  try {
    const res = await javaPlaces(base.value);
    if (seq !== loadSeq) return;
    places.value = Array.isArray(res?.places) ? res.places : [];
    graphVersion.value = String(res?.graphVersion || "");
    placesLoaded.value = true;
    if (originId.value && !places.value.some((p) => p.id === originId.value)) originId.value = "";
    if (destinationId.value && !places.value.some((p) => p.id === destinationId.value)) destinationId.value = "";
    javaHealth(base.value)
      .then((h) => {
        if (seq === loadSeq) health.value = h;
      })
      .catch(() => {
        if (seq === loadSeq) health.value = null;
      });
  } catch (err) {
    if (seq !== loadSeq) return;
    loadError.value = parseJavaRouteError(err, base.value);
    places.value = [];
    graphVersion.value = "";
    placesLoaded.value = false;
    health.value = null;
  } finally {
    if (seq === loadSeq) loadingPlaces.value = false;
  }
}

function resetQueryState() {
  requestSeq += 1;
  busy.value = false;
  result.value = null;
  expandedCardId.value = null;
  error.value = null;
  inlineError.value = "";
  timeError.value = "";
}

function reload() {
  if (loadingPlaces.value) return;
  resetQueryState();
  emit("clear");
  load();
}

function applyConfig() {
  const next = (javaInput.value || "").trim().replace(/\/+$/, "") || "/api";
  javaInput.value = next;
  base.value = next;
  saveJavaApiBase(next);
  configOpen.value = false;
  resetQueryState();
  emit("clear");
  load();
}

async function search() {
  if (submitDisabled.value) return;
  inlineError.value = "";
  timeError.value = "";

  if (!placesLoaded.value) {
    inlineError.value = "地点目录尚未加载完成，请先检查 Java 服务或点击右上角重新加载。";
    return;
  }
  if (!originId.value || !destinationId.value) {
    inlineError.value = "请先选择起点和终点";
    return;
  }
  if (originId.value === destinationId.value) {
    inlineError.value = "起点和终点不能相同，请重新选择";
    return;
  }

  let timeValue: string | null = null;
  if (timeMode.value === "arrive_by") {
    const errText = validateArriveByParts(arriveDate.value, arriveTime.value);
    if (errText) {
      timeError.value = errText;
      inlineError.value = "请先修正到达时间";
      return;
    }
    timeValue = beijingIsoFromParts(arriveDate.value, arriveTime.value);
    if (!timeValue) {
      timeError.value = "请选择有效的到达日期和时间";
      inlineError.value = "请先修正到达时间";
      return;
    }
  }

  const payload: JavaRouteQuery = {
    originId: originId.value,
    destinationId: destinationId.value,
    timeMode: timeMode.value,
    timeValue,
  };

  const seq = ++requestSeq;
  busy.value = true;
  error.value = null;
  result.value = null;
  expandedCardId.value = null;
  emit("clear");

  try {
    const res = await javaQueryRoute(base.value, payload);
    if (seq !== requestSeq) return;
    result.value = res;
    const list = res.status === "OK" && Array.isArray(res.journeys) ? res.journeys : [];
    if (list.length) {
      const wanted = res.best_journey_id || "";
      const initial = (wanted && list.find((j) => j.journey_id === wanted)) || list.find((j) => j.is_best) || list[0];
      emit("route", list, initial.journey_id);
    } else if (res.fastest_partial) {
      emit("route", [res.fastest_partial], res.fastest_partial.journey_id);
    } else {
      emit("clear");
    }
  } catch (err) {
    if (seq !== requestSeq) return;
    error.value = parseJavaRouteError(err, base.value);
    emit("clear");
  } finally {
    if (seq === requestSeq) busy.value = false;
  }
}

function selectPartial() {
  const p = partialJourney.value;
  if (!p) return;
  emit("route", [p], p.journey_id);
  emit("select", p.journey_id);
}

onMounted(() => {
  load();
});
</script>

<style scoped>
.mp-root {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  background: #f2f8ff;
  overflow: hidden;
}

.mp-bar {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 7px 12px;
  border-bottom: 1px solid #dbe9f8;
  background: rgba(235, 245, 255, 0.86);
}

.mp-bar-main {
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 6px;
}

.mp-dot {
  flex-shrink: 0;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #22b07d;
  box-shadow: 0 0 0 3px rgba(34, 176, 125, 0.14);
}

.mp-dot.checking {
  background: #e8ac2c;
  box-shadow: 0 0 0 3px rgba(232, 172, 44, 0.16);
}

.mp-dot.offline {
  background: #e04b5f;
  box-shadow: 0 0 0 3px rgba(224, 75, 95, 0.16);
}

.mp-bar-text {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 10.5px;
  color: #4d6d8b;
}

.mp-bar-btns {
  flex-shrink: 0;
  display: flex;
  gap: 6px;
}

.mp-icon-btn {
  width: 24px;
  height: 24px;
  border-radius: 6px;
  border: 1px solid #c9def3;
  background: #ffffff;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  transition: background 0.15s ease, border-color 0.15s ease, transform 0.15s ease;
}

.mp-icon-btn:hover {
  background: #e7f3ff;
  border-color: #93c4f2;
  transform: translateY(-1px);
}

.mp-icon-btn.active {
  background: #dceeff;
  border-color: #7fb6ea;
}

.mp-icon-btn.disabled {
  opacity: 0.5;
  cursor: default;
}

.mp-config {
  flex-shrink: 0;
  padding: 9px 12px 10px;
  background: #ffffff;
  border-bottom: 1px solid #dbe9f8;
  display: flex;
  flex-direction: column;
  gap: 6px;
  animation: mp-drop 0.18s ease;
}

@keyframes mp-drop {
  from {
    opacity: 0;
    transform: translateY(-4px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}

.mp-k {
  font-size: 9.5px;
  font-weight: 700;
  letter-spacing: 0.14em;
  color: #6d8aa6;
}

.mp-config-row {
  display: flex;
  align-items: center;
  gap: 6px;
}

.mp-config-input {
  flex: 1;
  min-width: 0;
  height: 30px;
  line-height: 30px;
  padding: 0 9px;
  border: 1px solid #c9def3;
  border-radius: 7px;
  background: #f7fbff;
  font-size: 12px;
  color: #12375c;
  box-sizing: border-box;
}

.mp-mini-btn {
  flex-shrink: 0;
  height: 30px;
  line-height: 30px;
  padding: 0 10px;
  border-radius: 7px;
  font-size: 11.5px;
  color: #2d5e8b;
  background: #eef6ff;
  border: 1px solid #cfe3f7;
  cursor: pointer;
}

.mp-mini-btn.primary {
  color: #ffffff;
  background: linear-gradient(120deg, #1f7ae0, #2c8df0);
  border-color: #1b6bc4;
  font-weight: 600;
}

.mp-config-hint {
  font-size: 10px;
  line-height: 1.45;
  color: #7a94ad;
}

.mp-body {
  flex: 1;
  min-height: 0;
  width: 100%;
  padding: 12px 14px 16px;
  box-sizing: border-box;
}

.mp-form {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.mp-places {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.mp-place-field {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 9px 10px;
  border-radius: 9px;
  border: 1px solid #cee2f6;
  background: #ffffff;
  cursor: pointer;
  transition: border-color 0.15s ease, box-shadow 0.15s ease, transform 0.15s ease;
}

.mp-place-field:hover {
  border-color: #93c4f2;
  box-shadow: 0 3px 10px rgba(21, 84, 148, 0.08);
}

.mp-place-field.active {
  border-color: #3b94ec;
  box-shadow: 0 0 0 1px rgba(59, 148, 236, 0.35), 0 4px 12px rgba(21, 84, 148, 0.1);
}

.mp-place-mark {
  flex-shrink: 0;
  width: 24px;
  height: 24px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  font-family: Rajdhani, "Bahnschrift", "Segoe UI", sans-serif;
  font-size: 13px;
  font-weight: 700;
  color: #ffffff;
  background: linear-gradient(140deg, #2f9af0, #1d70cc);
  box-shadow: 0 2px 6px rgba(24, 105, 193, 0.28);
}

.mp-place-mark.dest {
  background: linear-gradient(140deg, #ffbe3c, #e59a1d);
  color: #3b2b05;
}

.mp-place-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.mp-place-k {
  font-size: 9px;
  font-weight: 700;
  letter-spacing: 0.12em;
  color: #7d98b3;
}

.mp-place-name {
  font-size: 13.5px;
  font-weight: 600;
  color: #12375c;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.mp-place-name.empty {
  color: #8aa3bb;
  font-weight: 500;
}

.mp-campus {
  flex-shrink: 0;
  padding: 2px 6px;
  border-radius: 5px;
  font-size: 10px;
  color: #2d6fa8;
  background: #eaf5ff;
  border: 1px solid #cfe4f8;
  white-space: nowrap;
}

.mp-swap {
  align-self: center;
  width: 28px;
  height: 28px;
  margin: -1px 0;
  border-radius: 50%;
  border: 1px solid #c9def3;
  background: #ffffff;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  box-shadow: 0 2px 6px rgba(18, 55, 92, 0.08);
  transition: transform 0.22s ease, border-color 0.15s ease, background 0.15s ease;
}

.mp-swap:hover {
  transform: rotate(180deg);
  border-color: #7fb6ea;
  background: #f2f9ff;
}

.mp-picker {
  border: 1px solid #c6ddf4;
  border-radius: 10px;
  background: #ffffff;
  padding: 9px 10px 10px;
  display: flex;
  flex-direction: column;
  gap: 7px;
  box-shadow: 0 8px 20px rgba(18, 55, 92, 0.08);
  animation: mp-drop 0.18s ease;
}

.mp-picker-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.mp-picker-title {
  font-size: 12.5px;
  font-weight: 700;
  color: #12375c;
}

.mp-picker-close {
  width: 22px;
  height: 22px;
  border-radius: 6px;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  background: #f0f7ff;
}

.mp-picker-close:hover {
  background: #e2f0ff;
}

/* From Uiverse.io by RashadGhzi - https://uiverse.io/RashadGhzi/smooth-skunk-12
   MIT License, Copyright (c) RashadGhzi (Md.Rashad) */
.mp-search-wrap {
  display: flex;
  align-items: center;
  gap: 8px;
  height: 40px;
  padding: 0 12px;
  border: 1px solid #d1d5db;
  border-radius: 8px;
  background: #f3f4f6;
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.05);
  transition: all 0.3s ease-in-out;
}

.mp-search-wrap:hover {
  border-color: #93c5fd;
  box-shadow: 0 10px 15px -3px rgba(0, 0, 0, 0.1), 0 4px 6px -2px rgba(0, 0, 0, 0.05);
}

.mp-search-wrap:focus-within {
  transform: translateY(-4px);
  border-color: #93c5fd;
  outline: 2px solid #93c5fd;
  outline-offset: 2px;
}

.mp-search {
  flex: 1;
  min-width: 0;
  height: 36px;
  line-height: 36px;
  font-size: 12.5px;
  color: #153a5d;
  background: transparent;
  border: none;
  outline: none;
}

.mp-search-wrap :deep(input:focus) {
  outline: none;
}

.mp-campus-strip {
  white-space: nowrap;
  width: 100%;
}

.mp-campus-chip {
  display: inline-flex;
  align-items: center;
  padding: 3px 9px;
  margin-right: 5px;
  border-radius: 999px;
  border: 1px solid #d2e4f6;
  background: #f4f9ff;
  color: #476a8b;
  font-size: 10.5px;
  cursor: pointer;
  white-space: nowrap;
}

.mp-campus-chip.active {
  background: #1768be;
  border-color: #1768be;
  color: #ffffff;
  font-weight: 600;
}

.mp-place-list {
  max-height: 184px;
  width: 100%;
}

.mp-place-opt {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 8px;
  border-radius: 7px;
  cursor: pointer;
  border-bottom: 1px solid #f0f6fc;
}

.mp-place-opt:hover {
  background: #f0f8ff;
}

.mp-place-opt.picked {
  background: #e9f4ff;
}

.mp-place-opt-name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 12.5px;
  color: #1b3e60;
}

.mp-place-opt-campus {
  flex-shrink: 0;
  font-size: 10px;
  color: #7b96b1;
}

.mp-empty-line {
  padding: 14px 4px;
  text-align: center;
  font-size: 11.5px;
  color: #839db6;
}

.mp-time {
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.mp-seg {
  display: flex;
  padding: 3px;
  border-radius: 9px;
  background: #e7f1fb;
  border: 1px solid #d5e6f7;
  gap: 3px;
}

.mp-seg-item {
  flex: 1;
  height: 28px;
  border-radius: 6px;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 5px;
  font-size: 11.5px;
  color: #5e7e9c;
  cursor: pointer;
  transition: background 0.16s ease, color 0.16s ease, box-shadow 0.16s ease;
}

.mp-seg-item.active {
  background: #ffffff;
  color: #0b3d6d;
  font-weight: 600;
  box-shadow: 0 2px 6px rgba(18, 55, 92, 0.12);
}

.mp-arrive {
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.mp-dt {
  border: 1px solid #cfe3f7;
  border-radius: 12px;
  background: linear-gradient(180deg, #fbfdff 0%, #f4faff 100%);
  padding: 11px 12px 12px;
  display: flex;
  flex-direction: column;
  gap: 11px;
  box-shadow: 0 6px 16px rgba(18, 55, 92, 0.06);
  animation: mp-drop 0.18s ease;
}

.mp-dt-top {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 8px;
}

.mp-dt-top-main {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}

.mp-dt-k-row {
  display: flex;
  align-items: center;
  gap: 5px;
}

.mp-dt-k {
  font-size: 9px;
  font-weight: 700;
  letter-spacing: 0.13em;
  color: #6d8aa6;
}

.mp-dt-value-row {
  display: flex;
  align-items: baseline;
  gap: 8px;
}

.mp-dt-date {
  font-size: 12.5px;
  font-weight: 600;
  color: #1d4b76;
}

.mp-dt-time {
  font-family: Rajdhani, "Bahnschrift", "Segoe UI", sans-serif;
  font-size: 22px;
  font-weight: 700;
  line-height: 1;
  color: #0b3d6d;
  letter-spacing: 0.02em;
}

.mp-dt-quick {
  display: flex;
  gap: 5px;
  flex-shrink: 0;
  padding-top: 2px;
}

.mp-dt-quick-btn {
  height: 24px;
  padding: 0 8px;
  border-radius: 999px;
  border: 1px solid #c7e0f8;
  background: #ffffff;
  color: #1f6fb8;
  font-family: Rajdhani, "Bahnschrift", "Segoe UI", sans-serif;
  font-size: 11px;
  font-weight: 700;
  display: flex;
  align-items: center;
  cursor: pointer;
  transition: all 0.16s ease;
  box-shadow: 0 1px 3px rgba(18, 55, 92, 0.06);
}

.mp-dt-quick-btn:hover {
  border-color: #7fb6ea;
  background: #eaf5ff;
  transform: translateY(-1px);
}

.mp-dt-section {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.mp-dt-section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.mp-dt-tip {
  font-size: 9.5px;
  color: #8ba4bc;
  white-space: nowrap;
}

.mp-dt-days {
  display: flex;
  gap: 6px;
}

.mp-dt-day {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 1px;
  padding: 6px 2px;
  border-radius: 9px;
  border: 1px solid #d5e5f6;
  background: #ffffff;
  cursor: pointer;
  transition: border-color 0.16s ease, background 0.16s ease, box-shadow 0.16s ease, transform 0.16s ease;
}

.mp-dt-day:hover {
  border-color: #8fc2f2;
  background: #f4faff;
  transform: translateY(-1px);
}

.mp-dt-day.active {
  border-color: #2c8df0;
  background: linear-gradient(150deg, #2f9af0, #1d70cc);
  box-shadow: 0 4px 10px rgba(24, 105, 193, 0.24);
}

.mp-dt-day-rel {
  font-size: 9.5px;
  color: #6f8ca9;
  font-weight: 600;
}

.mp-dt-day-date {
  font-size: 13px;
  color: #12375c;
  font-weight: 700;
}

.mp-dt-day-week {
  font-size: 9px;
  color: #89a2ba;
}

.mp-dt-day.active .mp-dt-day-rel,
.mp-dt-day.active .mp-dt-day-week {
  color: rgba(255, 255, 255, 0.8);
}

.mp-dt-day.active .mp-dt-day-date {
  color: #ffffff;
}

.mp-dt-hours {
  display: grid;
  grid-template-columns: repeat(8, minmax(0, 1fr));
  gap: 4px;
}

.mp-dt-minutes {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: 4px;
}

.mp-dt-cell {
  height: 26px;
  border-radius: 7px;
  border: 1px solid #d9e8f7;
  background: #ffffff;
  color: #2d5d8a;
  font-family: Rajdhani, "Bahnschrift", "Segoe UI", sans-serif;
  font-size: 11.5px;
  font-weight: 600;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  transition: border-color 0.14s ease, background 0.14s ease, color 0.14s ease, transform 0.14s ease;
  user-select: none;
}

.mp-dt-cell:hover {
  border-color: #7fb6ea;
  background: #f2f9ff;
  transform: translateY(-1px);
}

.mp-dt-cell.active {
  border-color: #1f7ae0;
  background: linear-gradient(150deg, #2f9af0, #1d70cc);
  color: #ffffff;
  box-shadow: 0 3px 8px rgba(24, 105, 193, 0.24);
}

.mp-dt-cell.disabled {
  opacity: 0.32;
  cursor: not-allowed;
  background: #f1f6fb;
  border-color: #e2edf8;
}

.mp-dt-cell.disabled:hover {
  transform: none;
  background: #f1f6fb;
  border-color: #e2edf8;
}

.mp-inline-error {
  font-size: 11.5px;
  color: #c0392b;
  line-height: 1.4;
}

.mp-inline-block {
  background: #fff4f2;
  border: 1px solid #f5c9c2;
  border-radius: 8px;
  padding: 7px 9px;
}

.mp-submit-row {
  display: flex;
  align-items: center;
  gap: 9px;
  margin-top: 1px;
}

.mp-submit {
  flex: 1;
  height: 38px;
  border-radius: 9px;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  background: linear-gradient(120deg, #1b6bc4 0%, #2e8fe8 60%, #3ea1f2 100%);
  box-shadow: 0 5px 14px rgba(24, 105, 193, 0.28);
  cursor: pointer;
  transition: transform 0.15s ease, box-shadow 0.15s ease, filter 0.15s ease;
}

.mp-submit:hover {
  transform: translateY(-1px);
  filter: brightness(1.04);
  box-shadow: 0 8px 18px rgba(24, 105, 193, 0.32);
}

.mp-submit.disabled {
  background: #b9d2eb;
  box-shadow: none;
  cursor: default;
  filter: none;
  transform: none;
}

.mp-submit-text {
  font-size: 13px;
  font-weight: 600;
  color: #ffffff;
  letter-spacing: 0.04em;
}

.mp-submit-note {
  flex-shrink: 0;
  font-size: 9.5px;
  color: #88a0b8;
  letter-spacing: 0.02em;
}

.mp-spinner {
  width: 14px;
  height: 14px;
  border-radius: 50%;
  border: 2px solid rgba(255, 255, 255, 0.45);
  border-top-color: #ffffff;
  animation: mp-spin 0.8s linear infinite;
}

@keyframes mp-spin {
  to {
    transform: rotate(360deg);
  }
}

.mp-pending {
  margin-top: 12px;
  padding: 12px;
  border-radius: 10px;
  border: 1px solid #d6e6f7;
  background: #ffffff;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
}

.typing {
  display: flex;
  gap: 5px;
  align-items: center;
}

.typing-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #6a9bcb;
  animation: mp-blink 1s infinite ease-in-out;
}

.typing-dot:nth-child(2) {
  animation-delay: 0.15s;
}

.typing-dot:nth-child(3) {
  animation-delay: 0.3s;
}

@keyframes mp-blink {
  0%,
  100% {
    opacity: 0.3;
    transform: translateY(0);
  }
  50% {
    opacity: 1;
    transform: translateY(-2px);
  }
}

.mp-pending-text {
  font-size: 11.5px;
  color: #5f81a1;
}

.mp-error {
  margin-top: 12px;
  padding: 10px 11px;
  border-radius: 10px;
  border: 1px solid #f2c8c4;
  background: #fff8f7;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.mp-error.is-warn {
  border-color: #f0d9a6;
  background: #fffbf1;
}

.mp-error-head {
  display: flex;
  align-items: center;
  gap: 7px;
}

.mp-error-ic {
  width: 24px;
  height: 24px;
  border-radius: 7px;
  background: #fde7e4;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.mp-error-ic.warn {
  background: #fdf1d3;
}

.mp-error-title {
  flex: 1;
  min-width: 0;
  font-size: 12.5px;
  font-weight: 700;
  color: #9c2c24;
}

.mp-error.is-warn .mp-error-title {
  color: #8a5c0c;
}

.mp-badge {
  flex-shrink: 0;
  padding: 2px 6px;
  border-radius: 5px;
  font-size: 9px;
  color: #a63c34;
  background: #fbe3e0;
}

.mp-badge.warn {
  color: #8a641f;
  background: #f8ead0;
}

.mp-error-msg {
  font-size: 12px;
  line-height: 1.5;
  color: #5c3c38;
  word-break: break-word;
}

.mp-error.is-warn .mp-error-msg {
  color: #6b5120;
}

.mp-error-hint {
  font-size: 11px;
  line-height: 1.5;
  color: #7d6360;
}

.mp-error.is-warn .mp-error-hint {
  color: #846f45;
}

.mp-error-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-top: 2px;
}

.mp-retry {
  padding: 4px 10px;
  border-radius: 6px;
  background: #ffffff;
  border: 1px solid #d8b4ae;
  color: #9c2c24;
  font-size: 11px;
  font-weight: 600;
  cursor: pointer;
}

.mp-retry:hover {
  background: #fff0ee;
}

.mp-err-meta {
  font-size: 9.5px;
  color: #9b7f7b;
}

.mp-err-req {
  font-size: 9px;
  color: #ad8e89;
  word-break: break-all;
}

.mp-result {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.mp-result-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
}

.mp-result-title {
  font-size: 13px;
  font-weight: 700;
  color: #12375c;
}

.mp-result-sub {
  font-size: 9.5px;
  color: #7d98b3;
}

.mp-warnings {
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding: 7px 9px;
  border-radius: 8px;
  background: #fffaf0;
  border: 1px solid #f1dfb9;
}

.mp-warning {
  font-size: 10.5px;
  line-height: 1.45;
  color: #8a641f;
}

.mp-cards {
  display: flex;
  flex-direction: column;
  gap: 9px;
}

.mp-foot {
  font-size: 9.5px;
  color: #89a1b8;
  text-align: right;
}

.mp-partial {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: 2px;
}

.mp-partial-note {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  padding: 8px 9px;
  border-radius: 8px;
  background: #fff9ec;
  border: 1px solid #f0d9a6;
  font-size: 11px;
  line-height: 1.5;
  color: #8a641f;
}

.mp-hint {
  margin-top: 6px;
  padding: 22px 14px 18px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 9px;
  text-align: center;
}

.mp-hint-orb {
  width: 62px;
  height: 62px;
  border-radius: 50%;
  background: radial-gradient(circle at 35% 30%, #ffffff, #e5f3ff 70%, #d5e8fb);
  border: 1px solid #cfe4f8;
  display: flex;
  align-items: center;
  justify-content: center;
  box-shadow: 0 8px 22px rgba(25, 95, 167, 0.12);
}

.mp-hint-title {
  font-size: 14px;
  font-weight: 700;
  color: #12375c;
}

.mp-hint-sub {
  font-size: 11.5px;
  line-height: 1.6;
  color: #6f8ca8;
  max-width: 300px;
}

.mp-flow {
  margin-top: 4px;
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  align-items: center;
  gap: 5px;
}

.mp-flow-step {
  font-size: 9px;
  padding: 3px 6px;
  border-radius: 5px;
  background: #ffffff;
  border: 1px solid #d5e6f7;
  color: #4e769b;
}

.mp-flow-arrow {
  font-size: 10px;
  color: #8ca8c1;
}
</style>
