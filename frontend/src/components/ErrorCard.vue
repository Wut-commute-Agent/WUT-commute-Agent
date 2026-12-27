<template>
  <view class="err-card lift">
    <view class="ec-head">
      <view class="ec-icon">
        <UiIcon name="warning" :size="18" color="#ff8da1" />
      </view>
      <view class="ec-title-wrap">
        <text class="ec-title">{{ title }}</text>
        <text class="ec-sub mono">{{ code || "PLAN ERROR" }}</text>
      </view>
      <view v-if="statusText" class="ec-status mono">{{ statusText }}</view>
    </view>

    <text class="ec-message">{{ message }}</text>

    <view v-if="hint" class="ec-hint">
      <UiIcon name="info" :size="13" color="#c98900" />
      <text class="ec-hint-text">{{ hint }}</text>
    </view>

    <view v-if="detailsText" class="ec-details">
      <text class="ec-details-text mono">{{ detailsText }}</text>
    </view>
  </view>
</template>

<script setup lang="ts">
import { computed } from "vue";
import type { PlanError } from "../types/contract";
import UiIcon from "./UiIcon.vue";

const props = defineProps<{
  error: PlanError | null;
  status?: string | null;
}>();

const code = computed(() => props.error?.code || "");
const message = computed(() => props.error?.message || "请求未完成，接口没有返回更多说明。");
const hint = computed(() => props.error?.hint || "");

const TITLE_MAP: Record<string, string> = {
  DEADLINE_INFEASIBLE: "按当前条件赶不上截止时间",
  NO_EDGE: "没有找到可行路线",
  NO_ROUTE: "没有找到可行路线",
  BAD_REQUEST: "请求信息不完整",
  INVALID_REQUEST: "请求信息不完整",
  PLANNER_ERROR: "规划器暂时不可用",
  WEATHER_ERROR: "天气服务暂时不可用",
  WEATHER_DISABLED: "天气查询未启用",
  UNKNOWN: "请求未完成",
};

const title = computed(() => TITLE_MAP[code.value] || "规划未完成");

const statusText = computed(() => {
  if (!props.status) return "";
  const s = String(props.status);
  if (s === "NO_ROUTE") return "NO_ROUTE";
  if (s === "INVALID_REQUEST") return "INVALID_REQUEST";
  if (s === "PLANNER_ERROR") return "PLANNER_ERROR";
  if (s === "weather_error") return "WEATHER_ERROR";
  if (s === "error") return "ERROR";
  return s.toUpperCase();
});

const detailsText = computed(() => {
  const d = props.error?.details;
  if (!d) return "";
  try {
    const s = typeof d === "string" ? d : JSON.stringify(d);
    return s.length > 220 ? s.slice(0, 219) + "…" : s;
  } catch (e) {
    return "";
  }
});
</script>

<style scoped>
.err-card {
  position: relative;
  padding: 12px 13px 12px;
  background: linear-gradient(155deg, #fff8f9 0%, #fff1f4 100%);
  border: 1px solid #ffc5d0;
  border-left: 3px solid var(--red);
  border-radius: 10px;
  overflow: hidden;
}

.err-card::after {
  content: "";
  position: absolute;
  right: -20px;
  top: -20px;
  width: 70px;
  height: 70px;
  border: 1px solid rgba(255, 77, 109, 0.18);
  transform: rotate(45deg);
  pointer-events: none;
}

.ec-head {
  display: flex;
  align-items: center;
  gap: 8px;
}

.ec-icon {
  width: 30px;
  height: 30px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  background: #3c1220;
  flex-shrink: 0;
}

.ec-title-wrap {
  display: flex;
  flex-direction: column;
  gap: 1px;
  min-width: 0;
  margin-right: auto;
}

.ec-title {
  font-size: 13.5px;
  font-weight: 700;
  color: #7d1d33;
  line-height: 1.35;
}

.ec-sub {
  font-size: 9.5px;
  font-weight: 700;
  letter-spacing: 0.12em;
  color: #c05b72;
}

.ec-status {
  flex-shrink: 0;
  font-size: 9px;
  font-weight: 700;
  letter-spacing: 0.08em;
  color: #a13d56;
  border: 1px solid #efb6c3;
  border-radius: 6px;
  padding: 2px 5px;
  background: rgba(255, 255, 255, 0.6);
}

.ec-message {
  display: block;
  margin-top: 9px;
  font-size: 12.5px;
  line-height: 1.65;
  color: #5b2a38;
  white-space: pre-wrap;
  word-break: break-word;
}

.ec-hint {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  margin-top: 9px;
  padding: 7px 9px;
  background: #fff8e8;
  border: 1px solid #f2ddb0;
  border-radius: 6px;
}

.ec-hint-text {
  font-size: 11.5px;
  line-height: 1.6;
  color: #7b5a1b;
}

.ec-details {
  margin-top: 8px;
  padding-top: 7px;
  border-top: 1px dashed #f1c9d2;
}

.ec-details-text {
  font-size: 10px;
  line-height: 1.5;
  color: #a06b78;
  word-break: break-all;
}
</style>
