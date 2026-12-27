<template>
  <view class="clarify lift">
    <view class="cl-head">
      <view class="cl-title-wrap">
        <UiIcon name="spark" :size="14" color="#b07a12" />
        <text class="cl-title">需要确认</text>
      </view>
      <text class="cl-kicker mono">CLARIFY</text>
    </view>

    <view v-for="(a, ai) in ambiguous" :key="`amb-${ai}`" class="cl-group">
      <text class="cl-q">「{{ a.matched }}」{{ a.slot === "origin" ? "作为起点" : "作为终点" }}，指的是：</text>
      <view class="cl-chips">
        <view
          v-for="c in a.candidates"
          :key="c.node_id"
          class="cl-chip"
          hover-class="cl-chip-hover"
          @click="pickAmbiguous(a, c)"
        >
          <UiIcon name="pin" :size="12" color="#1f6fb8" />
          <text class="cl-chip-text">{{ c.name }}</text>
        </view>
      </view>
    </view>

    <view v-for="slot in missingSlots" :key="`miss-${slot}`" class="cl-group">
      <text class="cl-q">{{ slot === "origin" ? "你从哪里出发？" : "你要去哪里？" }}</text>
      <view class="cl-chips">
        <view
          v-for="name in suggestions(slot)"
          :key="name"
          class="cl-chip"
          hover-class="cl-chip-hover"
          @click="pickMissing(slot, name)"
        >
          <UiIcon :name="slot === 'origin' ? 'pin' : 'plus'" :size="12" color="#1f6fb8" />
          <text class="cl-chip-text">{{ name }}</text>
        </view>
      </view>
    </view>

    <view v-if="past" class="cl-group">
      <text class="cl-q">今天这个时间已经过去，是否改查明天同一时间？</text>
      <view class="cl-chips">
        <view class="cl-chip cl-chip-accent" hover-class="cl-chip-hover" @click="pickTime">
          <UiIcon name="clock" :size="12" color="#08203a" />
          <text class="cl-chip-text">改成明天同一时间</text>
        </view>
      </view>
    </view>

    <view v-if="samePlace" class="cl-warn">
      <UiIcon name="warning" :size="13" color="#a0641a" />
      <text class="cl-warn-text">起点与终点相同，重新输入一个不同的目的地试试。</text>
    </view>

    <view v-if="otherMissing.length" class="cl-warn">
      <UiIcon name="info" :size="13" color="#a0641a" />
      <text class="cl-warn-text">还需要补充：{{ otherMissing.join("、") }}</text>
    </view>

    <text class="cl-note">点选后会带着完整问句重新发送请求。</text>
  </view>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import type { ChatPayload, ClarifyAmbiguous, ClarifyCandidate } from "../types/contract";
import { DESTINATION_SUGGESTION_IDS, ORIGIN_SUGGESTION_IDS } from "../utils/clarify";
import type { ClarifyChoice } from "../utils/clarify";
import { loadPoiLabels } from "../utils/poi";
import UiIcon from "./UiIcon.vue";

const props = defineProps<{
  payload: ChatPayload;
}>();

const emit = defineEmits<{
  (e: "choose", choice: ClarifyChoice): void;
}>();

const ambiguous = computed<ClarifyAmbiguous[]>(() => {
  const c = props.payload.clarify;
  if (c && c.ambiguous) return c.ambiguous;
  return props.payload.parsed?.ambiguous || [];
});

const missing = computed<string[]>(() => {
  const c = props.payload.clarify;
  if (c && Array.isArray(c.missing)) return c.missing;
  return props.payload.parsed?.missing || [];
});

const missingSlots = computed(() => missing.value.filter((s) => s === "origin" || s === "destination"));
const otherMissing = computed(() => missing.value.filter((s) => s !== "origin" && s !== "destination"));

const past = computed(() => {
  const c = props.payload.clarify;
  if (c) return Boolean(c.time_in_past_today);
  return Boolean(props.payload.parsed?.time_in_past_today);
});

const samePlace = computed(() => {
  const c = props.payload.clarify;
  if (c) return Boolean(c.same_place);
  return Boolean(props.payload.parsed?.same_place);
});

const poiLabels = ref<Record<string, string>>({});

onMounted(async () => {
  poiLabels.value = await loadPoiLabels();
});

function suggestions(slot: string): string[] {
  const ids = slot === "origin" ? ORIGIN_SUGGESTION_IDS : DESTINATION_SUGGESTION_IDS;
  return ids.map((id) => poiLabels.value[id]).filter((name): name is string => Boolean(name));
}

function pickAmbiguous(group: ClarifyAmbiguous, candidate: ClarifyCandidate) {
  emit("choose", {
    kind: "ambiguous",
    slot: group.slot,
    matched: group.matched,
    value: candidate.name,
  });
}

function pickMissing(slot: string, value: string) {
  if (slot === "origin" || slot === "destination") {
    emit("choose", { kind: "missing", slot, value });
  }
}

function pickTime() {
  emit("choose", { kind: "time" });
}
</script>

<style scoped>
.clarify {
  padding: 12px 13px 10px;
  background: linear-gradient(155deg, #fffdf7 0%, #fff9ec 100%);
  border: 1px solid #f2dfb4;
  border-left: 3px solid var(--yellow-deep);
  border-radius: 10px;
}

.cl-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 6px;
}

.cl-title-wrap {
  display: flex;
  align-items: center;
  gap: 6px;
}

.cl-title {
  font-size: 12.5px;
  font-weight: 700;
  color: #7a5206;
  letter-spacing: 0.04em;
}

.cl-kicker {
  font-size: 9px;
  font-weight: 700;
  letter-spacing: 0.14em;
  color: #c39a4f;
}

.cl-group {
  margin-top: 9px;
}

.cl-q {
  display: block;
  font-size: 12px;
  line-height: 1.6;
  color: #5c4a28;
}

.cl-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 6px;
}

.cl-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 5px 9px;
  background: #ffffff;
  border: 1px solid #cfe2f5;
  border-radius: 6px;
  cursor: pointer;
  transition: border-color 0.14s ease, background 0.14s ease, transform 0.14s ease;
}

.cl-chip:hover,
.cl-chip-hover {
  border-color: var(--blue-bright);
  background: #f2f9ff;
  transform: translateY(-1px);
}

.cl-chip-accent {
  background: linear-gradient(120deg, var(--yellow), var(--yellow-deep));
  border-color: #e9b23c;
}

.cl-chip-accent:hover,
.cl-chip-accent.cl-chip-hover {
  background: linear-gradient(120deg, #ffe07a, var(--yellow));
  border-color: #d5a123;
}

.cl-chip-text {
  font-size: 12px;
  font-weight: 600;
  color: #1f4c7c;
  line-height: 1.4;
}

.cl-chip-accent .cl-chip-text {
  color: #08203a;
}

.cl-warn {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  margin-top: 9px;
  padding: 6px 8px;
  background: #fff3e2;
  border-radius: 6px;
}

.cl-warn-text {
  font-size: 11.5px;
  line-height: 1.55;
  color: #8a5a17;
}

.cl-note {
  display: block;
  margin-top: 9px;
  font-size: 10px;
  color: #b39b6e;
  letter-spacing: 0.02em;
}
</style>
