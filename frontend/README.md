# WUT 通勤智能体 · 前端（H5）

> 一个基于 **uni-app（Vue 3 + TypeScript）** 的三校区通勤交互前端：地图即首页，提问 → 结构化渲染路线/天气/反问/错误，桌面端左右面板，手机端底部抽屉。默认离线 **MOCK** 模式即可演示，也可切换到本地 **AGENT**（Python FastAPI）联调。

![桌面端：提问后的路线与地图联动](screenshots/desktop-02-route.png)

## 做了什么

- **地图主界面**：Leaflet 离线渲染校园 GeoJSON（校区/功能区、道路、建筑、地点清单、官方建筑热点），无高德/百度 key、无在线瓦片；支持缩放、定位回全图、图层开关。路线按 `legs` 逐段绘制：步行段与校园巴士乘车段优先使用 `legs[].geometry` 折线；巴士段缺少几何时用浅蓝直线虚线连接起终点（示意），保证整条线路不中断；站点/起终点打点。
- **对话与结构化渲染**：只消费接口返回值，不重排候选、不重算时间、不伪造数据。
  - `route / late`：展示候选中所有 `journeys`（`best_journey_id` 标推荐；`late` 场景回退展示 `fastest_partial` 并明确提示“不代表能准时到达”）。
  - 准时卡：`on_time.level`、`probability`、`deadline`、`latest_depart_at`（`probability=null` 时显示 `unknown`，不冒充 safe）。
  - 行程卡：出发/到达、总时长、步行/候车/乘车、换乘与费用（`cost_cny=null` → “未计”）、推荐理由 `score.reasons`、`weather_adjustment`。
  - 行程详情：分段时间线、分步导航 `legs[].steps`、途经节点 `path.waypoints`、道路名、评分拆解、assumptions / unverified_conditions。
  - 天气卡：天气报告 `weather_report` + 快照 `weather`，三时段、降水/风/湿度/紫外线/AQI、本地通勤建议（明确标注 LOCAL ADVICE）。
  - 反问卡：`need_clarification` 的缺失槽位、歧义候选（博学楼/图书馆等）一键补全；来源与目的地候选名从本地 POI 快照按固定节点 ID 读取（缺节点/标签时直接不显示，不写死地点名称）；时间已过提示。反问阶段不重复展示通用回复气泡，补充说明以一行文字显示。
  - 错误卡：`error.code`（`BAD_REQUEST` / `NO_EDGE` / `DEADLINE_INFEASIBLE` / `PLANNER_ERROR`）与阶段错误。
- **数据说明页**：显示当前响应 stage/status/schema、`data_freshness`、`request_echo`、warnings、当前选中方案边界、天气快照、字段读法、地图坐标说明与 Mock 规则。
- **数据源切换**：`MOCK`（静态样例，不联网）↔ `AGENT`（`/health` 探活、`POST /chat`）。Agent 不可达时给出可重试/切回 MOCK 的错误提示。
- **响应式**：≥1024px 桌面三栏（左详情、中地图、右对话）；<1024px 手机为地图 + 底部对话抽屉 + 全屏详情浮层，桌面/手机截图见下。
- **面板收放**：桌面端左右面板标题栏各有缩回按钮，点击后平滑滑出并保留边缘把柄（`ROUTE` / `CHAT`），再点恢复；地图同步重新适配可见区域。

## 快速开始

```powershell
cd frontend
npm.cmd install
npm.cmd run dev:h5
# 打开 http://127.0.0.1:5173/
```

> Windows PowerShell 若禁止执行 `npm.ps1`，用 `npm.cmd`；Node 建议 18+（开发时用本机 Node 22 / npm）。
> `npm run dev:h5` 默认绑定 `127.0.0.1:5173`（见 `vite.config.ts`）。
> 手机/局域网访问：运行 `npm.cmd run dev:h5 -- --host 0.0.0.0`，再在手机浏览器打开 `http://<电脑当前局域网 IP>:5173/`（当前 Wi-Fi 地址为 `http://10.77.144.130:5173/`；IP 会随网络变化，以 `ipconfig` 显示为准）。

### 联调 AGENT 模式

```powershell
# 仓库根目录启动 agent（默认 127.0.0.1:8000）
pip install -r agent/requirements.txt
uvicorn agent.web_service:app --port 8000
```

前端开发服务器已配置代理：`/agent/*` → `http://127.0.0.1:8000/*`，本地开发不需要跨域。线上静态站点（GitHub Pages 无代理）通过 `VITE_AGENT_API=https://<render-service>.onrender.com` 直连后端，跨域由 `deploy/agent_server.py` 的 CORS 包装层处理（`AGENT_CORS_ORIGINS`，默认 `*`）；`agent.web_service` 本身未改。

- 页面右上角切换 **AGENT**；
- 或 URL 带参数：`http://127.0.0.1:5173/?source=agent&api=/agent`；
- 可带 `?q=从爱特楼到博学主楼，晚上7点前到` 自动发起一次提问；
- 切换后地址模式会写入 localStorage（`wut.mode`、`wut.api`）；`api` 可设为同源/跨域完整地址（跨域时需目标端允许 CORS）。
- 生产构建（`frontend/dist/build/h5/`）没有 dev 代理：请把 `/agent` 反向代理到 agent，或用 `?api=https://…` / localStorage 指定可访问的 base；也可在构建时设置 `VITE_AGENT_API`（完整后端地址）与 `VITE_DEFAULT_SOURCE=agent`。

**接口约定**（前端实际调用）：`GET /health`、`POST /chat` `{ "text": "...", "use_weather": true }`；类型与 `contract/v0.2` 对齐（`journeys` / `journey_id` / `on_time` / `legs[].steps` 等）。`POST /plan` 的封装也保留在 `src/api/http.ts` / `service.ts`，当前 UI 只走 `/chat`（由 agent 统一做 NLU + 规划 + 渲染）。

### 部署到公网（GitHub Pages + Render）

- 前端静态站点由 `.github/workflows/deploy-pages.yml` 构建并发布到 GitHub Pages；需要仓库管理员在 Settings → Pages 把 Source 设为 **GitHub Actions**。
- 构建变量在仓库 Actions Variables 中配置：`VITE_AGENT_API=https://<render-service>.onrender.com`、`VITE_DEFAULT_SOURCE=agent`（不设置则默认 MOCK）；本地构建可参考 `frontend/.env.example`。
- 后端由仓库根目录 `render.yaml` + `deploy/Dockerfile` 部署到 Render（Docker 镜像内同时构建 C++ 规划器）；`deploy/agent_server.py` 只加 CORS 与 HOST/PORT 适配，不修改 `agent/**`。
- 完整步骤、权限要求、临时 `gh-pages` 预览与验证清单见 [deploy/README.md](../deploy/README.md)。

## 模式与样例

### MOCK（默认，离线）

- 所有回复来自 `src/static/mock/chat/*.json`，规划样例来自 `src/static/mock/plan/resp-01..05.json`；固定样例时间 **2026-12-20 07:00（北京时间）**，不发起网络请求。
- 规则匹配（`src/api/mock.ts`）：
  - 天气：`今天/现在/下雨/带伞/空气质量` 等 → `weather-today.json`；`明天` → `weather-tomorrow.json`；
  - 规划：爱特楼 → 博学主楼按“雨天/少走路/默认”匹配 `resp-02/05/01`；爱特楼 → 学海楼 → `resp-03`；爱特楼 → 马房山图书馆 → `resp-04`（16:05 前到达会晚，展示 `late` + `fastest_partial`）；其余路由请求回退 `resp-01`；
  - 反问：`博学楼` / `图书馆` 命中歧义；缺地点/时间；
  - 支持“明天早上八点前到”等时间样例与“从爱特楼到学海楼怎么走”。
- Mock 自身不做真实计算，只用于演示交互、字段渲染与数据边界；样例注记由 payload 的 `mock_note` 携带。

### AGENT（本地联调）

- 请求路径：`GET {api}/health`、`POST {api}/chat`；`/agent` 在开发时被 Vite 代理剥离前缀。
- Agent 未启动/代理不可达：前端按当前 `apiBase` 显示“无法连接 {apiBase} · 请检查接口配置或服务状态”，错误卡给出 `{apiBase}/health` 排障提示（仅开发构建附带本地 Agent/代理提示），并可“重试”或“切到 MOCK 重试”。
- Agent 返回的 `stage`：`ok` / `late` / `no_route` / `invalid_request` / `need_clarification` / `weather_ok` / `weather_error` / `weather_disabled` / `error` 均有对应渲染；`weather_report`、`clarify`、`error`、`fastest_partial` 按 contract v0.2 读取。

## 目录结构

```text
frontend/
├─ index.html
├─ vite.config.ts            # uni 插件；H5 开发代理 /agent → :8000
├─ src/
│  ├─ pages/index/index.vue  # 单页应用：地图 + HUD + 对话/详情/数据说明编排
│  ├─ components/
│  │  ├─ MapCanvas.vue       # Leaflet 离线地图、GeoJSON 图层、路线/点绘制
│  │  ├─ HudHeader.vue       # 顶部 HUD（校徽、版本、数据源、时钟、数据说明）
│  │  ├─ JourneyCard.vue     # 候选路线卡
│  │  ├─ JourneyDetail.vue   # 行程详情（时间线/分步/评分/边界）
│  │  ├─ WeatherCard.vue     # 通勤气象卡
│  │  ├─ ClarifyCard.vue     # 反问补全卡
│  │  ├─ ErrorCard.vue       # 错误卡
│  │  ├─ DataSheet.vue       # 数据说明抽屉
│  │  └─ UiIcon.vue          # 内联 SVG 图标
│  ├─ api/
│  │  ├─ config.ts           # URL 参数/localStorage 启动配置
│  │  ├─ http.ts             # uni.request 封装、AgentHttpError
│  │  ├─ service.ts          # sendChat/sendPlan/checkHealth/extractJourneys
│  │  └─ mock.ts             # 离线 mock 规则与样例加载
│  ├─ types/contract.ts      # contract v0.2 前端类型
│  ├─ types/map.ts           # 地图 manifest 类型
│  ├─ utils/format.ts        # 时间/时长/距离/概率/等级文案
│  ├─ utils/advice.ts        # 天气图标与本地通勤建议
│  ├─ utils/clarify.ts       # 反问补全（替换原句）
│  └─ static/
│     ├─ mock/chat/*.json    # 对话样例
│     ├─ mock/plan/*.json    # 规划样例（contract v0.2 样例）
│     ├─ map/*               # 离线地图 GeoJSON + manifest
│     └─ whut-emblem.png / whut-logo-white.svg
└─ screenshots/              # 桌面/移动截图
```

## 数据、坐标与边界（务必看清）

- 地图数据来自官方校园 GIS + OpenStreetMap，坐标系统 **WGS84 (EPSG:4326)**；官方 OCN 坐标通过同名建筑锚点拟合到 WGS84，L0 估算误差约 **10–50m**，未实测。若底图使用 GCJ-02（高德/腾讯）需先做坐标转换，当前前端不叠加任何在线底图。
- `manifest.json` 仅作图层目录：`zones`（88，校区边界+功能区）、`roads`（1122）、`buildings`（1343）、`pois`（113，覆盖 106 规划节点 + 校门；含余区/徐东班车停靠点，部分位于三校区静态地图范围外，可平移查看）、`hotspots`（385，仅展示/参考点，不参与规划）。地图五个图层都可开关，默认开启 zones/roads/buildings/pois，`hotspots` 默认关闭且不参与路线计算。
- 步行耗时是 OSM 最短路 + 速度估算（p50 1.2 m/s、p90 0.92 反推 σ），**非实地实测**；公交/叮叮车按时刻表与准点假设估算，**无实时到站**；费用 `cost_cny=null` 表示未计。
- `on_time.probability` 是模型估计而非承诺；无截止时间时为 `null`、`level=unknown`。
- 路线节点/分步导航/评分均来自算法与 agent；前端只做结构化展示、localStorage 配置与本地通勤建议（天气卡中标注 LOCAL ADVICE），不改变结果排序。
- 无 Java 网关：当前仓库中 Java 网关是外部岗位，前端联调直接指向 Python agent（开发代理）；接口契约以 `contract/v0.2/` 为准。

## 开发与验证

```powershell
npm.cmd run type-check     # vue-tsc --noEmit
npm.cmd run build:h5       # 产物在 dist/build/h5/
```

- 仅 H5 经过页面截图验证（Edge headless，桌面 1440×900、移动 390×844）；`dev:mp-weixin` / `build:mp-weixin` 脚本与 uni-app 模板保留，但地图 Leaflet 与部分 H5 样式需针对小程序另行适配，未验证。
- 已通过：`vue-tsc` 0 error；`uni build` 成功；端到端手动/脚本验证（mock 路线、切换候选、数据说明、天气、AGENT 未启动错误与回退、移动端布局、地图 fit、无 404/console warning）。唯一预期网络错误为 AGENT 模式下的 502（本地 agent 未启动）。

## 截图

| 桌面端 | 移动端 |
| --- | --- |
| ![桌面初始](screenshots/desktop-01-initial.png) | ![移动路线](screenshots/mobile-01-route.png) |
| ![桌面路线](screenshots/desktop-02-route.png) | ![移动详情](screenshots/mobile-02-detail.png) |
| ![桌面备选路线](screenshots/desktop-03-alternative.png) | ![移动聊天折叠](screenshots/mobile-03-chat-collapsed.png) |
| ![桌面数据说明](screenshots/desktop-04-data.png) | |
| ![桌面天气](screenshots/desktop-05-weather.png) | |
| ![桌面 AGENT 错误](screenshots/desktop-06-agent-error.png) | |

> 截图为 2026-12-22 / 2026-12-24 本机演示时生成；桌面 HUD 时间会随运行时刻变化。MOCK 样例固定为 2026-12-20（周日）07:00 的天气/班次语境。

## 已知限制 / 后续

- 仅支持单轮问答展示，不清空/持久化历史；刷新后需重问（数据说明仍可查看本次响应）。
- 路线按 `legs` 逐段绘制：步行段与校园巴士乘车段都优先使用 `legs[].geometry`；巴士段缺少几何时地图用浅蓝直线虚线连接起终点作示意（详情时间线仍完整），含量缺几何巴士段的行程卡片会显示“地图以浅蓝虚线连接起终点”的提示。GPS 实时定位与在线底图不在本期范围。
- 地图 POI 与路线在低缩放级别较密，移动端靠图层开关与详情/抽屉分层承载信息。
- 构建产物/依赖/日志不提交（见 `.gitignore`）；`screenshots/` 作为文档资产提交。
