<template>
  <view class="ui-icon" :style="{ width: `${size}px`, height: `${size}px`, color }" v-html="svg"></view>
</template>

<script setup lang="ts">
import { computed } from "vue";

const props = withDefaults(
  defineProps<{
    name: string;
    size?: number;
    color?: string;
  }>(),
  { size: 16, color: "currentColor" }
);

const A = 'fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"';

const ICONS: Record<string, string> = {
  walk: '<circle cx="13" cy="4" r="1.6" fill="currentColor"/><path d="M9.5 21l1.6-6.2-3.1-2.4 1.2-5.3 4.1 1.4 2 3.4 2.8 1.2M13.2 13.6l2.4 2.6L18 21M7.3 14.5l-2 4.5" ' + A + "/>",
  bus:
    '<rect x="4" y="3.5" width="16" height="13.5" rx="2.2" ' +
    A +
    '/><path d="M4 10.5h16M8 3.5v3M16 3.5v3M7 17l-1.6 3M17 17l1.6 3" ' +
    A +
    '/><circle cx="7.4" cy="14.3" r="1.1" fill="currentColor"/><circle cx="16.6" cy="14.3" r="1.1" fill="currentColor"/>',
  clock: '<circle cx="12" cy="12" r="8.5" ' + A + '/><path d="M12 7.4V12l3.2 2" ' + A + "/>",
  pin:
    '<path d="M12 21s6.5-5.6 6.5-10.4A6.5 6.5 0 0 0 5.5 10.6C5.5 15.4 12 21 12 21Z" ' +
    A +
    '/><circle cx="12" cy="10.6" r="2.3" ' +
    A +
    "/>",
  route:
    '<circle cx="6" cy="6" r="2.2" ' +
    A +
    '/><circle cx="18" cy="18" r="2.2" ' +
    A +
    '/><path d="M8 6h6.5a3 3 0 0 1 3 3v2M16 18H9.5a3 3 0 0 1-3-3v-2" ' +
    A +
    "/>",
  swap: '<path d="M4 8h13M13 4l4 4-4 4M20 16H7M11 12l-4 4 4 4" ' + A + "/>",
  data:
    '<circle cx="12" cy="12" r="8.6" ' +
    A +
    '/><path d="M12 10.8v5.4" ' +
    A +
    '/><circle cx="12" cy="7.8" r="1" fill="currentColor"/>',
  close: '<path d="M6 6l12 12M18 6L6 18" ' + A + "/>",
  send: '<path d="M4 11.6L20 4l-6.8 16-2.6-6.4L4 11.6Z" ' + A + "/>",
  plus: '<path d="M12 5v14M5 12h14" ' + A + "/>",
  minus: '<path d="M5 12h14" ' + A + "/>",
  fit: '<path d="M4 9V5.5A1.5 1.5 0 0 1 5.5 4H9M15 4h3.5A1.5 1.5 0 0 1 20 5.5V9M20 15v3.5a1.5 1.5 0 0 1-1.5 1.5H15M9 20H5.5A1.5 1.5 0 0 1 4 18.5V15" ' + A + "/>",
  layers:
    '<path d="M12 3.6l8.4 4.3L12 12.2 3.6 7.9 12 3.6Z" ' +
    A +
    '/><path d="M3.8 12.2l8.2 4.2 8.2-4.2M3.8 16.2l8.2 4.2 8.2-4.2" ' +
    A +
    "/>",
  chevronDown: '<path d="M6 9l6 6 6-6" ' + A + "/>",
  chevronLeft: '<path d="M15 6l-6 6 6 6" ' + A + "/>",
  chevronRight: '<path d="M9 6l6 6-6 6" ' + A + "/>",
  arrowRight: '<path d="M5 12h14M13 6l6 6-6 6" ' + A + "/>",
  warning:
    '<path d="M12 4.2l8.4 14.6H3.6L12 4.2Z" ' +
    A +
    '/><path d="M12 10v4" ' +
    A +
    '/><circle cx="12" cy="16.3" r="0.9" fill="currentColor"/>',
  info: '<circle cx="12" cy="12" r="8.6" ' + A + '/><path d="M12 11v5" ' + A + '/><circle cx="12" cy="7.7" r="1" fill="currentColor"/>',
  check: '<path d="M5 12.6l4.4 4.4L19 7.4" ' + A + "/>",
  sun:
    '<circle cx="12" cy="12" r="4" ' +
    A +
    '/><path d="M12 2.8v2.3M12 18.9v2.3M2.8 12h2.3M18.9 12h2.3M5.5 5.5l1.6 1.6M16.9 16.9l1.6 1.6M18.5 5.5l-1.6 1.6M7.1 16.9l-1.6 1.6" ' +
    A +
    "/>",
  cloud: '<path d="M7.2 18.5h10.1a3.6 3.6 0 0 0 .6-7.15 5.5 5.5 0 0 0-10.6-1.1 4.15 4.15 0 0 0-.1 8.25Z" ' + A + "/>",
  overcast:
    '<path d="M6.8 18.7h9.6a3.3 3.3 0 0 0 .5-6.55A5 5 0 0 0 7.1 11a3.85 3.85 0 0 0-.3 7.7Z" ' +
    A +
    '/><path d="M15.5 6.2a4.5 4.5 0 0 1 3.6 4.3" ' +
    A +
    "/>",
  rain:
    '<path d="M7 14.6h10a3.4 3.4 0 0 0 .5-6.75A5.1 5.1 0 0 0 7.4 6.9 3.9 3.9 0 0 0 7 14.6Z" ' +
    A +
    '/><path d="M8.4 17.5l-1 2.6M12.2 17.5l-1 2.6M16 17.5l-1 2.6" ' +
    A +
    "/>",
  snow:
    '<path d="M7 14.2h10a3.4 3.4 0 0 0 .5-6.75A5.1 5.1 0 0 0 7.4 6.5 3.9 3.9 0 0 0 7 14.2Z" ' +
    A +
    '/><path d="M8.4 17.2v2.6M7.1 18.5h2.6M15.6 17.2v2.6M14.3 18.5h2.6" ' +
    A +
    "/>",
  thunder:
    '<path d="M7 14.6h10a3.4 3.4 0 0 0 .5-6.75A5.1 5.1 0 0 0 7.4 6.9 3.9 3.9 0 0 0 7 14.6Z" ' +
    A +
    '/><path d="M12.6 15.4l-2 3.4h2.6l-1.8 2.9" ' +
    A +
    "/>",
  fog:
    '<path d="M5 9.4h14M4 13h16M6 16.6h12M8 20h8" ' +
    A +
    '/><path d="M8.6 5.8h8" ' +
    A +
    "/>",
  wind: '<path d="M3.5 8.5h10a2.6 2.6 0 1 0-2.3-3.8M3.5 12.5h15.5a2.6 2.6 0 1 1-2.3 3.8M3.5 16.5h8.5" ' + A + "/>",
  spark:
    '<path d="M12 3l1.5 5.2L19 9.7l-5.5 1.5L12 16.7l-1.5-5.5L5 9.7l5.5-1.5L12 3Z" ' +
    A +
    '/><path d="M18.4 15.6l.7 2.1 2.1.7-2.1.7-.7 2.1-.7-2.1-2.1-.7 2.1-.7.7-2.1Z" ' +
    A +
    "/>",
};

const svg = computed(() => {
  const inner = ICONS[props.name] || ICONS.info;
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="${props.size}" height="${props.size}" aria-hidden="true">${inner}</svg>`;
});
</script>

<style scoped>
.ui-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  line-height: 0;
}
.ui-icon :deep(svg) {
  display: block;
  width: 100%;
  height: 100%;
}
</style>
