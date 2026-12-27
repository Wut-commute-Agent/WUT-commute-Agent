<template>
  <!--
    From Uiverse.io by satyamchaudharydev - https://uiverse.io/satyamchaudharydev/modern-sheep-10
    MIT License, Copyright (c) satyamchaudharydev (satyam)
  -->
  <view class="ca-wrap" :class="direction === 'left' ? 'ca-left' : 'ca-right'" aria-hidden="true">
    <view class="ca-arrow">
      <view class="ca-line"></view>
      <view class="ca-head"></view>
    </view>
  </view>
</template>

<script setup lang="ts">
withDefaults(defineProps<{ direction?: "left" | "right" }>(), { direction: "right" });
</script>

<style>
/* From Uiverse.io by satyamchaudharydev - https://uiverse.io/satyamchaudharydev/modern-sheep-10
   MIT License, Copyright (c) satyamchaudharydev (satyam) */
.ca-wrap {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 18px;
  height: 18px;
  pointer-events: none;
}

.ca-arrow {
  --ca-dx: 0px;
  position: relative;
  width: 14px;
  height: 14px;
  transform: translateX(var(--ca-dx));
  transition: transform 0.2s ease;
}

.ca-left .ca-arrow {
  transform: scaleX(-1) translateX(var(--ca-dx));
}

.ca-line {
  position: absolute;
  left: 0;
  top: 50%;
  width: 9px;
  height: 2px;
  margin-top: -1px;
  border-radius: 1px;
  background: #12375c;
  transform-origin: left center;
  transform: scaleX(0);
  opacity: 0;
  transition: transform 0.2s ease, opacity 0.2s ease;
}

.ca-head {
  position: absolute;
  box-sizing: border-box;
  right: 2px;
  top: 50%;
  width: 6px;
  height: 6px;
  border: solid #12375c;
  border-width: 0 1.8px 1.8px 0;
  transform: translateY(-50%) rotate(-45deg);
}

.collapse-btn:hover .ca-arrow,
.collapse-btn:focus-visible .ca-arrow,
.d-collapse:hover .ca-arrow,
.d-collapse:focus-visible .ca-arrow {
  --ca-dx: 3px;
}

.collapse-btn:hover .ca-line,
.collapse-btn:focus-visible .ca-line,
.d-collapse:hover .ca-line,
.d-collapse:focus-visible .ca-line {
  transform: scaleX(1);
  opacity: 1;
}

.collapse-btn:focus-visible,
.d-collapse:focus-visible {
  outline: 2px solid #2e7dc9;
  outline-offset: 2px;
}

@media (prefers-reduced-motion: reduce) {
  .ca-arrow,
  .ca-line {
    transition-duration: 0.01ms;
  }
}
</style>
