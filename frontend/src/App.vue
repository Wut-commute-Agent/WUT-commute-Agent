<script setup lang="ts">
import { onLaunch, onShow, onHide } from "@dcloudio/uni-app";

onLaunch(() => {
  // 纯前端应用：启动时不需要额外初始化；数据源在首页 onLoad 中解析
});
onShow(() => {});
onHide(() => {});
</script>

<style>
:root {
  --ink: #07182b;
  --ink-2: #0b2746;
  --ink-3: #123a63;
  --blue: #1f7ae0;
  --blue-bright: #3fa9ff;
  --cyan: #6fe3ff;
  --paper: #f2f8ff;
  --paper-2: #e6f1ff;
  --hairline: rgba(63, 169, 255, 0.22);
  --line-strong: rgba(111, 227, 255, 0.45);
  --yellow: #ffd24a;
  --yellow-deep: #ffb020;
  --pink: #ff4d8d;
  --green: #16c784;
  --red: #ff4d6d;
  --amber: #ffb020;
  --text: #0b2239;
  --text-soft: #4c6884;
  --text-faint: #7c94ad;
  --font-mono: "Rajdhani", "DIN Alternate", "Bahnschrift", "Segoe UI", sans-serif;
  --font-sans: "Noto Sans SC", "Source Han Sans SC", "PingFang SC", "Microsoft YaHei", "Segoe UI", sans-serif;
  --shadow-panel: 0 24px 60px rgba(2, 18, 38, 0.34);
}

html,
body,
#app,
uni-app,
uni-page,
uni-page-wrapper,
uni-page-body {
  height: 100%;
}

body,
page {
  margin: 0;
  padding: 0;
  background: #dbe9f6;
  color: var(--text);
  font-family: var(--font-sans);
  -webkit-font-smoothing: antialiased;
  -moz-osx-font-smoothing: grayscale;
  overflow: hidden;
}

page {
  height: 100%;
  overflow: hidden;
}

view,
text,
input,
image,
scroll-view {
  box-sizing: border-box;
}

image {
  display: block;
}

.uni-input-placeholder,
.input-ph {
  color: #7f9ab4 !important;
  font-size: 13.5px;
}

/* 统一细滚动条 */
.wut-scroll::-webkit-scrollbar {
  width: 8px;
  height: 8px;
}

.wut-scroll::-webkit-scrollbar-track {
  background: transparent;
}

.wut-scroll::-webkit-scrollbar-thumb {
  background: rgba(63, 169, 255, 0.24);
  border-radius: 8px;
  border: 2px solid transparent;
  background-clip: content-box;
}

.wut-scroll::-webkit-scrollbar-thumb:hover {
  background: rgba(63, 169, 255, 0.46);
  background-clip: content-box;
  border: 2px solid transparent;
}

.wut-scroll {
  scrollbar-width: thin;
  scrollbar-color: rgba(63, 169, 255, 0.35) transparent;
}

.mono {
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
  letter-spacing: 0.02em;
}

/* 悬停放大（聊天气泡、信息卡片、图五类指标/时间线框） */
.lift {
  position: relative;
  transition: transform 0.17s cubic-bezier(0.2, 0.7, 0.3, 1), box-shadow 0.17s ease;
  will-change: transform;
}

@media (hover: hover) and (pointer: fine) {
  .lift:hover {
    transform: scale(1.05);
    z-index: 3;
  }
}

@media (prefers-reduced-motion: reduce) {
  .lift {
    transition: none;
  }

  .lift:hover {
    transform: none;
  }
}
</style>
