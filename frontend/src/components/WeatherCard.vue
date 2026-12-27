<template>
  <view class="weather-card lift">
    <view class="wc-grid"></view>
    <view class="wc-glow" :class="`glow-${glyph}`"></view>

    <view class="wc-top">
      <view class="wc-heading">
        <text class="wc-kicker mono">WEATHER // 通勤气象</text>
        <view class="wc-date-row">
          <text class="wc-date">{{ dateMD(report.date) }}</text>
          <text v-if="report.day_label" class="wc-day">{{ report.day_label }}</text>
          <text v-if="report.weekday_label" class="wc-weekday mono">{{ report.weekday_label }}</text>
        </view>
      </view>
      <view class="wc-glyph" :class="`cond-${glyph}`">
        <UiIcon :name="glyph" :size="44" color="#ffffff" />
      </view>
    </view>

    <view class="wc-main">
      <view class="wc-temp">
        <text class="wc-tmin mono">{{ tempText(report.temperature_min_c) }}</text>
        <text class="wc-sep">~</text>
        <text class="wc-tmax mono">{{ tempText(report.temperature_max_c) }}</text>
      </view>
      <view class="wc-cond">
        <text class="wc-cond-label">{{ report.label || weatherConditionName(report.condition) }}</text>
        <text v-if="feelsText" class="wc-feels">体感 {{ feelsText }}</text>
      </view>
    </view>

    <view class="wc-metrics">
      <view class="metric">
        <text class="m-label">降水概率</text>
        <view class="m-value-row">
          <text class="m-value mono">{{ report.precipitation_probability != null ? report.precipitation_probability : "--" }}</text>
          <text class="m-unit">%</text>
        </view>
      </view>
      <view class="metric">
        <text class="m-label">降水量</text>
        <view class="m-value-row">
          <text class="m-value mono">{{ report.precipitation_mm != null ? report.precipitation_mm : "--" }}</text>
          <text class="m-unit">mm</text>
        </view>
      </view>
      <view class="metric">
        <text class="m-label">风 / 级</text>
        <view class="m-value-row">
          <text class="m-value small">{{ windLabel }}</text>
          <text v-if="windSpeedText" class="m-unit">{{ windSpeedText }}</text>
        </view>
      </view>
      <view class="metric">
        <text class="m-label">湿度</text>
        <view class="m-value-row">
          <text class="m-value mono">{{ report.humidity != null ? report.humidity : "--" }}</text>
          <text class="m-unit">%</text>
        </view>
      </view>
      <view class="metric">
        <text class="m-label">紫外线</text>
        <view class="m-value-row">
          <text class="m-value mono">{{ report.uv_index != null ? report.uv_index : "--" }}</text>
        </view>
      </view>
      <view class="metric">
        <text class="m-label">空气质量</text>
        <view class="m-value-row">
          <text class="m-value mono">{{ report.aqi != null ? report.aqi : "--" }}</text>
          <text v-if="report.aqi_label" class="m-unit">{{ report.aqi_label }}</text>
        </view>
      </view>
    </view>

    <view v-if="report.periods && report.periods.length" class="wc-periods">
      <view v-for="p in report.periods" :key="p.key" class="period">
        <view class="p-head">
          <text class="p-name">{{ p.name }}</text>
          <text v-if="p.hours_label" class="p-hours mono">{{ p.hours_label }}</text>
          <UiIcon class="p-icon" :name="weatherGlyph(p.condition)" :size="17" color="#bfe9ff" />
        </view>
        <text class="p-cond">{{ p.label || weatherConditionName(p.condition) }}</text>
        <text class="p-temp mono">{{ tempRange(p.temperature_min_c, p.temperature_max_c) }}</text>
        <text v-if="p.precipitation_probability != null" class="p-rain">降水 {{ p.precipitation_probability }}%</text>
      </view>
    </view>

    <view class="wc-advice">
      <view class="advice-head">
        <UiIcon name="spark" :size="14" color="#ffd24a" />
        <text class="advice-title">通勤建议</text>
        <text class="advice-tag mono">LOCAL ADVICE</text>
      </view>
      <view v-for="(a, i) in advice" :key="i" class="advice-item">
        <view class="advice-dot"></view>
        <text class="advice-text">{{ a }}</text>
      </view>
    </view>

    <view class="wc-foot">
      <text class="wc-sun">日出 {{ report.sunrise || "--:--" }} · 日落 {{ report.sunset || "--:--" }}</text>
      <view class="wc-source">
        <text v-if="snapshot && snapshot.provided" class="wc-pill applied">规划已应用</text>
        <text class="wc-pill">{{ sourceLabel }}</text>
      </view>
    </view>
  </view>
</template>

<script setup lang="ts">
import { computed } from "vue";
import type { WeatherReport, WeatherSnapshot } from "../types/contract";
import { dateMD, tempText } from "../utils/format";
import { weatherAdvice, weatherConditionName, weatherGlyph } from "../utils/advice";
import UiIcon from "./UiIcon.vue";

const props = defineProps<{
  report: WeatherReport;
  snapshot?: WeatherSnapshot | null;
}>();

const glyph = computed(() => weatherGlyph(props.report.condition));

const feelsText = computed(() => {
  const r = props.report;
  const min = r.feels_like_min_c ?? r.feels_like_c;
  const max = r.feels_like_max_c ?? r.feels_like_c;
  if (min == null && max == null) return "";
  const a = tempText(min);
  const b = tempText(max);
  return a === b ? a : `${a} ~ ${b}`;
});

const windLabel = computed(() => {
  const r = props.report;
  const label = r.wind_direction_label || "";
  const level = r.wind_level != null ? ` ${r.wind_level}级` : "";
  const text = `${label}${level}`.trim();
  return text || "--";
});

const windSpeedText = computed(() => {
  const v = props.report.wind_speed_kmh;
  return v != null ? `${Math.round(v)}km/h` : "";
});

const advice = computed(() => weatherAdvice(props.report, props.snapshot));

const sourceLabel = computed(() => {
  const src = props.snapshot?.source || "open-meteo";
  if (!props.snapshot?.valid_at) return src;
  const m = String(props.snapshot.valid_at).match(/T(\d{2}:\d{2})/);
  return `${src} · ${m ? m[1] : ""}`;
});

function tempRange(min?: number, max?: number): string {
  if (min == null && max == null) return "--";
  if (min === max) return tempText(min);
  return `${tempText(min)} ~ ${tempText(max)}`;
}
</script>

<style scoped>
.weather-card {
  position: relative;
  overflow: hidden;
  padding: 18px 18px 14px;
  border-radius: 10px;
  color: #eaf8ff;
  background: linear-gradient(138deg, #071a30 0%, #0c2d50 46%, #0a3a68 78%, #062544 100%);
  border: 1px solid rgba(111, 227, 255, 0.42);
  box-shadow: 0 16px 38px rgba(4, 26, 52, 0.35), inset 0 1px 0 rgba(255, 255, 255, 0.08);
}

.weather-card::after {
  content: "";
  position: absolute;
  right: -36px;
  top: -36px;
  width: 120px;
  height: 120px;
  border: 1px solid rgba(111, 227, 255, 0.2);
  transform: rotate(45deg);
  pointer-events: none;
}

.wc-grid {
  position: absolute;
  inset: 0;
  background-image:
    linear-gradient(rgba(111, 227, 255, 0.055) 1px, transparent 1px),
    linear-gradient(90deg, rgba(111, 227, 255, 0.055) 1px, transparent 1px);
  background-size: 26px 26px;
  mask-image: linear-gradient(180deg, rgba(0, 0, 0, 0.85), rgba(0, 0, 0, 0.15) 70%, transparent);
  pointer-events: none;
}

.wc-glow {
  position: absolute;
  right: -10px;
  top: -26px;
  width: 190px;
  height: 190px;
  border-radius: 50%;
  background: radial-gradient(circle, rgba(63, 169, 255, 0.3), transparent 68%);
  pointer-events: none;
}

.wc-glow.glow-sun {
  background: radial-gradient(circle, rgba(255, 210, 74, 0.32), transparent 68%);
}

.wc-top,
.wc-main,
.wc-metrics,
.wc-periods,
.wc-advice,
.wc-foot {
  position: relative;
  z-index: 1;
}

.wc-top {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.wc-heading {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.wc-kicker {
  color: var(--cyan);
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.18em;
}

.wc-date-row {
  display: flex;
  align-items: baseline;
  gap: 8px;
  flex-wrap: wrap;
}

.wc-date {
  font-size: 21px;
  font-weight: 700;
  color: #ffffff;
  letter-spacing: 0.02em;
}

.wc-day {
  font-size: 12px;
  font-weight: 600;
  color: #0b2239;
  background: var(--yellow);
  padding: 2px 7px;
  border-radius: 6px;
  line-height: 1.4;
}

.wc-weekday {
  font-size: 13px;
  color: rgba(190, 225, 255, 0.72);
  letter-spacing: 0.08em;
}

.wc-glyph {
  width: 68px;
  height: 68px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  background: radial-gradient(circle at 32% 28%, rgba(111, 227, 255, 0.4), rgba(12, 45, 82, 0.85));
  border: 1px solid rgba(111, 227, 255, 0.45);
  box-shadow: 0 0 24px rgba(63, 169, 255, 0.28);
  flex-shrink: 0;
}

.wc-glyph.cond-sun {
  background: radial-gradient(circle at 32% 28%, rgba(255, 224, 130, 0.55), rgba(76, 62, 22, 0.55));
  border-color: rgba(255, 210, 74, 0.6);
}

.wc-glyph.cond-rain,
.wc-glyph.cond-thunder {
  background: radial-gradient(circle at 32% 28%, rgba(111, 227, 255, 0.45), rgba(16, 58, 104, 0.85));
}

.wc-glyph.cond-snow {
  background: radial-gradient(circle at 32% 28%, rgba(220, 244, 255, 0.5), rgba(34, 74, 112, 0.85));
}

.wc-main {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 12px;
  margin-top: 12px;
  padding-bottom: 14px;
  border-bottom: 1px solid rgba(111, 227, 255, 0.2);
}

.wc-temp {
  display: flex;
  align-items: baseline;
  gap: 6px;
  line-height: 1;
}

.wc-tmin {
  font-size: 44px;
  font-weight: 600;
  color: #ffffff;
  text-shadow: 0 0 22px rgba(111, 227, 255, 0.35);
}

.wc-sep {
  font-size: 24px;
  color: rgba(111, 227, 255, 0.55);
  font-family: var(--font-mono);
}

.wc-tmax {
  font-size: 44px;
  font-weight: 600;
  color: #ffe39a;
  text-shadow: 0 0 22px rgba(255, 210, 74, 0.28);
}

.wc-cond {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 5px;
}

.wc-cond-label {
  font-size: 18px;
  font-weight: 700;
  color: #ffffff;
  letter-spacing: 0.06em;
}

.wc-feels {
  font-size: 12px;
  color: rgba(191, 227, 255, 0.76);
}

.wc-metrics {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
  margin-top: 14px;
}

.metric {
  padding: 8px 9px 7px;
  border-radius: 10px;
  background: rgba(6, 26, 49, 0.55);
  border: 1px solid rgba(111, 227, 255, 0.16);
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}

.m-label {
  font-size: 10.5px;
  color: rgba(168, 208, 242, 0.72);
  letter-spacing: 0.04em;
  white-space: nowrap;
}

.m-value-row {
  display: flex;
  align-items: baseline;
  gap: 3px;
  min-width: 0;
}

.m-value {
  font-size: 20px;
  font-weight: 600;
  color: #f4fcff;
  line-height: 1.05;
}

.m-value.small {
  font-size: 12.5px;
  font-weight: 600;
  line-height: 1.35;
  white-space: nowrap;
}

.m-unit {
  font-size: 10px;
  color: rgba(168, 208, 242, 0.66);
  white-space: nowrap;
}

.wc-periods {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
  margin-top: 10px;
}

.period {
  padding: 10px 11px;
  border-radius: 10px;
  background: linear-gradient(150deg, rgba(13, 48, 84, 0.66), rgba(7, 28, 53, 0.55));
  border: 1px solid rgba(111, 227, 255, 0.18);
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.p-head {
  display: flex;
  align-items: center;
  gap: 4px;
  margin-bottom: 2px;
}

.p-name {
  font-size: 12px;
  font-weight: 700;
  color: #e9f8ff;
  white-space: nowrap;
  flex-shrink: 0;
}

.p-hours {
  font-size: 9px;
  color: rgba(168, 208, 242, 0.62);
  margin-right: auto;
  white-space: nowrap;
  flex-shrink: 0;
}

.p-icon {
  flex-shrink: 0;
}

.p-cond {
  font-size: 11.5px;
  color: rgba(191, 227, 255, 0.8);
}

.p-temp {
  font-size: 17px;
  font-weight: 600;
  color: #ffffff;
  line-height: 1.2;
}

.p-rain {
  font-size: 10.5px;
  color: #ffe39a;
}

.wc-advice {
  margin-top: 12px;
  padding: 11px 12px 10px;
  border-radius: 10px;
  background: rgba(255, 210, 74, 0.075);
  border-left: 2px solid var(--yellow);
}

.advice-head {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 6px;
}

.advice-title {
  font-size: 12px;
  font-weight: 700;
  color: #ffe39a;
  letter-spacing: 0.06em;
}

.advice-tag {
  margin-left: auto;
  font-size: 9.5px;
  letter-spacing: 0.12em;
  color: rgba(255, 210, 74, 0.6);
}

.advice-item {
  display: flex;
  align-items: flex-start;
  gap: 7px;
  padding: 2px 0;
}

.advice-dot {
  width: 5px;
  height: 5px;
  margin-top: 6px;
  background: var(--yellow);
  transform: rotate(45deg);
  flex-shrink: 0;
}

.advice-text {
  font-size: 12.5px;
  line-height: 1.6;
  color: rgba(228, 244, 255, 0.9);
}

.wc-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-top: 12px;
  flex-wrap: wrap;
}

.wc-sun {
  font-size: 10.5px;
  color: rgba(154, 196, 232, 0.62);
  letter-spacing: 0.02em;
}

.wc-source {
  display: flex;
  align-items: center;
  gap: 5px;
}

.wc-pill {
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.08em;
  padding: 2px 6px;
  border: 1px solid rgba(111, 227, 255, 0.3);
  border-radius: 6px;
  color: rgba(191, 227, 255, 0.8);
  white-space: nowrap;
}

.wc-pill.applied {
  color: #07182b;
  background: var(--cyan);
  border-color: var(--cyan);
  font-weight: 700;
}

@media (max-width: 640px) {
  .weather-card {
    padding: 14px 12px 12px;
  }
  .wc-date {
    font-size: 18px;
  }
  .wc-glyph {
    width: 54px;
    height: 54px;
  }
  .wc-tmin,
  .wc-tmax {
    font-size: 34px;
  }
  .wc-metrics {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
  .wc-periods {
    grid-template-columns: 1fr 1fr 1fr;
    gap: 6px;
  }
  .period {
    padding: 8px 8px;
  }
  .p-temp {
    font-size: 14px;
  }
  .p-hours {
    display: none;
  }
}
</style>
