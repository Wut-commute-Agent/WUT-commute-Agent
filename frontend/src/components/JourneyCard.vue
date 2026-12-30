<template>
  <!-- From Uiverse.io by SivarajRathinam - https://uiverse.io/SivarajRathinam/curly-rabbit-26
       MIT License, Copyright (c) SivarajRathinam (Sivaraj Rathinam) -->
  <view
    class="jcard lift jc-acc"
    :class="{ selected, best: journey.is_best, 'is-open': expanded }"
    @click="onCardClick"
  >
    <view class="jc-rail"></view>

    <view class="jc-acc-head">
      <view class="jc-head">
        <view class="jc-badge" :class="`label-${journey.label}`">
          <text>{{ journeyLabelText(journey.label) }}</text>
        </view>
        <text class="jc-title">{{ journey.title }}</text>
        <view class="jc-conf" :class="`conf-${journey.confidence || 'unknown'}`">
          <text class="mono">{{ journey.confidence || "--" }}</text>
        </view>
        <view class="jc-acc-icon">
          <UiIcon name="chevronDown" :size="16" color="#4e7398" />
        </view>
      </view>

      <view class="jc-time-row">
        <view class="jc-time">
          <text class="t-start mono">{{ clockHM(summary.depart_at) }}</text>
          <view class="t-arrow">
            <view class="t-line"></view>
            <UiIcon name="arrowRight" :size="13" color="#2e7dc9" />
          </view>
          <text class="t-end mono">{{ clockHM(summary.arrive_at) }}</text>
          <text class="t-unit">出发 → 到达</text>
        </view>
        <view class="jc-dur">
          <text class="dur-num mono">{{ summary.total_minutes }}</text>
          <text class="dur-unit">分钟</text>
        </view>
      </view>

      <view class="jc-status-row">
        <view class="jc-severity" :class="`tone-${tone}`">
          <view class="sev-dot"></view>
          <text class="sev-label">{{ onTimeLabel(journey.on_time?.level) }}</text>
          <text v-if="probText" class="sev-prob mono">{{ probText }}</text>
        </view>
        <text class="jc-ot-detail">{{ onTimeDetail(journey) }}</text>
        <text v-if="journey.on_time?.deadline" class="jc-deadline mono">截止 {{ clockHM(journey.on_time?.deadline) }}</text>
      </view>
    </view>

    <view class="jc-acc-content" @click.stop>
      <view class="jc-acc-inner">
        <view class="jc-dash"></view>

        <view class="jc-meta">
          <view class="meta-item">
            <UiIcon name="walk" :size="13" color="#2b74b8" />
            <text class="meta-text">{{ walkText }}</text>
          </view>
          <view class="meta-item">
            <UiIcon name="clock" :size="13" color="#2b74b8" />
            <text class="meta-text">{{ waitText }}</text>
          </view>
          <view class="meta-item">
            <UiIcon name="bus" :size="13" color="#2b74b8" />
            <text class="meta-text">{{ rideText }}</text>
          </view>
          <view v-if="(summary.transfers || 0) > 0" class="meta-item">
            <UiIcon name="route" :size="13" color="#2b74b8" />
            <text class="meta-text">换乘 {{ summary.transfers }} 次</text>
          </view>
          <view class="meta-item meta-cost">
            <text class="meta-text">费用 {{ costText }}</text>
          </view>
        </view>

        <view v-if="reason" class="jc-reason">
          <view class="reason-tag mono">WHY</view>
          <text class="reason-text">{{ reason }}</text>
        </view>

        <view v-if="journey.weather_adjustment && journey.weather_adjustment.applied" class="jc-weather">
          <UiIcon name="cloud" :size="13" color="#9a6a00" />
          <text class="weather-text">{{ weatherNote }}</text>
        </view>

        <view v-if="missingBusGeometry" class="jc-geo-note">
          <UiIcon name="info" :size="12" color="#8a641f" />
          <text class="jc-geo-text">含校园巴士路段，线路几何暂缺，地图以浅蓝虚线连接起终点。</text>
        </view>

        <view class="jc-foot">
          <text class="jc-legs">{{ journey.legs.length }} 段行程 · {{ pathText }}</text>
          <view v-if="selected" class="jc-open">
            <text class="jc-open-text">已联动地图</text>
            <UiIcon name="arrowRight" :size="12" color="#1f7ae0" />
          </view>
          <view v-else class="jc-open dim">
            <text class="jc-open-text dim">点击查看</text>
            <UiIcon name="chevronRight" :size="12" color="#7c94ad" />
          </view>
        </view>
      </view>
    </view>
  </view>
</template>

<script setup lang="ts">
import { computed } from "vue";
import type { Journey } from "../types/contract";
import {
  clockHM,
  journeyLabelText,
  metersText,
  onTimeDetail,
  onTimeLabel,
  onTimeTone,
  probabilityText,
} from "../utils/format";
import UiIcon from "./UiIcon.vue";

const props = defineProps<{
  journey: Journey;
  selected?: boolean;
  expanded?: boolean;
}>();

const emit = defineEmits<{
  (e: "select", journeyId: string): void;
  (e: "toggle", journeyId: string): void;
}>();

function onCardClick() {
  emit("select", props.journey.journey_id);
  emit("toggle", props.journey.journey_id);
}

const summary = computed(() => props.journey.summary);
const tone = computed(() => onTimeTone(props.journey.on_time?.level));
const probText = computed(() => probabilityText(props.journey.on_time?.probability));
const reason = computed(() => {
  const reasons = props.journey.score?.reasons;
  return reasons && reasons.length ? reasons[0] : "";
});

const walkText = computed(() => {
  const s = summary.value;
  const dist = metersText(s.walk_meters);
  return s.walk_minutes == null ? `步行 ${dist}` : `步行 ${dist} · ${s.walk_minutes} 分`;
});
const waitText = computed(() =>
  summary.value.wait_minutes == null ? "候车时间未提供" : `候车 ${summary.value.wait_minutes} 分`
);
const rideText = computed(() =>
  summary.value.ride_minutes == null ? "乘车时间未提供" : `乘车 ${summary.value.ride_minutes} 分`
);
const pathText = computed(() => {
  const p = props.journey.path;
  if (!p) return "途经节点未提供";
  return `${p.nodes?.length ?? 0} 个途经节点`;
});

const missingBusGeometry = computed(() =>
  props.journey.legs.some((leg) => leg.mode === "campus_bus" && (!Array.isArray(leg.geometry) || leg.geometry.length < 2))
);

const costText = computed(() => {
  const v = summary.value.cost_cny;
  if (v == null) return "未计";
  return `¥${v}`;
});

const weatherNote = computed(() => {
  const wa = props.journey.weather_adjustment;
  if (!wa) return "";
  const parts: string[] = [];
  if (wa.walk_speed_factor != null && wa.walk_speed_factor !== 1) parts.push(`步行速度 ×${wa.walk_speed_factor}`);
  if (wa.bus_ride_delay_minutes) parts.push(`乘车 +${wa.bus_ride_delay_minutes} 分钟`);
  if (!parts.length && wa.notes?.length) return wa.notes[0];
  return `天气已计入：${parts.join("，")}`;
});
</script>

<style scoped>
.jcard {
  position: relative;
  background: linear-gradient(160deg, #ffffff 0%, #f7fbff 100%);
  border: 1px solid #d3e6fa;
  border-radius: 10px;
  box-shadow: 0 4px 14px rgba(12, 52, 100, 0.07);
  transition: border-color 0.16s ease, box-shadow 0.16s ease, transform 0.16s ease;
  cursor: pointer;
  overflow: hidden;
}

.jcard:hover {
  border-color: #8cc6ff;
  box-shadow: 0 8px 22px rgba(12, 52, 100, 0.12);
}

.jcard.selected {
  border-color: var(--blue-bright);
  box-shadow: 0 0 0 1px var(--blue-bright), 0 10px 26px rgba(31, 122, 224, 0.2);
  background: linear-gradient(160deg, #ffffff 0%, #eef7ff 100%);
}

/* From Uiverse.io by SivarajRathinam - https://uiverse.io/SivarajRathinam/curly-rabbit-26
   MIT License, Copyright (c) SivarajRathinam (Sivaraj Rathinam) */
.jc-acc-head {
  padding: 10px 12px 10px 16px;
  background-color: #f1f1f1;
  cursor: pointer;
  text-align: left;
}

.jc-acc-content {
  max-height: 0;
  padding: 0 15px;
  opacity: 0;
  background-color: #fafafa;
  border-top: 1px solid #ccc;
  overflow: hidden;
  transition: max-height 0.3s ease, padding 0.3s ease, opacity 0.3s ease;
}

.jcard.is-open .jc-acc-content {
  max-height: 760px;
  padding: 15px;
  opacity: 1;
}

.jc-acc-inner {
  font-size: 12px;
}

.jc-acc-icon {
  display: flex;
  align-items: center;
  flex-shrink: 0;
  margin-left: 1px;
  transition: all 0.5s ease;
}

.jcard.is-open .jc-acc-icon {
  transform: rotate(180deg);
}

@media (hover: hover) and (pointer: fine) {
  .jcard:not(.is-open):hover {
    transform: translateY(-4px);
    z-index: 3;
  }

  .jcard:not(.is-open):hover .jc-acc-content {
    max-height: 78px;
    padding: 10px 15px 0;
    opacity: 1;
  }
}

@media (prefers-reduced-motion: reduce) {
  .jc-acc-content,
  .jc-acc-icon {
    transition: none;
  }
}

.jc-rail {
  position: absolute;
  left: 0;
  top: 0;
  bottom: 0;
  width: 4px;
  background: linear-gradient(180deg, #8cc6ff, #d6ebff);
  z-index: 1;
  pointer-events: none;
}

.jcard.best .jc-rail {
  background: linear-gradient(180deg, var(--yellow), var(--yellow-deep));
}

.jc-head {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.jc-badge {
  font-size: 10.5px;
  font-weight: 700;
  letter-spacing: 0.08em;
  padding: 2px 7px;
  border-radius: 6px;
  line-height: 1.5;
  flex-shrink: 0;
}

.jc-badge.label-recommended {
  color: #08203a;
  background: linear-gradient(120deg, var(--yellow), var(--yellow-deep));
}

.jc-badge.label-alternative {
  color: #2b5c8f;
  background: #e2f0ff;
  border: 1px solid #b7d8fb;
}

.jc-badge.label-fastest {
  color: #8a2046;
  background: #ffe3ee;
  border: 1px solid #ffb3d0;
}

.jc-badge.label-route,
.jc-badge:not(.label-recommended):not(.label-alternative):not(.label-fastest) {
  color: #33587a;
  background: #e8f2fb;
  border: 1px solid #c5ddf5;
}

.jc-title {
  font-size: 14.5px;
  font-weight: 700;
  color: #0b2239;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  flex: 1;
  min-width: 0;
}

.jc-conf {
  flex-shrink: 0;
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.06em;
  padding: 1px 5px;
  border-radius: 6px;
  color: #476b8c;
  border: 1px solid #b9d5ee;
  background: #f1f8ff;
}

.jc-conf.conf-L0 {
  color: #8a5a00;
  border-color: #f0cf85;
  background: #fff8e8;
}

.jc-time-row {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 10px;
  margin-top: 9px;
}

.jc-time {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
}

.t-start,
.t-end {
  font-size: 27px;
  font-weight: 600;
  line-height: 1;
  color: #0a2542;
  letter-spacing: 0.02em;
}

.t-end {
  color: #16558f;
}

.t-arrow {
  display: flex;
  align-items: center;
  gap: 0;
  padding: 0 1px;
  transform: translateY(1px);
}

.t-line {
  width: 18px;
  height: 1px;
  background: linear-gradient(90deg, rgba(46, 125, 201, 0.2), rgba(46, 125, 201, 0.75));
}

.t-unit {
  font-size: 10.5px;
  color: #7c94ad;
  letter-spacing: 0.06em;
  margin-left: 2px;
}

.jc-dur {
  display: flex;
  align-items: baseline;
  gap: 3px;
  padding-bottom: 1px;
}

.dur-num {
  font-size: 25px;
  font-weight: 600;
  color: #103f6f;
  line-height: 1;
}

.dur-unit {
  font-size: 11px;
  color: #5f7f9f;
}

.jc-status-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 7px;
  margin-top: 9px;
}

.jc-severity {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 3px 8px;
  border-radius: 6px;
  border: 1px solid transparent;
  flex-shrink: 0;
}

.jc-severity.tone-safe {
  color: #0b6b49;
  background: #e6f9f1;
  border-color: #b3e6d0;
}

.jc-severity.tone-tight {
  color: #8a5a00;
  background: #fff6e0;
  border-color: #f4d391;
}

.jc-severity.tone-late {
  color: #a3223c;
  background: #ffe9ee;
  border-color: #ffb8c6;
}

.jc-severity.tone-unknown {
  color: #4c6884;
  background: #eef5fc;
  border-color: #c8dcef;
}

.sev-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
}

.sev-label {
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.04em;
}

.sev-prob {
  font-size: 12px;
  font-weight: 700;
  opacity: 0.85;
}

.jc-ot-detail {
  font-size: 11.5px;
  color: #516e8b;
}

.jc-deadline {
  margin-left: auto;
  font-size: 11px;
  color: #5f7f9f;
  letter-spacing: 0.04em;
}

.jc-dash {
  height: 1px;
  margin: 0 0 9px;
  background-image: linear-gradient(90deg, #c7ddf2 55%, transparent 45%);
  background-size: 9px 1px;
}

.jc-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px 12px;
}

.meta-item {
  display: flex;
  align-items: center;
  gap: 4px;
}

.meta-text {
  font-size: 11.5px;
  color: #3f6182;
  white-space: nowrap;
}

.meta-cost .meta-text {
  color: #6b8299;
}

.jc-reason {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  margin-top: 9px;
  padding: 6px 8px;
  background: #f2f8ff;
  border-left: 2px solid #9cccf5;
  border-radius: 6px;
}

.reason-tag {
  font-size: 9.5px;
  font-weight: 700;
  color: #2a78bf;
  letter-spacing: 0.1em;
  line-height: 1.7;
  flex-shrink: 0;
}

.reason-text {
  font-size: 11.5px;
  line-height: 1.6;
  color: #3d5e7d;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.jc-weather {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-top: 7px;
  font-size: 11px;
  color: #7a5a13;
}

.weather-text {
  line-height: 1.5;
}

.jc-geo-note {
  display: flex;
  align-items: flex-start;
  gap: 5px;
  margin-top: 7px;
  padding: 5px 7px;
  background: #fff8e8;
  border-left: 2px solid #e7c06a;
  border-radius: 6px;
}

.jc-geo-text {
  font-size: 11px;
  line-height: 1.5;
  color: #7b5c1a;
}

.jc-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-top: 9px;
}

.jc-legs {
  font-size: 10.5px;
  color: #8aa1b8;
}

.jc-open {
  display: flex;
  align-items: center;
  gap: 2px;
  flex-shrink: 0;
}

.jc-open-text {
  font-size: 11px;
  font-weight: 600;
  color: #1f7ae0;
  line-height: 1.4;
}

.jc-open-text.dim {
  font-weight: 500;
  color: #8aa1b8;
}

@media (max-width: 640px) {
  .jc-acc-head {
    padding: 10px 11px 9px 14px;
  }
  .jcard.is-open .jc-acc-content {
    padding: 12px;
  }
  .jc-title {
    font-size: 13.5px;
  }
  .t-start,
  .t-end {
    font-size: 23px;
  }
  .dur-num {
    font-size: 21px;
  }
  .jc-deadline {
    margin-left: 0;
  }
}
</style>
