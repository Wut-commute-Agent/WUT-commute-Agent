<template>
  <view class="hud">
    <image class="emblem-watermark" :src="emblemUrl" mode="aspectFit" />
    <view class="hud-left">
      <view class="brand">
        <view class="brand-top">
          <text class="brand-code mono">WUT // CAMPUS TRANSIT</text>
          <text class="brand-mark mono">v0.3</text>
        </view>
        <text class="brand-sub">武汉理工大学 · 通勤智能体</text>
      </view>
      <view class="hud-divider"></view>
      <view class="link-pill" :class="`is-${linkStatus}`">
        <view class="link-dot"></view>
        <text class="link-text status-long">{{ longText }}</text>
        <text class="link-text status-short">{{ shortText }}</text>
      </view>
      <text class="hud-campus mono">JH · NH · MFS</text>
    </view>

    <view class="hud-right">
      <view class="clock-wrap">
        <text class="clock mono">{{ clock }}</text>
        <text class="date mono">{{ date }}</text>
      </view>
      <view class="data-btn" hover-class="data-btn-hover" @click="emit('open-data')">
        <UiIcon name="data" :size="15" />
        <text class="data-btn-text">数据说明</text>
      </view>
    </view>

    <view class="hud-accent">
      <view class="accent-block yellow"></view>
      <view class="accent-block cyan"></view>
      <view class="accent-block thin"></view>
    </view>
    <view class="hud-left-accent"></view>
  </view>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from "vue";
import UiIcon from "./UiIcon.vue";
import { clockHMS, dateLine } from "../utils/format";
import { withBase } from "../api/config";

const props = defineProps<{
  linkStatus: "mock" | "online" | "offline" | "checking";
}>();

const emit = defineEmits<{
  (e: "open-data"): void;
}>();

const emblemUrl = withBase("/static/whut-emblem-clear.png");
const clock = ref("00:00:00");
const date = ref("----.--.-- / ---");
let timer: any = null;

function tick() {
  const now = new Date();
  clock.value = clockHMS(now);
  date.value = dateLine(now);
}

onMounted(() => {
  tick();
  timer = setInterval(tick, 1000);
});

onUnmounted(() => {
  if (timer) clearInterval(timer);
  timer = null;
});

const longText = computed(() => {
  switch (props.linkStatus) {
    case "mock":
      return "OFFLINE MOCK";
    case "online":
      return "AGENT LINK · ONLINE";
    case "offline":
      return "AGENT LINK · OFFLINE";
    default:
      return "AGENT LINK · CHECKING";
  }
});

const shortText = computed(() => {
  switch (props.linkStatus) {
    case "mock":
      return "MOCK";
    case "online":
      return "LIVE";
    case "offline":
      return "OFFLINE";
    default:
      return "LINK…";
  }
});
</script>

<style scoped>
.hud {
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  z-index: 1200;
  height: 66px;
  padding: 0 22px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  background: linear-gradient(100deg, rgba(5, 20, 38, 0.97) 0%, rgba(8, 33, 60, 0.97) 52%, rgba(9, 42, 78, 0.96) 100%);
  border-bottom: 1px solid rgba(111, 227, 255, 0.34);
  box-shadow: 0 10px 34px rgba(2, 14, 30, 0.4);
  overflow: hidden;
}

.hud::before {
  content: "";
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  height: 1px;
  background: linear-gradient(90deg, rgba(255, 210, 74, 0) 0%, rgba(255, 210, 74, 0.75) 18%, rgba(111, 227, 255, 0.6) 62%, rgba(111, 227, 255, 0) 100%);
  pointer-events: none;
}

.emblem-watermark {
  position: absolute;
  left: -6px;
  top: -34px;
  width: 128px;
  height: 128px;
  opacity: 0.15;
  pointer-events: none;
  z-index: 0;
  -webkit-mask-image: radial-gradient(circle at 50% 50%, #000 38%, transparent 74%);
  mask-image: radial-gradient(circle at 50% 50%, #000 38%, transparent 74%);
}

.hud-left {
  position: relative;
  z-index: 1;
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}

.brand {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.brand-top {
  display: flex;
  align-items: baseline;
  gap: 8px;
}

.brand-code {
  color: #e9f7ff;
  font-size: 18px;
  font-weight: 700;
  letter-spacing: 0.14em;
  line-height: 1;
  white-space: nowrap;
}

.brand-mark {
  color: var(--yellow);
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.08em;
  border: 1px solid rgba(255, 210, 74, 0.55);
  padding: 1px 4px;
  border-radius: 6px;
  line-height: 1.2;
}

.brand-sub {
  color: rgba(203, 231, 255, 0.78);
  font-size: 11.5px;
  letter-spacing: 0.18em;
  white-space: nowrap;
}

.hud-divider {
  width: 1px;
  height: 28px;
  background: linear-gradient(180deg, transparent, rgba(111, 227, 255, 0.5), transparent);
}

.link-pill {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 5px 10px;
  border-radius: 6px;
  border: 1px solid rgba(111, 227, 255, 0.28);
  background: rgba(8, 34, 62, 0.72);
  transform: skewX(-8deg);
}

.link-pill > * {
  transform: skewX(8deg);
}

.link-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--cyan);
  box-shadow: 0 0 8px currentColor;
}

.link-text {
  font-family: var(--font-mono);
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.12em;
  color: #dff4ff;
  white-space: nowrap;
}

.link-pill.is-mock {
  border-color: rgba(255, 77, 109, 0.6);
}

.link-pill.is-mock .link-dot {
  background: var(--red);
  box-shadow: 0 0 8px rgba(255, 77, 109, 0.8);
}

.link-pill.is-mock .link-text {
  color: #ffd9e0;
}

.link-pill.is-online {
  border-color: rgba(22, 199, 132, 0.55);
}

.link-pill.is-online .link-dot {
  background: var(--green);
  box-shadow: 0 0 8px rgba(22, 199, 132, 0.8);
}

.link-pill.is-offline {
  border-color: rgba(255, 77, 109, 0.6);
}

.link-pill.is-offline .link-dot {
  background: var(--red);
  box-shadow: 0 0 8px rgba(255, 77, 109, 0.8);
}

.link-pill.is-checking .link-dot {
  background: var(--amber);
  animation: blink 1s infinite steps(2, start);
}

@keyframes blink {
  to {
    opacity: 0.25;
  }
}

.status-short {
  display: none;
}

.hud-campus {
  color: rgba(160, 200, 236, 0.5);
  font-size: 11px;
  letter-spacing: 0.16em;
}

.hud-right {
  display: flex;
  align-items: center;
  gap: 18px;
  flex-shrink: 0;
}

.clock-wrap {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  line-height: 1;
  gap: 3px;
}

.clock {
  color: #f0fbff;
  font-size: 24px;
  font-weight: 600;
  letter-spacing: 0.08em;
  text-shadow: 0 0 14px rgba(111, 227, 255, 0.45);
}

.date {
  color: rgba(154, 200, 238, 0.62);
  font-size: 10.5px;
  letter-spacing: 0.12em;
}

.data-btn {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 8px 14px;
  color: #e5f7ff;
  font-size: 13px;
  font-weight: 600;
  letter-spacing: 0.08em;
  border: 1px solid rgba(111, 227, 255, 0.45);
  border-radius: 8px;
  background: linear-gradient(120deg, rgba(31, 122, 224, 0.35), rgba(9, 40, 74, 0.6));
  cursor: pointer;
  transition: background 0.15s ease, color 0.15s ease;
}

.data-btn:hover,
.data-btn-hover {
  background: linear-gradient(120deg, rgba(63, 169, 255, 0.62), rgba(14, 55, 96, 0.8));
  color: #fff;
}

.data-btn-text {
  font-family: var(--font-sans);
}

.hud-accent {
  position: absolute;
  right: 22px;
  bottom: 0;
  display: flex;
  gap: 3px;
  align-items: flex-end;
  pointer-events: none;
}

.accent-block {
  height: 3px;
}

.accent-block.yellow {
  width: 64px;
  background: var(--yellow);
}

.accent-block.cyan {
  width: 18px;
  background: var(--cyan);
}

.accent-block.thin {
  width: 5px;
  background: #ffffff;
}

.hud-left-accent {
  position: absolute;
  left: 0;
  bottom: 0;
  width: 96px;
  height: 3px;
  background: linear-gradient(90deg, var(--blue-bright), rgba(63, 169, 255, 0));
  pointer-events: none;
}

@media (max-width: 960px) {
  .hud {
    height: 58px;
    padding: 0 12px;
  }
  .emblem-watermark {
    width: 106px;
    height: 106px;
    top: -26px;
  }
  .brand-code {
    font-size: 15px;
    letter-spacing: 0.1em;
  }
  .brand-sub {
    display: none;
  }
  .hud-divider,
  .hud-campus {
    display: none;
  }
  .status-long {
    display: none;
  }
  .status-short {
    display: inline;
  }
  .link-pill {
    padding: 4px 8px;
  }
  .clock-wrap {
    display: none;
  }
  .hud-right {
    gap: 8px;
  }
  .data-btn {
    padding: 7px 10px;
    font-size: 12px;
    gap: 5px;
  }
  .data-btn-text {
    display: none;
  }
  .hud-accent {
    right: 12px;
  }
  .accent-block.yellow {
    width: 40px;
  }
  .hud-left-accent {
    width: 60px;
  }
}

@media (max-width: 560px) {
  .brand-mark,
  .link-pill {
    display: none;
  }
  .brand-code {
    font-size: 13.5px;
    letter-spacing: 0.06em;
  }
}
</style>
