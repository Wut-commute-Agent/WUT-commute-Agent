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
  width: 16px;
  height: 16px;
  transform: translateX(var(--ca-dx));
  transition: transform 0.2s ease;
}

.ca-left .ca-arrow {
  transform: scaleX(-1) translateX(var(--ca-dx));
}

/* 箭杆与箭头描边等粗（1px），箭头头部默认居于方格正中央 */
.ca-line {
  position: absolute;
  left: 50%;
  top: 50%;
  width: 7px;
  height: 1px;
  margin-left: -9px;
  margin-top: -0.5px;
  border-radius: 999px;
  background: #12375c;
  transform-origin: left center;
  transform: scaleX(0);
  opacity: 0;
  transition: transform 0.2s ease, opacity 0.2s ease, background-color 0.2s ease;
}

.ca-head {
  position: absolute;
  left: 50%;
  top: 50%;
  box-sizing: border-box;
  width: 6px;
  height: 6px;
  border: solid #12375c;
  border-width: 0 1px 1px 0;
  transform: translate(-50%, -50%) rotate(-45deg);
  transition: border-color 0.2s ease;
}

/* 来自 modern-sheep-10 的 hover-color:#111：悬停/聚焦时按钮底色渐变为黑，箭头同步过渡为白 */
@media (hover: hover) and (pointer: fine) {
  .collapse-btn:hover .ca-arrow,
  .d-close.d-collapse:hover .ca-arrow {
    --ca-dx: 3px;
  }

  .collapse-btn:hover .ca-line,
  .d-close.d-collapse:hover .ca-line {
    transform: scaleX(1);
    opacity: 1;
    background-color: #ffffff;
  }

  .collapse-btn:hover .ca-head,
  .d-close.d-collapse:hover .ca-head {
    border-color: #ffffff;
  }
}

.collapse-btn:focus-visible .ca-arrow,
.d-close.d-collapse:focus-visible .ca-arrow {
  --ca-dx: 3px;
}

.collapse-btn:focus-visible .ca-line,
.d-close.d-collapse:focus-visible .ca-line {
  transform: scaleX(1);
  opacity: 1;
  background-color: #ffffff;
}

.collapse-btn:focus-visible .ca-head,
.d-close.d-collapse:focus-visible .ca-head {
  border-color: #ffffff;
}

@media (prefers-reduced-motion: reduce) {
  .ca-arrow,
  .ca-line,
  .ca-head {
    transition-duration: 0.01ms;
  }
}
</style>
