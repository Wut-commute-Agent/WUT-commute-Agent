<template>
  <view class="page">
    <MapCanvas :journeys="activeJourneys" :selected-id="activeJourneyId" :pad="mapPad" @loaded="onMapLoaded" />

    <HudHeader :link-status="linkStatus" @open-data="dataOpen = true" />

    <view v-if="showDetailPanel" class="detail-panel" :class="{ retracted: !isMobile && detailCollapsed }">
      <JourneyDetail
        :journey="activeJourney"
        :closable="isMobile"
        :collapsible="!isMobile"
        @close="closeDetail"
        @collapse="toggleDetailPanel"
        @example="onExample"
      />
    </view>

    <view class="chat-panel" :class="{ collapsed: isMobile && chatCollapsed, retracted: !isMobile && chatRetracted }">
      <view v-if="isMobile" class="chat-grip" @click="chatCollapsed = !chatCollapsed">
        <view class="grip-bar"></view>
      </view>

      <view class="chat-head">
        <view class="chat-head-row">
          <view class="chat-title-wrap">
            <text class="chat-kicker mono">{{ panelTab === "chat" ? "WUT // AGENT CONSOLE" : "WUT // JAVA ROUTE" }}</text>
            <text class="chat-title">{{ panelTab === "chat" ? "通勤对话" : "手动查询" }}</text>
          </view>
          <!-- From Uiverse.io by chase2k25 - https://uiverse.io/chase2k25/slimy-chipmunk-97
               MIT License, Copyright (c) chase2k25 (chandu.exe) -->
          <view v-if="panelTab === 'chat'" class="mode-switch">
            <view class="mode-tab" :class="{ active: mode === 'mock', disabled: busy }" @click.stop="setMode('mock')">MOCK</view>
            <view class="mode-tab" :class="{ active: mode === 'agent', disabled: busy }" @click.stop="setMode('agent')">AGENT</view>
            <view class="mode-glider" :class="mode === 'mock' ? 'glider-mock' : 'glider-agent'"></view>
          </view>
          <view class="collapse-btn" hover-class="collapse-btn-hover" tabindex="0" @click.stop="toggleChatPanel">
            <UiIcon v-if="isMobile" name="chevronDown" :size="16" color="#12375c" />
            <CollapseArrow v-else direction="right" />
          </view>
        </view>
        <view class="chat-sub">
          <view class="chat-sub-dot" :class="panelTab === 'chat' ? linkStatus : manualStatus.tone"></view>
          <text class="chat-sub-text">{{ panelTab === "chat" ? chatSubText : manualStatus.text }}</text>
        </view>
        <view class="panel-tabs">
          <view class="panel-tab" :class="{ active: panelTab === 'chat' }" @click.stop="switchPanelTab('chat')">
            <UiIcon name="spark" :size="11" :color="panelTab === 'chat' ? '#06192e' : '#9fc5e0'" />
            <text>智能问答</text>
          </view>
          <view class="panel-tab" :class="{ active: panelTab === 'manual' }" @click.stop="switchPanelTab('manual')">
            <UiIcon name="route" :size="11" :color="panelTab === 'manual' ? '#06192e' : '#9fc5e0'" />
            <text>手动查询</text>
          </view>
        </view>
      </view>

      <scroll-view v-show="panelTab === 'chat'" class="chat-body wut-scroll" scroll-y :scroll-top="chatScrollTop">
        <view v-for="msg in messages" :key="msg.id" class="msg" :class="msg.role === 'user' ? 'is-user' : 'is-assistant'">
          <view v-if="msg.role === 'assistant'" class="avatar">
            <UiIcon name="spark" :size="14" color="#dff4ff" />
          </view>

          <view class="msg-main">
            <view v-if="msg.role === 'assistant'" class="msg-meta">
              <text class="msg-who">通勤智能体</text>
              <text v-if="msgTag(msg)" class="msg-tag mono" :class="msgTagClass(msg)">{{ msgTag(msg) }}</text>
              <text v-if="msg.time" class="msg-time mono">{{ msg.time }}</text>
            </view>

            <view v-if="msg.pending" class="pending">
              <view class="typing">
                <view class="typing-dot"></view>
                <view class="typing-dot"></view>
                <view class="typing-dot"></view>
              </view>
              <text class="pending-text">正在解析需求并查询…</text>
            </view>

            <view v-else-if="msg.role === 'user'" class="bubble user-bubble lift">
              <text class="bubble-text">{{ msg.text }}</text>
            </view>

            <template v-else>
              <view v-if="msg.text" class="bubble assistant-bubble lift">
                <text class="bubble-text">{{ msg.text }}</text>
              </view>

              <template v-if="msg.payload">
                <view v-if="msg.payload.reply && showReply(msg.payload)" class="bubble assistant-bubble lift">
                  <text class="bubble-text">{{ msg.payload.reply }}</text>
                </view>

                <view v-if="clarifyExtra(msg.payload)" class="clarify-extra">
                  <text class="clarify-extra-text">{{ clarifyExtra(msg.payload) }}</text>
                </view>

                <ClarifyCard
                  v-if="msg.payload.stage === 'need_clarification'"
                  :payload="msg.payload"
                  @choose="(choice) => onClarify(msg, choice)"
                />

                <WeatherCard
                  v-if="msg.payload.stage === 'weather_ok' && msg.payload.weather_report"
                  :report="msg.payload.weather_report"
                  :snapshot="msg.payload.weather || null"
                />

                <ErrorCard v-if="planErrorOf(msg.payload)" :error="planErrorOf(msg.payload)" :status="errorStatusOf(msg.payload)" />

                <view v-if="journeysOf(msg.payload).length" class="journey-list">
                  <JourneyCard
                    v-for="j in journeysOf(msg.payload)"
                    :key="j.journey_id"
                    :journey="j"
                    :selected="isSelected(msg.id, j.journey_id)"
                    :expanded="expandedByMsg[msg.id] === j.journey_id"
                    @select="(id) => onSelectJourney(msg.id, id)"
                    @toggle="(id) => onToggleJourney(msg.id, id)"
                  />
                </view>

                <view v-if="msg.payload.stage === 'late' && journeysOf(msg.payload).length" class="late-note">
                  <UiIcon name="info" :size="12" color="#a06a0e" />
                  <text class="late-note-text">赶不上截止时间时，算法给出的“最快可达”部分结果（fastest_partial），不代表能准时到达。</text>
                </view>

                <view v-if="msg.payload.mock_note" class="msg-note">
                  <text>· {{ msg.payload.mock_note }}</text>
                </view>

                <view v-if="msg.payload.render_warnings && msg.payload.render_warnings.length" class="msg-warnings">
                  <text v-for="(w, i) in msg.payload.render_warnings" :key="i" class="msg-warning">· {{ w }}</text>
                </view>
              </template>

              <view v-if="msg.local && msg.retryText" class="msg-actions">
                <view class="msg-action" hover-class="msg-action-hover" @click="retryMessage(msg)">重试</view>
                <view v-if="mode === 'agent'" class="msg-action alt" hover-class="msg-action-hover" @click="switchMockAndRetry(msg)">
                  切到 MOCK 重试
                </view>
              </view>
            </template>
          </view>
        </view>
      </scroll-view>

      <view v-show="panelTab === 'chat'" class="chat-input-wrap">
        <view class="chat-chips" :class="{ disabled: busy }">
          <text class="chip-label mono">QUICK</text>
          <!-- From Uiverse.io by gharsh11032000 - https://uiverse.io/gharsh11032000/foolish-sloth-90
               MIT License, Copyright (c) gharsh11032000 (Harsh Gupta) -->
          <view
            v-for="p in QUICK_PROMPTS"
            :key="p"
            class="chip"
            hover-class="chip-hover"
            @click="onQuick(p)"
          >
            <text class="chip-text">{{ p }}</text>
          </view>
        </view>

        <view class="chat-input-row">
          <!-- From Uiverse.io by RashadGhzi - https://uiverse.io/RashadGhzi/smooth-skunk-12
               MIT License, Copyright (c) RashadGhzi (Md.Rashad) -->
          <input
            class="chat-input"
            type="text"
            v-model="inputText"
            :disabled="busy"
            maxlength="300"
            confirm-type="send"
            placeholder="从爱特楼到博学主楼，晚上7点前到"
            placeholder-class="input-ph"
            @confirm="onSend"
          />
          <!-- From Uiverse.io by felipesntr - https://uiverse.io/felipesntr/strange-bobcat-47
               MIT License, Copyright (c) felipesntr (Felipe Santos) -->
          <view class="send-btn" :class="{ disabled: busy || !inputText.trim() }" hover-class="send-btn-hover" @click="onSend">
            <UiIcon name="send" :size="18" color="#eaf8ff" />
          </view>
        </view>

        <view class="input-foot">
          <text class="input-foot-text">无实时到站 · 所有时间均为估算 · 算法结果仅供参考</text>
          <text class="input-foot-count mono">{{ inputText.length }}/300</text>
        </view>
      </view>

      <ManualRoutePanel
        v-if="manualMounted"
        v-show="panelTab === 'manual'"
        class="manual-panel-wrap"
        :selected-id="activeJourneyId"
        @route="onManualRoute"
        @select="onManualSelect"
        @clear="onManualClear"
        @status="onManualStatus"
      />
    </view>

    <view
      v-if="!isMobile"
      class="edge-toggle detail-edge"
      :class="{ show: detailCollapsed }"
      hover-class="edge-toggle-hover"
      @click="detailCollapsed = false"
    >
      <text class="edge-label mono">ROUTE</text>
      <UiIcon name="chevronRight" :size="14" color="#cdefff" />
    </view>
    <view
      v-if="!isMobile"
      class="edge-toggle chat-edge"
      :class="{ show: chatRetracted }"
      hover-class="edge-toggle-hover"
      @click="chatRetracted = false"
    >
      <UiIcon name="chevronLeft" :size="14" color="#cdefff" />
      <text class="edge-label mono">CHAT</text>
    </view>

    <DataSheet
      :visible="dataOpen"
      :payload="latestPayload"
      :journey="activeJourney"
      :mode="mode"
      :api-base="apiBase"
      :health="health"
      :manifest="mapManifest"
      @close="dataOpen = false"
    />
  </view>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from "vue";
import type { ChatMessage, ChatPayload, DataSourceMode, Journey, PlanError } from "../../types/contract";
import type { MapManifest } from "../../types/map";
import type { AgentHealth } from "../../api/service";
import { AgentHttpError, checkHealth, extractJourneys, sendChat } from "../../api/service";
import { readLaunchConfig, storageSet } from "../../api/config";
import { applyClarifyChoice } from "../../utils/clarify";
import type { ClarifyChoice } from "../../utils/clarify";
import { clockHMS } from "../../utils/format";

function nowHM(): string {
  return clockHMS(new Date()).slice(0, 5);
}
import HudHeader from "../../components/HudHeader.vue";
import MapCanvas from "../../components/MapCanvas.vue";
import JourneyDetail from "../../components/JourneyDetail.vue";
import JourneyCard from "../../components/JourneyCard.vue";
import ClarifyCard from "../../components/ClarifyCard.vue";
import WeatherCard from "../../components/WeatherCard.vue";
import ErrorCard from "../../components/ErrorCard.vue";
import DataSheet from "../../components/DataSheet.vue";
import CollapseArrow from "../../components/CollapseArrow.vue";
import UiIcon from "../../components/UiIcon.vue";
import ManualRoutePanel from "../../components/ManualRoutePanel.vue";

const QUICK_PROMPTS = [
  "从爱特楼到博学主楼，晚上7点前到",
  "下雨天从爱特楼到博学主楼，晚上7点前到",
  "从爱特楼到学海楼怎么走",
  "从爱特楼到马房山图书馆，16:05前到",
  "今天天气怎么样",
  "从博学楼到图书馆怎么走",
];

function buildWelcome(currentMode: DataSourceMode, currentApi: string): string {
  const lines = [
    "你好，我是 WUT 通勤智能体。",
    "试试问我「从爱特楼到博学主楼，晚上 7 点前到」，或「今天天气怎么样」。",
    "我会优先展示算法推荐的方案；点击卡片可以在左侧查看分段、用时、评分与数据边界，地图也会联动到对应路线。",
  ];
  if (currentMode === "mock") {
    lines.push("右上角可切换数据源：当前为离线 MOCK，使用内置固定样例，不发起网络请求。");
  } else {
    lines.push(`右上角可切换数据源：当前为 AGENT 模式，请求会发送到 ${currentApi}。`);
  }
  return lines.join("\n");
}

const launch = readLaunchConfig();

const mode = ref<DataSourceMode>(launch.mode);
const apiBase = ref(launch.apiBase);

const WELCOME = buildWelcome(mode.value, apiBase.value);
const health = ref<AgentHealth | null>(null);
const checking = ref(false);
let healthSeq = 0;

const messages = ref<ChatMessage[]>([
  {
    id: "welcome",
    role: "assistant",
    text: WELCOME,
    time: nowHM(),
  },
]);
const inputText = ref("");
const busy = ref(false);
let seq = 0;

const latestPayload = ref<ChatPayload | null>(null);
const activeRouteMsgId = ref<string | null>(null);
const activeJourneys = ref<Journey[]>([]);
const activeJourneyId = ref<string | null>(null);
const expandedByMsg = ref<Record<string, string | null>>({});

const dataOpen = ref(false);
const mapManifest = ref<MapManifest | null>(null);

const viewportW = ref(1280);
const viewportH = ref(800);
const mobileDetailOpen = ref(false);
const detailCollapsed = ref(false);
const chatCollapsed = ref(false);
const chatRetracted = ref(false);
const chatScrollTop = ref(0);

type PanelTab = "chat" | "manual";
const panelTab = ref<PanelTab>("chat");
const manualMounted = ref(false);
const manualStatus = ref<{ tone: "checking" | "online" | "offline"; text: string }>({
  tone: "checking",
  text: "Java 手动查询 · 加载地点目录…",
});

const isMobile = computed(() => viewportW.value <= 1023);

const linkStatus = computed<"mock" | "online" | "offline" | "checking">(() => {
  if (mode.value === "mock") return "mock";
  if (checking.value) return "checking";
  return health.value ? "online" : "offline";
});

const chatSubText = computed(() => {
  if (mode.value === "mock") return "离线固定样例 · 不发起网络请求";
  const base = apiBase.value.replace(/\/+$/, "") || apiBase.value;
  if (checking.value) return `正在检测 ${base}/health …`;
  if (health.value) {
    const parts: string[] = [];
    if (health.value.version) parts.push(`v${health.value.version}`);
    if (health.value.planner_backend) parts.push(health.value.planner_backend);
    if (health.value.graph?.version) parts.push(`图 ${health.value.graph.version}`);
    return `AGENT 已连接${parts.length ? " · " + parts.join(" · ") : ""}`;
  }
  return `无法连接 ${base} · 请检查接口配置或服务状态`;
});

const activeJourney = computed<Journey | null>(() => {
  if (!activeJourneys.value.length) return null;
  return activeJourneys.value.find((j) => j.journey_id === activeJourneyId.value) || activeJourneys.value[0];
});

const showDetailPanel = computed(() => {
  if (!isMobile.value) return true;
  return mobileDetailOpen.value && Boolean(activeJourney.value);
});

const mapPad = computed(() => {
  if (isMobile.value) {
    const top = viewportW.value <= 960 ? 68 : 78;
    const bottom = chatCollapsed.value ? 76 : Math.min(Math.round(viewportH.value * 0.58) + 10, Math.round(viewportH.value * 0.72));
    return { top, right: 14, bottom, left: 14 };
  }
  if (viewportW.value >= 1280) {
    return {
      top: 84,
      right: chatRetracted.value ? 36 : 452,
      bottom: 26,
      left: detailCollapsed.value ? 36 : 420,
    };
  }
  return {
    top: 82,
    right: chatRetracted.value ? 36 : 398,
    bottom: 26,
    left: detailCollapsed.value ? 36 : 366,
  };
});

function toggleDetailPanel() {
  if (isMobile.value) return;
  detailCollapsed.value = !detailCollapsed.value;
}

function toggleChatPanel() {
  if (isMobile.value) {
    chatCollapsed.value = !chatCollapsed.value;
    return;
  }
  chatRetracted.value = !chatRetracted.value;
}

function switchPanelTab(tab: PanelTab) {
  if (panelTab.value === tab) return;
  panelTab.value = tab;
  if (tab === "manual") {
    manualMounted.value = true;
    if (isMobile.value) chatCollapsed.value = false;
  }
}

function onManualStatus(status: { tone: "checking" | "online" | "offline"; text: string }) {
  manualStatus.value = status;
}

function onManualRoute(list: Journey[], selectedId: string) {
  if (!list.length) {
    onManualClear();
    return;
  }
  activeRouteMsgId.value = null;
  activeJourneys.value = list;
  activeJourneyId.value = selectedId;
  if (!isMobile.value) detailCollapsed.value = false;
}

function onManualSelect(journeyId: string) {
  if (!activeJourneys.value.some((j) => j.journey_id === journeyId)) return;
  activeJourneyId.value = journeyId;
  if (isMobile.value) {
    mobileDetailOpen.value = true;
    chatCollapsed.value = true;
  } else {
    detailCollapsed.value = false;
  }
}

function onManualClear() {
  activeRouteMsgId.value = null;
  activeJourneys.value = [];
  activeJourneyId.value = null;
  mobileDetailOpen.value = false;
}

function newId(prefix: string): string {
  seq += 1;
  return `${prefix}-${Date.now().toString(36)}-${seq}`;
}

function msgTag(msg: ChatMessage): string {
  if (msg.local) return "LOCAL";
  if (msg.payload?.mock) return "MOCK";
  if (msg.payload) return "AGENT";
  return "";
}

function msgTagClass(msg: ChatMessage): string {
  if (msg.local) return "is-local";
  if (msg.payload?.mock) return "is-mock";
  return "is-agent";
}

function journeysOf(payload?: ChatPayload | null): Journey[] {
  if (!payload) return [];
  const list = extractJourneys(payload);
  if (list.length) return list;
  if (payload.response?.journeys?.length) return payload.response.journeys;
  return [];
}

function initialJourneyId(list: Journey[], payload: ChatPayload): string | null {
  const best = list.find((j) => j.is_best);
  if (best) return best.journey_id;
  const wanted = payload.best_journey_id || payload.response?.best_journey_id;
  const byId = wanted ? list.find((j) => j.journey_id === wanted) : null;
  return (byId || list[0])?.journey_id || null;
}

function payloadIntent(payload: ChatPayload): string {
  return String(payload.intent || payload.parsed?.intent || "");
}

function planErrorOf(payload: ChatPayload): PlanError | null {
  if (payload.error) return payload.error;
  if (payload.response?.error) return payload.response.error;
  const stage = String(payload.stage || "");
  if (stage === "no_route") {
    return { code: payload.response?.status === "NO_ROUTE" ? "NO_ROUTE" : "NO_EDGE", message: payload.reply || "没有找到可行路线" };
  }
  if (stage === "invalid_request") {
    return { code: "INVALID_REQUEST", message: payload.reply || "请求信息不完整" };
  }
  if (stage === "error") {
    return { code: "PLANNER_ERROR", message: payload.reply || "请求未完成" };
  }
  if (stage === "weather_error") {
    return { code: "WEATHER_ERROR", message: payload.weather_error || payload.reply || "天气查询失败，请稍后重试。" };
  }
  if (stage === "weather_disabled") {
    return { code: "WEATHER_DISABLED", message: payload.reply || "当前服务未启用天气查询。" };
  }
  return null;
}

function errorStatusOf(payload: ChatPayload): string {
  if (payload.response?.status) return String(payload.response.status);
  const stage = String(payload.stage || "");
  if (stage === "weather_error") return "WEATHER_ERROR";
  if (stage === "weather_disabled") return "WEATHER_DISABLED";
  if (stage === "no_route") return "NO_ROUTE";
  if (stage === "invalid_request") return "INVALID_REQUEST";
  if (stage === "late") return "LATE";
  return stage;
}

function showReply(payload: ChatPayload): boolean {
  const stage = String(payload.stage || "");
  if (stage === "weather_error" || stage === "weather_disabled") return false;
  if (stage === "need_clarification" && payload.clarify) return false;
  return Boolean(payload.reply);
}

/** 反问阶段 ClarifyCard 已呈现问题；只从 reply 里提取卡片未覆盖的陈述句作为补充说明。 */
function clarifyExtra(payload: ChatPayload): string {
  if (String(payload.stage || "") !== "need_clarification" || !payload.clarify) return "";
  const reply = String(payload.reply || "").trim();
  if (!reply) return "";
  const sentences = reply.match(/[^。！？!?]+[。！？!?]?/g) || [reply];
  const extras: string[] = [];
  for (const raw of sentences) {
    const sentence = raw.trim();
    if (!sentence) continue;
    if (/[?？]\s*$/.test(sentence)) continue;
    if (/(哪里|哪儿|哪一个|哪个|什么|是否|吗|呢|还是)/.test(sentence)) continue;
    if (payload.clarify?.same_place && /相同|同一/.test(sentence)) continue;
    extras.push(sentence);
  }
  return extras.join(" ").replace(/\s+/g, " ").trim();
}

function isSelected(msgId: string, journeyId: string): boolean {
  return activeRouteMsgId.value === msgId && activeJourneyId.value === journeyId;
}

function onToggleJourney(msgId: string, journeyId: string) {
  const current = expandedByMsg.value[msgId];
  expandedByMsg.value = {
    ...expandedByMsg.value,
    [msgId]: current === journeyId ? null : journeyId,
  };
}

function activateForMessage(msgId: string, payload: ChatPayload) {
  const list = journeysOf(payload);
  if (list.length) {
    activeRouteMsgId.value = msgId;
    activeJourneys.value = list;
    activeJourneyId.value = initialJourneyId(list, payload);
    if (isMobile.value) {
      mobileDetailOpen.value = false;
      chatCollapsed.value = false;
    } else {
      detailCollapsed.value = false;
    }
    return;
  }

  const stage = String(payload.stage || "");
  const intent = payloadIntent(payload);
  const routeStages = ["ok", "late", "no_route", "invalid_request"];
  const shouldClear = routeStages.includes(stage) || (intent === "route" && stage !== "need_clarification");
  if (shouldClear) {
    activeRouteMsgId.value = null;
    activeJourneys.value = [];
    activeJourneyId.value = null;
    mobileDetailOpen.value = false;
  }
}

function scrollChatToBottom() {
  nextTick(() => {
    setTimeout(() => {
      chatScrollTop.value = 1000000 + Math.floor(Math.random() * 100000);
    }, 60);
  });
}

watch(
  () => messages.value.map((m) => `${m.id}:${m.payload ? "p" : ""}:${m.pending ? "w" : ""}`).join("|"),
  () => scrollChatToBottom()
);

function onSelectJourney(msgId: string, journeyId: string) {
  const msg = messages.value.find((m) => m.id === msgId);
  if (!msg?.payload) return;
  const list = journeysOf(msg.payload);
  if (!list.some((j) => j.journey_id === journeyId)) return;
  activeRouteMsgId.value = msgId;
  activeJourneys.value = list;
  activeJourneyId.value = journeyId;
  if (isMobile.value) {
    mobileDetailOpen.value = true;
    chatCollapsed.value = true;
  } else {
    detailCollapsed.value = false;
  }
}

function closeDetail() {
  mobileDetailOpen.value = false;
}

function onMapLoaded(manifest: MapManifest) {
  mapManifest.value = manifest;
}

async function refreshHealth() {
  if (mode.value !== "agent") {
    health.value = null;
    checking.value = false;
    return;
  }
  const seq = ++healthSeq;
  checking.value = true;
  const result = await checkHealth("agent", apiBase.value);
  if (seq !== healthSeq || mode.value !== "agent") return;
  health.value = result;
  checking.value = false;
}

function appendNote(text: string) {
  messages.value.push({ id: newId("n"), role: "assistant", text, local: true, time: nowHM() });
}

async function setMode(next: DataSourceMode) {
  if (busy.value || mode.value === next) return;
  mode.value = next;
  storageSet("wut.mode", next);
  health.value = null;
  checking.value = false;
  if (next === "agent") {
    appendNote(`已切换到 AGENT 模式：后续请求会发送到 ${apiBase.value}；此前消息与结果不会被重新规划。`);
    await refreshHealth();
    if (!health.value) {
      appendNote(`/health 当前不可达（${apiBase.value}）。仍可发送消息重试，或切回 MOCK 模式继续演示。`);
    }
  } else {
    healthSeq += 1;
    appendNote("已切换到离线 MOCK 模式：后续消息只使用前端内置的固定样例，不发起网络请求。");
  }
  scrollChatToBottom();
}

function onQuick(text: string) {
  if (busy.value) return;
  send(text);
}

function onSend() {
  if (busy.value) return;
  send(inputText.value);
}

function describeChatError(e: any): string {
  if (e instanceof AgentHttpError) {
    if (e.status > 0 && !String(e.message).includes(String(e.status))) {
      return `${e.message}（HTTP ${e.status}）`;
    }
    return e.message;
  }
  return e?.message || String(e || "未知错误");
}

async function send(rawText: string) {
  const text = String(rawText || "").trim();
  if (!text || busy.value) return;
  busy.value = true;
  inputText.value = "";

  const userMsg: ChatMessage = { id: newId("u"), role: "user", text, sourceText: text, time: nowHM() };
  const assistantId = newId("a");
  const assistantMsg: ChatMessage = { id: assistantId, role: "assistant", pending: true, sourceText: text, time: nowHM() };
  messages.value.push(userMsg, assistantMsg);
  scrollChatToBottom();

  const useMode = mode.value;
  const base = apiBase.value;

  try {
    const payload = await sendChat(text, useMode, base);
    const idx = messages.value.findIndex((m) => m.id === assistantId);
    if (idx >= 0) {
      messages.value[idx] = {
        id: assistantId,
        role: "assistant",
        sourceText: text,
        time: messages.value[idx].time || nowHM(),
        payload,
      };
    }
    latestPayload.value = payload;
    activateForMessage(assistantId, payload);

    if (useMode === "agent" && !health.value) {
      refreshHealth();
    }
  } catch (e: any) {
    const detail = describeChatError(e);
    const baseUrl = base.replace(/\/+$/, "") || base;
    const devHint = (import.meta as any).env?.DEV
      ? "\n开发环境请确认本地 Agent 已启动，并检查开发服务器代理配置。"
      : "";
    const localText =
      useMode === "agent"
        ? `请求失败：${detail}\n\n请确认当前数据源接口 ${baseUrl} 可访问（GET ${baseUrl}/health），或切到 MOCK 模式继续演示。${devHint}`
        : `本地样例加载失败：${detail}\n请确认 frontend/src/static/mock 下的 JSON 样例文件完整。`;
    const idx = messages.value.findIndex((m) => m.id === assistantId);
    if (idx >= 0) {
      messages.value[idx] = {
        id: assistantId,
        role: "assistant",
        sourceText: text,
        text: localText,
        local: true,
        retryText: text,
        time: messages.value[idx].time || nowHM(),
      };
    }
    latestPayload.value = null;
  } finally {
    busy.value = false;
    scrollChatToBottom();
  }
}

function retryMessage(msg: ChatMessage) {
  if (!msg.retryText || busy.value) return;
  send(msg.retryText);
}

function switchMockAndRetry(msg: ChatMessage) {
  if (!msg.retryText || busy.value) return;
  mode.value = "mock";
  storageSet("wut.mode", "mock");
  health.value = null;
  checking.value = false;
  healthSeq += 1;
  send(msg.retryText);
}

function onClarify(msg: ChatMessage, choice: ClarifyChoice) {
  const base = msg.sourceText || msg.text || "";
  const next = applyClarifyChoice(base, choice);
  if (busy.value) return;
  send(next);
}

function onExample(text: string) {
  if (isMobile.value) mobileDetailOpen.value = false;
  if (busy.value) return;
  send(text);
}

function updateViewport() {
  try {
    const info: any = uni.getSystemInfoSync();
    const w = Number(info?.windowWidth || info?.screenWidth);
    const h = Number(info?.windowHeight || info?.screenHeight);
    if (Number.isFinite(w) && w > 0) viewportW.value = w;
    if (Number.isFinite(h) && h > 0) viewportH.value = h;
  } catch (e) {
    /* keep defaults */
  }
}

function handleWindowResize() {
  updateViewport();
}

onMounted(() => {
  updateViewport();
  // #ifdef H5
  window.addEventListener("resize", handleWindowResize);
  // #endif
  if (typeof (uni as any).onWindowResize === "function") {
    (uni as any).onWindowResize(handleWindowResize);
  }

  if (mode.value === "agent") refreshHealth();

  const autoQuery = String(launch.autoQuery || "").trim();
  if (autoQuery) {
    nextTick(() => {
      send(autoQuery);
    });
  }
});

onUnmounted(() => {
  // #ifdef H5
  window.removeEventListener("resize", handleWindowResize);
  // #endif
  if (typeof (uni as any).offWindowResize === "function") {
    (uni as any).offWindowResize(handleWindowResize);
  }
});
</script>

<style scoped>
.page {
  position: fixed;
  inset: 0;
  overflow: hidden;
  background: #04182e;
  --hud-top: 84px;
  --detail-w: 388px;
  --chat-w: 420px;
  --gap: 18px;
}

.detail-panel {
  position: absolute;
  left: var(--gap);
  top: var(--hud-top);
  bottom: var(--gap);
  width: var(--detail-w);
  z-index: 1000;
  border: 1px solid rgba(111, 227, 255, 0.36);
  border-radius: 14px;
  overflow: hidden;
  background: #f6faff;
  box-shadow: 0 24px 60px rgba(2, 18, 38, 0.42);
  animation: panel-in 0.25s ease-out;
}

@keyframes panel-in {
  from {
    opacity: 0;
    transform: translateY(8px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}

.chat-panel {
  position: absolute;
  right: var(--gap);
  top: var(--hud-top);
  bottom: var(--gap);
  width: var(--chat-w);
  z-index: 1000;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  background: #f4f9ff;
  border: 1px solid rgba(111, 227, 255, 0.36);
  border-radius: 14px;
  box-shadow: 0 24px 60px rgba(2, 18, 38, 0.46);
  animation: panel-in 0.25s ease-out;
}

.chat-grip {
  display: none;
  flex-shrink: 0;
  padding: 6px 0 2px;
  align-items: center;
  justify-content: center;
  cursor: pointer;
}

.grip-bar {
  width: 38px;
  height: 4px;
  border-radius: 2px;
  background: rgba(111, 227, 255, 0.55);
}

.chat-head {
  position: relative;
  flex-shrink: 0;
  padding: 12px 14px 10px;
  display: flex;
  flex-direction: column;
  gap: 7px;
  background: linear-gradient(120deg, #06182d 0%, #0b2e53 58%, #0c3c68 100%);
  border-bottom: 1px solid rgba(111, 227, 255, 0.36);
  overflow: hidden;
}

.chat-head::before {
  content: "";
  position: absolute;
  inset: 0;
  background-image:
    linear-gradient(rgba(111, 227, 255, 0.055) 1px, transparent 1px),
    linear-gradient(90deg, rgba(111, 227, 255, 0.055) 1px, transparent 1px);
  background-size: 24px 24px;
  pointer-events: none;
}

.chat-head::after {
  content: "";
  position: absolute;
  right: 0;
  bottom: 0;
  width: 74px;
  height: 3px;
  background: linear-gradient(90deg, var(--cyan) 0%, var(--cyan) 24%, var(--yellow) 24%, var(--yellow) 100%);
  opacity: 0.9;
}

.chat-head-row {
  position: relative;
  z-index: 1;
  display: flex;
  align-items: center;
  gap: 8px;
}

.chat-title-wrap {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.chat-kicker {
  font-size: 8.5px;
  font-weight: 700;
  letter-spacing: 0.18em;
  color: var(--cyan);
  line-height: 1.2;
}

.chat-title {
  font-size: 16px;
  font-weight: 700;
  letter-spacing: 0.06em;
  color: #ffffff;
  line-height: 1.25;
}

.mode-switch {
  position: relative;
  flex-shrink: 0;
  display: flex;
  width: 98px;
  border: 1px solid rgba(111, 227, 255, 0.34);
  border-radius: 6px;
  overflow: hidden;
  background: rgba(4, 21, 40, 0.55);
  transform: skewX(-10deg);
}

.mode-tab {
  position: relative;
  z-index: 2;
  flex: 1 1 0;
  min-width: 0;
  text-align: center;
  padding: 5px 6px;
  font-family: var(--font-mono);
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.08em;
  color: #a7cbe7;
  cursor: pointer;
  line-height: 1.2;
  white-space: nowrap;
  transform: skewX(10deg);
  transition: color 0.3s ease-in-out;
}

.mode-tab:hover {
  color: #ffffff;
}

.mode-tab.active,
.mode-tab.active:hover {
  color: #06192e;
}

.mode-tab.disabled {
  opacity: 0.45;
  pointer-events: none;
}

/* From Uiverse.io by chase2k25 - https://uiverse.io/chase2k25/slimy-chipmunk-97
   MIT License, Copyright (c) chase2k25 (chandu.exe) */
.mode-glider {
  position: absolute;
  top: 0;
  bottom: 0;
  left: 0;
  z-index: 1;
  width: 50%;
  border-radius: 5px;
  pointer-events: none;
  transition: transform 0.5s cubic-bezier(0.37, 1.95, 0.66, 0.56), background 0.4s ease-in-out, box-shadow 0.4s ease-in-out;
}

.mode-glider.glider-mock {
  transform: translateX(0%);
  background: linear-gradient(135deg, rgba(192, 192, 192, 0.33), #e0e0e0);
  box-shadow: 0 0 18px rgba(192, 192, 192, 0.5), inset 0 0 10px rgba(255, 255, 255, 0.4);
}

.mode-glider.glider-agent {
  transform: translateX(100%);
  background: linear-gradient(135deg, rgba(255, 215, 0, 0.33), #ffcc00);
  box-shadow: 0 0 18px rgba(255, 215, 0, 0.5), inset 0 0 10px rgba(255, 235, 150, 0.4);
}

.collapse-btn {
  position: relative;
  display: flex;
  width: 28px;
  height: 28px;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  border: 1px solid rgba(150, 205, 238, 0.6);
  border-radius: 8px;
  background: linear-gradient(105deg, #eaf6fd 0%, #eaf6fd 36%, #ffffff 50%, #eaf6fd 64%, #e2f1fb 100%);
  box-shadow: 0 2px 8px rgba(9, 40, 74, 0.28);
  cursor: pointer;
  overflow: hidden;
  transition: transform 0.2s ease, filter 0.15s ease, box-shadow 0.2s ease;
}

.collapse-btn::before {
  content: "";
  position: absolute;
  inset: 0;
  z-index: 0;
  background: #111111;
  opacity: 0;
  pointer-events: none;
  transition: opacity 0.2s ease;
}

.collapse-btn::after {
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

.collapse-btn :deep(.ca-wrap),
.collapse-btn :deep(.ui-icon) {
  position: relative;
  z-index: 2;
}

.collapse-btn :deep(.ui-icon) {
  transition: color 0.2s ease;
}

@media (hover: hover) and (pointer: fine) {
  .collapse-btn:hover::before {
    opacity: 1;
  }

  .collapse-btn:hover::after {
    opacity: 0.16;
  }

  .collapse-btn:hover :deep(.ui-icon) {
    color: #ffffff !important;
  }
}

.collapse-btn:focus-visible::before {
  opacity: 1;
}

.collapse-btn:focus-visible::after {
  opacity: 0.16;
}

.collapse-btn:focus-visible {
  outline: 2px solid #2e7dc9;
  outline-offset: 2px;
}

.collapse-btn:focus-visible :deep(.ui-icon) {
  color: #ffffff !important;
}

.collapse-btn-hover {
  filter: brightness(1.06);
  box-shadow: 0 4px 12px rgba(9, 40, 74, 0.35);
}

.chat-panel.collapsed .collapse-btn {
  transform: rotate(180deg);
}

.edge-toggle {
  position: absolute;
  top: 50%;
  z-index: 1090;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 7px;
  width: 30px;
  height: 88px;
  border: 1px solid rgba(111, 227, 255, 0.4);
  background: linear-gradient(180deg, rgba(7, 29, 53, 0.96), rgba(10, 55, 100, 0.96));
  box-shadow: 0 12px 30px rgba(2, 18, 38, 0.45);
  cursor: pointer;
  opacity: 0;
  pointer-events: none;
  transition: transform 0.42s cubic-bezier(0.22, 1, 0.36, 1), opacity 0.24s ease, background 0.16s ease;
}

.detail-edge {
  left: 0;
  border-left: none;
  border-radius: 0 5px 5px 0;
  transform: translate3d(-100%, -50%, 0);
}

.chat-edge {
  right: 0;
  border-right: none;
  border-radius: 5px 0 0 5px;
  transform: translate3d(100%, -50%, 0);
}

.edge-toggle.show {
  opacity: 1;
  pointer-events: auto;
  transform: translate3d(0, -50%, 0);
}

.edge-toggle-hover {
  background: linear-gradient(180deg, rgba(14, 61, 108, 0.98), rgba(24, 94, 163, 0.98));
}

.edge-label {
  font-size: 8.5px;
  letter-spacing: 0.18em;
  color: var(--cyan);
  writing-mode: vertical-rl;
  line-height: 1;
}

.chat-sub {
  position: relative;
  z-index: 1;
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.chat-sub-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  flex-shrink: 0;
  background: var(--amber);
}

.chat-sub-dot.mock {
  background: var(--red);
  box-shadow: 0 0 6px rgba(255, 77, 109, 0.75);
}

.chat-sub-dot.online {
  background: var(--green);
  box-shadow: 0 0 6px rgba(22, 199, 132, 0.75);
}

.chat-sub-dot.offline {
  background: var(--red);
  box-shadow: 0 0 6px rgba(255, 77, 109, 0.75);
}

.chat-sub-dot.checking {
  background: var(--amber);
  animation: sub-blink 1s infinite steps(2, start);
}

@keyframes sub-blink {
  50% {
    opacity: 0.3;
  }
}

.chat-sub-text {
  font-size: 10.5px;
  line-height: 1.4;
  color: #9fc5e0;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.panel-tabs {
  position: relative;
  z-index: 1;
  display: flex;
  gap: 4px;
  padding: 2px;
  border-radius: 7px;
  background: rgba(4, 21, 40, 0.5);
  border: 1px solid rgba(111, 227, 255, 0.22);
}

.panel-tab {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 5px;
  height: 23px;
  border-radius: 5px;
  font-size: 10.5px;
  font-weight: 600;
  letter-spacing: 0.04em;
  color: #a7cbe7;
  cursor: pointer;
  transition: background 0.2s ease, color 0.2s ease, box-shadow 0.2s ease;
}

.panel-tab:hover {
  color: #ffffff;
}

.panel-tab.active {
  background: linear-gradient(120deg, #ffd24d, #f3b92a);
  color: #06192e;
  box-shadow: 0 2px 8px rgba(243, 185, 42, 0.28);
}

.manual-panel-wrap {
  flex: 1;
  min-height: 0;
}

.chat-body {
  flex: 1;
  min-height: 0;
  width: 100%;
  /* 滚动容器本身贴到面板右边缘（滚动条整体右移），气泡悬停所需的右侧空间放到 .msg 上 */
  padding: 12px 0 6px 12px;
  box-sizing: border-box;
}

/* 聊天面板滚动条：几乎贴住面板右边界，保留约 4px 可见空隙（仅聊天区） */
.chat-body.wut-scroll::-webkit-scrollbar {
  width: 9px;
}

.chat-body.wut-scroll::-webkit-scrollbar-thumb {
  background: rgba(63, 169, 255, 0.24);
  border-radius: 8px;
  border-right: 4px solid transparent;
  border-left: 1px solid transparent;
  background-clip: content-box;
}

.chat-body.wut-scroll::-webkit-scrollbar-thumb:hover {
  background: rgba(63, 169, 255, 0.46);
  background-clip: content-box;
  border-right: 4px solid transparent;
  border-left: 1px solid transparent;
}

.msg {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin-bottom: 12px;
  /* 右侧多留 20px：气泡悬停 scale(1.05) 向右扩展时右侧描边不被面板裁断 */
  padding-right: 20px;
  box-sizing: border-box;
}

.msg.is-user {
  flex-direction: row-reverse;
}

.avatar {
  width: 26px;
  height: 26px;
  margin-top: 2px;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 50%;
  background: linear-gradient(145deg, #0b3761, #1f6fb5);
  border: 1px solid rgba(111, 227, 255, 0.55);
  box-shadow: 0 3px 10px rgba(10, 50, 90, 0.25);
}

.msg-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.msg.is-user .msg-main {
  align-items: flex-end;
}

.msg-meta {
  display: flex;
  align-items: center;
  gap: 6px;
}

.msg-who {
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.08em;
  color: #44688b;
}

.msg-tag {
  font-size: 8px;
  font-weight: 700;
  letter-spacing: 0.1em;
  padding: 1px 4px;
  border-radius: 6px;
  line-height: 1.4;
  background: #e3eefb;
  color: #52728f;
}

.msg-tag.is-local {
  background: #fff1d2;
  color: #8a6100;
}

.msg-tag.is-mock {
  background: #ffefbe;
  color: #7a5800;
}

.msg-tag.is-agent {
  background: #dff5ff;
  color: #0d5f8a;
}

.msg-time {
  font-size: 9px;
  color: #6b8dab;
  letter-spacing: 0.06em;
}

.bubble {
  position: relative;
  max-width: 100%;
  padding: 9px 11px;
  border: 1px solid #d5e6f7;
  border-radius: 14px;
  background: #ffffff;
  box-shadow: 0 2px 8px rgba(15, 50, 90, 0.05);
}

.assistant-bubble {
  border-top-left-radius: 4px;
  transform-origin: left center;
}

.assistant-bubble::before {
  content: "";
  position: absolute;
  left: -5px;
  top: 6px;
  width: 10px;
  height: 10px;
  background: #ffffff;
  border-left: 1px solid #d5e6f7;
  border-bottom: 1px solid #d5e6f7;
  transform: rotate(45deg);
}

.bubble-text {
  display: block;
  font-size: 12.5px;
  line-height: 1.68;
  color: #234461;
  white-space: pre-wrap;
  word-break: break-word;
}

.clarify-extra {
  padding: 0 2px;
}

.clarify-extra-text {
  display: block;
  font-size: 11.5px;
  line-height: 1.55;
  color: #7a5a28;
}

.user-bubble {
  background: linear-gradient(135deg, #0b3d6d 0%, #1668b0 100%);
  border-color: #1668b0;
  border-top-right-radius: 4px;
  transform-origin: right center;
  box-shadow: 0 4px 14px rgba(12, 62, 110, 0.25);
}

.user-bubble::before {
  content: "";
  position: absolute;
  right: -5px;
  top: 6px;
  width: 10px;
  height: 10px;
  background: #0c3d6d;
  border-right: 1px solid #1668b0;
  border-top: 1px solid #1668b0;
  transform: rotate(45deg);
}

.user-bubble .bubble-text {
  color: #f1faff;
}

.pending {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 9px 11px;
  border: 1px dashed #c5dcf1;
  border-radius: 10px;
  background: #ffffff;
}

.typing {
  display: flex;
  align-items: center;
  gap: 3px;
}

.typing-dot {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: #3f8fd0;
  animation: typing-bounce 1.1s ease-in-out infinite;
}

.typing-dot:nth-child(2) {
  animation-delay: 0.16s;
}

.typing-dot:nth-child(3) {
  animation-delay: 0.32s;
}

@keyframes typing-bounce {
  0%,
  70%,
  100% {
    transform: translateY(0);
    opacity: 0.45;
  }
  35% {
    transform: translateY(-3px);
    opacity: 1;
  }
}

.pending-text {
  font-size: 11.5px;
  color: #6e8aa2;
}

.journey-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.late-note {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  padding: 7px 9px;
  border: 1px solid #f0dcae;
  border-left: 3px solid var(--yellow-deep);
  border-radius: 6px;
  background: #fffaf0;
}

.late-note-text {
  font-size: 10.5px;
  line-height: 1.55;
  color: #7b5a17;
}

.msg-note {
  font-size: 10.5px;
  line-height: 1.5;
  color: #8199ae;
  padding: 0 2px;
}

.msg-warnings {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 0 2px;
}

.msg-warning {
  font-size: 10.5px;
  line-height: 1.5;
  color: #9a6f18;
}

.msg-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.msg-action {
  padding: 5px 11px;
  font-size: 11px;
  font-weight: 600;
  color: #1c5f9d;
  background: #ffffff;
  border: 1px solid rgba(63, 169, 255, 0.45);
  border-radius: 8px;
  cursor: pointer;
}

.msg-action-hover {
  background: #eaf5ff;
}

.msg-action.alt {
  color: #8a5d00;
  border-color: rgba(255, 176, 32, 0.6);
  background: #fff9ec;
}

.chat-input-wrap {
  flex-shrink: 0;
  padding: 6px 12px 10px;
  border-top: 1px solid #dcebf9;
  background: #f7fbff;
}

.chat-chips {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 2px 0 7px;
  overflow-x: auto;
  white-space: nowrap;
  scrollbar-width: none;
}

.chat-chips::-webkit-scrollbar {
  display: none;
}

.chat-chips.disabled {
  opacity: 0.5;
  pointer-events: none;
}

.chip-label {
  flex-shrink: 0;
  font-size: 8.5px;
  font-weight: 700;
  letter-spacing: 0.12em;
  color: #8da4ba;
}

/* From Uiverse.io by gharsh11032000 - https://uiverse.io/gharsh11032000/foolish-sloth-90
   MIT License, Copyright (c) gharsh11032000 (Harsh Gupta) */
.chip {
  position: relative;
  flex-shrink: 0;
  padding: 4px 9px;
  border: 1px solid #cfe2f4;
  border-radius: 12px;
  background: #ffffff;
  cursor: pointer;
  overflow: hidden;
  transition: transform 0.3s cubic-bezier(0.23, 1, 0.32, 1), box-shadow 0.3s cubic-bezier(0.23, 1, 0.32, 1),
    border-color 0.3s ease;
}

.chip::before {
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

@media (hover: hover) and (pointer: fine) {
  .chip:hover::before {
    transform: scale(6);
  }

  .chip:hover {
    transform: scale(1.1);
    border-color: #8cc6ff;
    box-shadow: 0 0 20px rgba(63, 169, 255, 0.4);
    z-index: 1;
  }
}

.chip-hover::before,
.chip:focus-visible::before {
  transform: scale(6);
}

.chip-hover {
  border-color: #8cc6ff;
}

.chip:focus-visible {
  transform: scale(1.1);
  border-color: #8cc6ff;
  box-shadow: 0 0 20px rgba(63, 169, 255, 0.4);
  outline: 2px solid #2e7dc9;
  outline-offset: 2px;
}

.chip:active {
  transform: scale(1);
}

.chip-text {
  position: relative;
  z-index: 1;
  font-size: 10.5px;
  color: #2d5d8d;
  white-space: nowrap;
}

.chat-input-row {
  display: flex;
  align-items: center;
  gap: 8px;
}

/* From Uiverse.io by RashadGhzi - https://uiverse.io/RashadGhzi/smooth-skunk-12
   MIT License, Copyright (c) RashadGhzi (Md.Rashad) */
.chat-input {
  flex: 1;
  height: 40px;
  padding: 0 12px;
  font-size: 12.5px;
  color: #153a5d;
  background: #f3f4f6;
  border: 1px solid #d1d5db;
  border-radius: 8px;
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.05);
  transition: all 0.3s ease-in-out;
}

.chat-input:hover {
  border-color: #93c5fd;
  box-shadow: 0 10px 15px -3px rgba(0, 0, 0, 0.1), 0 4px 6px -2px rgba(0, 0, 0, 0.05);
}

.chat-input:focus-within {
  transform: translateY(-4px);
  border-color: #93c5fd;
  outline: 2px solid #93c5fd;
  outline-offset: 2px;
}

.chat-input :deep(input:focus) {
  outline: none;
}

/* From Uiverse.io by felipesntr - https://uiverse.io/felipesntr/strange-bobcat-47
   MIT License, Copyright (c) felipesntr (Felipe Santos) */
.send-btn {
  width: 46px;
  height: 40px;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  border: 1px solid rgba(111, 227, 255, 0.55);
  border-radius: 8px;
  background: linear-gradient(135deg, #1f7ae0 0%, #0b4a8a 100%);
  box-shadow: 0 6px 14px rgba(15, 82, 150, 0.3);
  cursor: pointer;
  transition: all 0.2s ease-in-out;
}

.send-btn:not(.disabled) {
  border: 2px solid #24b4fb;
  border-radius: 14px;
  background: #24b4fb;
}

@media (hover: hover) and (pointer: fine) {
  .send-btn:not(.disabled):hover {
    background: #0071e2;
  }
}

.send-btn-hover:not(.disabled) {
  background: #0071e2;
}

.send-btn.disabled {
  opacity: 0.42;
  pointer-events: none;
  box-shadow: none;
}

.input-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-top: 6px;
}

.input-foot-text {
  font-size: 9.5px;
  color: #8aa0b5;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.input-foot-count {
  flex-shrink: 0;
  font-size: 9.5px;
  color: #8aa0b5;
}

@media (max-width: 1279px) and (min-width: 1024px) {
  .page {
    --hud-top: 82px;
    --detail-w: 340px;
    --chat-w: 372px;
    --gap: 14px;
  }
}

@media (min-width: 1024px) {
  .detail-panel,
  .chat-panel {
    transition: transform 0.46s cubic-bezier(0.22, 1, 0.36, 1), box-shadow 0.32s ease;
    will-change: transform;
  }

  .detail-panel.retracted {
    transform: translate3d(calc(-100% - var(--gap)), 0, 0);
    pointer-events: none;
  }

  .chat-panel.retracted {
    transform: translate3d(calc(100% + var(--gap)), 0, 0);
    pointer-events: none;
  }
}

@media (prefers-reduced-motion: reduce) {
  .detail-panel,
  .chat-panel,
  .edge-toggle {
    transition: none !important;
  }
}

@media (max-width: 1023px) {
  .page {
    --hud-top: 74px;
    --gap: 0px;
  }

  .detail-panel {
    left: 0;
    right: 0;
    top: var(--hud-top);
    bottom: 0;
    width: auto;
    border-left: none;
    border-right: none;
    border-bottom: none;
    border-radius: 16px 16px 0 0;
    z-index: 1100;
    box-shadow: 0 -18px 50px rgba(2, 18, 38, 0.5);
  }

  .chat-panel {
    left: 0;
    right: 0;
    top: auto;
    bottom: 0;
    width: auto;
    height: 58vh;
    border-left: none;
    border-right: none;
    border-bottom: none;
    border-radius: 16px 16px 0 0;
    z-index: 1000;
    box-shadow: 0 -18px 50px rgba(2, 18, 38, 0.5);
    transition: height 0.22s ease;
    animation: none;
  }

  .chat-panel.collapsed {
    height: 64px;
  }

  .chat-panel.collapsed .chat-sub,
  .chat-panel.collapsed .panel-tabs,
  .chat-panel.collapsed .chat-body,
  .chat-panel.collapsed .chat-input-wrap,
  .chat-panel.collapsed .manual-panel-wrap {
    display: none;
  }

  .chat-panel.collapsed .chat-head {
    padding: 4px 12px 8px;
  }

  .chat-panel.collapsed .chat-title {
    font-size: 14px;
  }

  .collapse-btn {
    display: flex;
  }

  .chat-grip {
    display: flex;
  }
}

@media (max-width: 960px) {
  .page {
    --hud-top: 68px;
  }
}

@media (max-width: 480px) {
  .chat-head {
    padding: 10px 12px 8px;
  }

  .chat-body {
    padding: 10px 0 4px 10px;
  }

  .msg {
    padding-right: 10px;
  }

  .chat-input-wrap {
    padding: 6px 10px 8px;
  }

  .input-foot-text {
    font-size: 9px;
  }

  .mode-tab {
    padding: 5px 7px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .mode-glider {
    transition-duration: 0.01ms;
  }
}
</style>
