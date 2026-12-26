# WUT 通勤智能体（武汉理工大学多校区出行智能体）

> 一句话：**你问“从鉴湖爱特楼到学海楼怎么走”，智能体先查当天天气，再给出若干条路线（步行 / 叮叮车 / 校园巴士 / 教学通勤班车）、明确的路线节点和分步导航，并告诉你为什么推荐这一条。**
>
> 仓库包含**算法（C++ 规划器）**、**智能体（Python）**与 **H5 前端（uni-app Vue3+TS）** 的代码；**不含 Java 后端**。接口按 [`contract/v0.2/`](contract/v0.2/README.md) 对齐；前端说明与截图见 [`frontend/README.md`](frontend/README.md)。

## 现在能做什么

- **四校区/徐东 78 节点（63 地点 + 15 站点）**：鉴湖（爱特楼、学海楼/鉴4、北教一/二/三、鉴湖足球场、雅苑/韵苑食堂、学海1–8舍…）、南湖（博学主楼/东楼/西楼/北楼、南湖图书馆、管理学院楼、南湖体育馆、智苑/越苑/慧苑餐厅、越苑/智苑/慧园宿舍、升升公寓…）、马房山（东院图书馆=马房山图书馆、西院图书馆、东院一/二号教学楼、弘毅楼=原教四楼、机电/汽车学院、莘子苑/临桂苑/恬苑食堂、东/西院宿舍区、东/西院大门口…）；**经济学院、自动化学院、外国语学院、化生学院、艺设学院、资环学院、土木、马院、安全应急等 15 个学院/单位**也在清单里；2026-12-23 起新增 **余家头校区/徐东 9 个停靠点**（余区大学生活动中心、希岸酒店门口、武车路（西）、江南车管所、友谊小区、数学与统计楼、南湖南院南门、东/西院大门口）。
- **校园地图（不需要高德/百度 API key）**：官方校园 GIS（校区边界、功能区、385 个建筑热点、学院/食堂/校门）+ OSM 建筑/道路 → `data/map/` GeoJSON + 静态 PNG；`GET /map`、`/map/{layer}`、`/map/preview` 直接给前端画。见 [docs/11](docs/11-校园地图与地点扩展.md)。静态图/底图仍聚焦三校区；余区/徐东 5 个停靠点只在 `/map/pois`（`manifest.static_outside_ids`）里，本轮未重绘余区底图。
- **出行工具**：步行、叮叮车（鉴湖线 / 西院线 / 慧园专线）、校园巴士、**教学通勤班车（1/2/3 号线，余区↔马区、南湖南院↔余区、马区东院↔南湖南院；按后勤集团 2026-11-09 通知的逐班次时刻表入图，周一至周五）**；`include_modes` 可只走路或只坐车。✅ 教学通勤班车原通知面向教职工，**团队 2026-12-23 已确认学生可乘坐**（每条 leg 的 note 会提示）。
- **多候选 + 最佳路线**：一次给 1–5 条候选（综合耗时、步行、候车、上车、天气暴露打分），`best_journey_id` 标最佳，`score.breakdown` 可解释。
- **明确路线节点 + 分步导航**：如 爱特楼 → **工大路** → 学海楼（`path.waypoints`；分步导航里还能看到校内道路段）；每一步有转向、方向、路名、距离、instruction；`geometry` 折线可给地图画线。
- **天气感知**：Open-Meteo 当前/逐小时/逐日 + AQI；雨天/高温/低温/大风/紫外线会改变步行速度、公交延误与可靠性、舒适度打分与推荐排序，并给出带伞/防晒/保暖等建议。
- **日期时间理解**：今天/明天/后天 + 早上/下午/晚上 + `8点前到` / `8点出发` / `8点半` / `10分钟后` / `现在`；支持未来 72 小时。
- **最晚出发 + 准时概率**：保留 `latest_depart_at` 与 safe/tight/late 三档（模型估计，不是承诺）。
- **天气问答**：`今天天气怎么样`、`明天会下雨吗`、`现在冷不冷`、`需要带伞吗`、`空气质量怎么样`。
- **歧义反问**：`博学楼`→新1/新2/新3/新4；`图书馆`→南湖/马房山/西院；缺地点也会追问。
- **可降级**：天气接口挂了照样规划，并明确写“未获取到天气，按晴好天气估算”；不编造。

![武汉理工大学三校区校园地图](data/map/whut_campus_map.png)

## 30 秒跑起来

```powershell
# 1) 构建 C++ 规划器（本机已装好 MinGW：g++14 / cmake / ninja；中文路径由脚本自动暂存）
pwsh planner-cpp/build.ps1

# 2) 不起服务，直接问一句话
python -m agent.cli "从鉴湖爱特楼到学海楼怎么走"
python -m agent.cli "从爱特楼到博学主楼，明天早上八点前到"
python -m agent.cli "今天天气怎么样"
python -m agent.cli --no-weather "从鉴湖到马房山图书馆怎么走"   # 离线/不查天气

# 3) 或起 HTTP 服务给网关调
pip install -r agent/requirements.txt
uvicorn agent.web_service:app --port 8000

# 4) H5 前端（默认离线 MOCK，可演示；AGENT 模式经 /agent 代理到 :8000）
cd frontend
npm install
npm run dev:h5   # http://127.0.0.1:5173/
```

> 运行时需要 Python 3.10+；本机 `python` 不在 PATH 时用 `py -3` 或完整路径。
> 智能体需要访问 `api.open-meteo.com` 查天气；没有网络时用 `--no-weather`（或 HTTP `use_weather=false`）。
> 调试可用 `--now 2026-12-20T07:00:00+08:00` 固定 NLU / 天气参考时间（`depart_now` 的出发时刻仍由规划器按真实当前时间算；确定性验收请用 `arrive_by`/`depart_at`）。

## 部署（公网演示）

- **前端**：GitHub Pages（`.github/workflows/deploy-pages.yml`）；**后端**：Render 免费 Docker Web Service（根目录 `render.yaml` + `deploy/Dockerfile`，镜像内多阶段构建 C++ 规划器）。
- `deploy/agent_server.py` 是部署包装层，只补 CORS 与 `HOST/PORT`，不修改 `agent/**`；`agent.web_service` 的本地启动方式不变。
- 权限（管理员开启 Pages / 登录 Render）、环境变量、Pages 子路径、免费实例冷启动与验证步骤见 [deploy/README.md](deploy/README.md)。

## 实际输出（把“从鉴湖爱特楼到学海楼怎么走”问出来）

<!-- SAMPLE_START -->
```text
$ python -m agent.cli "从鉴湖爱特楼到学海楼怎么走"
天气：晴（12月19日 23:41），-0.2℃，体感 -4.5℃，降水概率 0%。对行程的影响：晴：步行速度 ×0.95；晴：步行/候车计入舒适度惩罚。
【推荐】步行 · 经工大路：23:41 出发 → 23:46 到，全程 5 分钟（步行 5 分钟 / 候车 0 分钟 / 乘车 0 分钟），步行 404 米。
路线节点：爱特楼 → 工大路 → 学海楼。
分步导航：
步行段 1：爱特楼 → 学海楼，约 5 分钟、404 米。
  1. 从爱特楼（鉴湖主楼）出发，步行约 27 米到校内道路，沿校内道路向东步行约 129 米
  2. 左转进入工大路，向北步行约 248 米到达学海楼（鉴4）
预计 23:46 到达。
备选路线：当前只找到这一条可行路线（纯步行），没有其他备选。
为什么推荐：
- 综合评分 9.2，分项：时间 5、步行 3、候车 0、乘车 0、天气 1.2，是当前唯一的可行路线。
...
当前已过班车运营时间（最晚班次 21:20），如需乘车请查明天或更早时段。
```

```text
$ python -m agent.cli "从东院教四楼到管理学院，后天早上8点前到"
天气：雾（12月21日 08:00），-1.3℃，体感 -4.3℃，降水概率 0%。对行程的影响：雾：步行速度 ×0.85；雾：上车后乘车时间 +1 分钟；雾：步行/候车计入舒适度惩罚。
【推荐】校园巴士（去行）：07:32 出发 → 07:57 到，全程 25 分钟（步行 2 分钟 / 候车 7 分钟 / 乘车 16 分钟），步行 93 米。
路线节点：东院教四楼（弘毅楼） → 东院教四楼站 → 管理学院站 → 管理学院楼。
...
准时信息：最晚 07:32 出发，按 p90 估算能赶上（准时概率 91.2%；截止 08:00）。
备选路线：
- 备选：步行 · 经桂竹园北路，06:58→07:44，46 分钟，步行 3717 米；与推荐相比：比推荐慢 21 分钟、多步行 3624 米、少候车 7 分钟、少乘车 1 次。
为什么推荐：
- 综合评分 36.4，分项：时间 25、步行 1.2、候车 2.8、乘车 2、天气 5.4，在 2 条候选中排第 1。
...
```

> 上面两段是真实运行输出（2026-12-19 23:41 左右；天气为当时 Open-Meteo 预报/实况，会变）。
> 注意“明天/后天”是相对日期：样例运行时明天是**周日**（校园巴士停运）；**工作日早上** `明天8点前到` 会多一条 校园巴士（去行）候选，甚至成为最佳（实测 2026-12-21 周一 08:00：校园巴士 19min/score 27.8 排第一，步行 18min/28.8 第二）。这是真实运营规则，不是回归。
> 想看“小雨 → 改推叮叮车”的对照：用 `contract/v0.2/examples/req-02-arrive-by-rain.json` 直接喂 `planner_cli`（响应见 `resp-02-rain-bus.json`）：小雨下 爱特楼→博学主楼 best=叮叮车·鉴湖线 43.8 分，步行 44.8 分（晴天则步行 28.8 < 鉴湖线 30.8）。
> **注意**：2026-12-19 是周六，所以“明天”=周日，校园巴士/慧园专线停运；“后天”=周一，才有校园巴士。深夜 23:xx 叮叮车已收班（最晚 21:20），`现在出发` 的跨校区只会给步行——这是正确行为。
<!-- SAMPLE_END -->

## 支持的问题（示例）

| 问法 | 行为 |
| --- | --- |
| 从鉴湖爱特楼到学海楼怎么走 | 步行 404m/5min；路线节点 爱特楼 → **工大路** → 学海楼；分步导航 |
| 从爱特楼到博学主楼，八点前到 | 步行 / 叮叮车·鉴湖线 等候选；给最晚出发 + 准时概率；雨天会改推荐 |
| 从鉴湖到马房山图书馆，现在出发 | 跨校区：步行 / 校园巴士 / 西院线；途经工大路、马房山大道西等 |
| 从南湖图书馆到西院图书馆，8点前到 | 步行 / 西院线回行 / 鉴湖线回行 等候选；途径地下通道、工大路 |
| 从东院教四楼到管理学院 | 校园巴士去行（工作日）；周末停运 |
| 从博学主楼到博学北楼 | 博学楼群步道（人工估算 L0，约 74m/1min） |
| 下雨天从爱特楼到博学主楼怎么走 | 仍走 route，但自动带天气；雨天步行降速 + 淋雨惩罚，叮叮车更可能排第一 |
| 今天天气怎么样 / 明天会下雨吗 | 天气报告（温度、体感、降水、风、AQI、建议） |
| 博学楼怎么走 / 从图书馆到爱特楼 | 反问：博学楼指哪一栋 / 哪个图书馆 |
| 少走路去博学主楼 / 只走路去学海楼 | `least_walk` 偏好 / `include_modes=["walk"]` |

## 目录：每个文件夹是干什么的

| 目录 | 是什么 |
| --- | --- |
| [`planner-cpp/`](planner-cpp/README.md) | **C++ 路线规划器** `planner_cli`（stdin JSON → stdout JSON）：候选生成、天气折算、打分、准时概率、导航步骤 |
| [`agent/`](agent/README.md) | **Python 智能体**：天气查询、自然语言理解、调规划器、渲染回复；CLI + FastAPI |
| [`frontend/`](frontend/README.md) | **H5 前端（uni-app Vue3+TS）**：离线校园地图（Leaflet+GeoJSON）、路线/天气/反问/错误结构化渲染、数据说明页；默认离线 MOCK，可切本地 AGENT |
| [`contract/v0.2/`](contract/v0.2/README.md) | **接口契约**：请求/响应 JSON Schema + 样例（v0.1 旧版仅留档） |
| [`data/graph.campus-mm.json`](data/graph.campus-mm.json) | **多校区多模式图**：78 节点 / 6006 步行边 / 220 条公交乘车段（WGS84；含 steps 与 geometry） |
| [`data/map/`](data/map/) | **校园地图资产**：校区边界/功能区/道路/建筑轮廓/POI 的 GeoJSON + 静态 PNG + manifest（官方 GIS + OSM，**无高德 key**） |
| [`data/sources/`](data/sources/) | 地图数据源快照：`gis_whut_snapshot.json`（官方 GIS，OCN→WGS 拟合参数）、`osm_campus_map_extract.json`（OSM 建筑/道路） |
| [`tools/build_campus_graph.py`](tools/build_campus_graph.py) | 图构建脚本：OSM 湖北 extract → 步行最短路 + 指南 + 班次（`tools/campus_places.py` 地点/线路定义） |
| [`tools/build_campus_map.py`](tools/build_campus_map.py) | 地图构建：官方 GIS + OSM → GeoJSON/PNG/manifest（可离线重建） |
| [`tools/`](tools/) | `planner_reference.py`（Python 参考实现）、双跑一致性校验、概率单测 |
| [`tests/`](tests/) | 黄金样例与集成用例 |
| [`scripts/validate_contract.py`](scripts/validate_contract.py) | 契约 schema 样例 + 图数据完整性校验 |
| [`docs/`](docs/) | 设计文档（见下方索引）；`docs/07` 叮叮车运营资料档、`docs/08` 三校区与天气设计、`docs/11` 校园地图与地点扩展 |
| [`third_party/`](third_party/nlohmann/LICENSE.MIT) | 第三方依赖（nlohmann/json，MIT） |

## 给后端 / 网关开发者

**不用管 C++ 和 Python 细节，两种方式二选一：**

**方式 A（推荐）：HTTP 调智能体全链路**

```bash
curl -X POST http://127.0.0.1:8000/chat -H "Content-Type: application/json" \
  -d '{"text":"从鉴湖爱特楼到学海楼怎么走"}'
```

返回含 `intent`、`reply`（可直接展示的文本）、`weather`、`journeys`、`best_journey_id` 等；**天气由智能体自己查**。

**方式 B：直接调 C++ 规划器（进程 stdin/stdout，天气由网关自己传）**

```java
// 概念示例（不是本仓库的交付代码）：ProcessBuilder 把请求 JSON 写进 stdin，读 stdout
ProcessBuilder pb = new ProcessBuilder(
    "planner-cpp/build/planner_cli.exe", "data/graph.campus-mm.json");
Process p = pb.start();
p.getOutputStream().write(requestJson.getBytes(StandardCharsets.UTF_8));
p.getOutputStream().close();
String response = new String(p.getInputStream().readAllBytes(), StandardCharsets.UTF_8);
// response 符合 contract/v0.2/response.schema.json
```

也可以只调智能体的 `/plan`（请求里带 weather）或 `/nlu/parse`（只做 NLU）。端点：

| 端点 | 作用 |
| --- | --- |
| `GET /health` | 探活 + 规划器后端 |
| `POST /nlu/parse` | 只解析自然语言（返回 intent/query/weather_target/missing/ambiguous） |
| `POST /plan` | 直接调规划器（透传 QueryRequest） |
| `POST /chat` | 全链路：NLU → 查天气 → 规划 → 渲染 |
| `GET /weather?date=YYYY-MM-DD` | 某天天气报告（可选） |

**约定**：时间一律 `+08:00` 绝对时间；相对时间由智能体层解析；退出码 0=业务结果（含 NO_ROUTE）、2=请求非法、3=内部错误；天气字段缺省 = 按晴好天气（兼容/降级）。

## 给前端开发者（不需要写前端代码，只要知道字段）

- 请求/响应字段与样例：见 [`contract/v0.2/`](contract/v0.2/README.md)。
- `journeys[]` 顺序就是推荐顺序，**不要自己重排**；`best_journey_id` / `is_best` 标最佳。
- `path.waypoints`：直接展示“路线节点”，例如 `["爱特楼","工大路","学海楼"]`。
- `legs[].steps[]`：分步导航（`instruction` 可直接显示；`direction`/`turn`/`road_name`/`distance_m` 可做图标）。
- `legs[].geometry`：`[[lon,lat],…]`（WGS84），可直接画路线（高德/腾讯底图需转 GCJ-02）。
- `on_time.latest_depart_at` + `on_time.level`（safe/tight/late）——产品核心，请突出展示；无 deadline 时 `probability=null, level="unknown"`，别当 safe。
- `weather`：规划器实际采用的天气折算（`walk_speed_factor`、`impacts`、`bus_reliability` 等）；`warnings` 可放“数据说明”。
- `legs[].confidence`（L3 实时 ~ L-1 未知）与 `source.updated_at`：显示数据来源/新旧；`cost_cny=null` 表示未知。
- 错误统一看 `status` + `error.code`（`BAD_REQUEST` / `NO_EDGE` / `DEADLINE_INFEASIBLE` / `PLANNER_ERROR`）。
- **地图**：`GET /map` 拿图层索引 → `GET /map/{zones|roads|buildings|pois|hotspots}` 拿 GeoJSON → 用 MapLibre/Leaflet 的 GeoJSON 图层画；`GET /map/preview` 直接拿静态 PNG。全部 WGS84，**不需要高德 key**；要叠高德/腾讯底图请先 GCJ-02 转换。
- `pois` 图层含 `type`（building/college/canteen/dormitory/stop/landmark/gate）、`campus`、`aliases`，与规划器 78 节点对应，另含 7 个校门（共 85 点），可直接做地图搜索/点选。

## 校园地图（不需要高德 key）

`data/map/whut_campus_map.png`（上图）由 `tools/build_campus_map.py` 离线生成：

- **校区边界 + 功能区**：官方校园 GIS 的 4 个校区边界 + 84 个功能区（教学科研区/生活服务区/文体活动区）→ `whut_campus_zones.geojson`；
- **建筑/道路**：OpenStreetMap 1343 个建筑轮廓 + 1122 条道路 → `whut_campus_buildings.geojson` / `whut_campus_roads.geojson`；
- **地点**：图中 78 节点 + 7 个校门 → `whut_campus_pois.geojson`（85 点）；官方 385 个建筑热点 → `whut_official_hotspots.geojson`（只做地图搜索底库，不进规划）；余区/徐东 5 个班车停靠点不在静态图视野（`manifest.static_outside_ids`）；
- 官方 GIS 是 OCN 局部坐标，用 6 个已知建筑锚点做仿射拟合转 WGS84（约 10–50m 误差，L0）；OSM 是 WGS84。详见 [docs/11](docs/11-校园地图与地点扩展.md)。
- **不调用任何高德/百度 API key、不请求高德瓦片**；数据全部来自公开页面 + OSM，已入库可离线重建。


## 教学通勤班车（2026-12-23 入图，v0.5）

按后勤集团《关于2026年秋季学期教学通勤班车安排的通知》（2026-11-09）的**逐班次时刻表**入图；`vehicle="教学通勤班车"`，与校内循环「叮叮车」/「校园巴士」分开：

| 线路 | 走向（站序见 docs/07 §8） | 发车时刻（起点站） |
| --- | --- | --- |
| 1号线 `teaching_1` | 余区 ⇌ 马区（余区大学生活动中心…东院教四楼） | 余区→马区 07:30 / 13:30 / 17:30；马区→余区 17:30 |
| 2号线 `teaching_2` | 南湖南院 ⇌ 余区（南湖南院南门…余区大学生活动中心） | 双向 06:50、08:40、09:50、12:30、13:00、15:50、18:30、21:35 |
| 3号线 `teaching_3` | 马区东院 ⇌ 南湖南院（东院教四楼…南院博学东楼） | 东院→南院 07:15、08:10、09:10、13:30、16:00、17:10、18:30；南院→东院 10:00、12:40、16:45、17:10、18:40、21:45 |

- 周一至周五运行，周末及节假日停运；**提前 5 分钟候车**（`board_buffer_minutes=5`）；发车时刻为原文，**乘车时长为 L0 估算**（直线×1.25 ÷ 20km/h、最少 2 分钟；见 docs/07 §8.3）。
- ✅ **学生可乘坐（团队 2026-12-23 确认）**：通知原文面向教职工；团队已确认学生可以乘坐，`bus_rides.note` 写“教学通勤班车（学生可乘坐，2026-12-23 团队确认）”；无需人群过滤/开关。
- 新增 9 个节点：余区大学生活动中心、希岸酒店门口、武车路（西）、江南车管所、友谊小区、数学与统计楼、南湖南院南门、东/西院大门口；OSM 步行网同步扩到余区/徐东（`BBOX` 30.494–30.622°N / 114.300–114.385°E）。
- 示例：`从余区大学生活动中心到马区西院飞马广场，08:30前到`（工作日）→ 1号线 07:22 出发 / 08:16 到；`从南湖南院南门到余区大学生活动中心` → 2号线 06:42 出发 / 07:47 到。


## 数据来源与天气

- **步行路网 / 建筑 / 路名**：OpenStreetMap 湖北 extract（2026-12-19 快照，WGS84，ODbL）。**高德/百度 Web 无 key 被反爬，未抓取、未入库**；若后续有高德开放平台 key 可加 AMap 路径做交叉校验。
- **校园地图 / 学院·食堂·宿舍·校门**：武汉理工大学校园地图服务系统 `gis.whut.edu.cn`（2026-12-20 抓取，公开页面数据；OCN→WGS84 仿射约 10–50m，L0）；详见 [docs/11](docs/11-校园地图与地点扩展.md)。
- **教学通勤班车**：武汉理工大学后勤集团《关于2026年秋季学期教学通勤班车安排的通知》（2026-11-09，`http://hq.whut.edu.cn/xwzx/xwdt/202611/t20261124_1431212.shtml`；2026-12-23 复核入图，详见 [docs/07](docs/07-叮叮车运营资料档.md) §8）。
- **楼名 / 道路名**：校方《校园命名方案》核对（爱特楼、学海楼=鉴4、博学主楼=新1…弘毅楼=原东院教四楼、工大路/工大北路/马房山大道西）。
- **叮叮车 / 校园巴士站点与时间**：《武理出行-叮叮车最新运营方案》→ [`docs/07`](docs/07-叮叮车运营资料档.md)。
- **天气**：Open-Meteo（当前 + 逐小时 + 逐日 + 空气质量，无需 key，10 分钟缓存，8s 超时，失败降级）。
- 详细方法与假设：[`docs/08-三校区路网与天气感知设计.md`](docs/08-三校区路网与天气感知设计.md)。

## 测试与验证（一键）

```powershell
# 构建 + 算法
pwsh planner-cpp/build.ps1
python -m unittest discover -s tools -p 'test_*.py' -v
python tools/verify_planner_consistency.py --exe planner-cpp/build/planner_cli.exe   # C++ vs Python 参考实现逐字段

# 智能体（天气测试离线；NLU/渲染单测不联网）
python -m unittest discover -s agent/tests -v

# 契约 + 图数据自检
python scripts/validate_contract.py

# 地图资产（可选：系统 Python 需 pillow 才画 PNG；--no-png 只出 GeoJSON）
python tools/build_campus_map.py
python -m unittest tests.test_map_and_places -v

# 全链路
python -m agent.cli "从鉴湖爱特楼到学海楼怎么走"
python -m agent.cli --json "从爱特楼到博学主楼，明天早上八点前到"
python -m agent.cli --no-weather "从学海3舍到博学主楼怎么走"
```

当前状态见文末“诚实声明”；最近一次回归结果见 `docs/08` §10。

## 诚实声明（数据可信度）

- **步行距离/耗时**：OSM 路网推算 + 1.2 m/s（p90 0.92 m/s），**未经实地实测**（L1）；楼到路有 20–90m 直线接入。
- **博学楼群内部步道**（新1↔新2 等、站点接驳）：OSM 未画楼群连廊，自动路线会绕行；现用**人工估算**（直线×1.2，L0，road_name=`博学楼群步道`）。这些边 `confidence=L0`，回复会带说明。
- **叮叮车/校园巴士**：线路站序与运营时间来自官方公众号；**乘车时长、校园巴士 20 分钟间隔、慧园专线 10 分钟间隔与工作日假设**为估算/假设（L0）；上下课循环发班更短间隔未观测；满载拒载、排队未计入。**大环线**因原文未附时刻表**未建模**。
- **站点坐标**：鉴湖站/爱特楼站/博学东楼站/飞马广场站/鉴湖足球场站等仍按公开描述就近估算（L0）；**慧苑食堂站已按官方 GIS 的慧苑餐厅坐标更正**（见 docs/11）。
- **校园地图**：校区边界/功能区/学院/食堂/校门来自官方 GIS 的公开页面，OCN→WGS84 是**仿射拟合**（约 10–50m，L0，非实测）；385 个建筑热点只做地图搜索底库（未逐条核对、不进规划）；官方 GIS 中“计算机科学与技术学院”点落后于当前学院归属，以学院官网/研招 PDF 为准（计算机学院=学海楼）。
- **新增地点**：食堂 9（8 个官方名 + 升升）、学院/单位 15（官方单位点）、宿舍 7 个“园区节点”（学海/越苑/智苑/慧园/西院/东院/升升；每个楼名都是别名，园区内多栋楼共享终点）。**慧苑餐厅**按官方 GIS 在 114.322856,30.511615（南湖西南角），此前按“隧道南侧”估算有误，已更正；慧园专线其他站仍为 L0 估算。
- **教学通勤班车**：时刻表来自 2026-11-09 通知原文（L0/官方规则），**乘车时长为 L0 估算**（未实测）；余区/徐东站点中，希岸酒店门口/武车路（西）/江南车管所/友谊小区为估算坐标；**未接节假日/调休日历与临时调整**；原文面向教职工，**团队 2026-12-23 已确认学生可乘坐**；静态地图未重绘余区底图。
- **天气**：Open-Meteo 单点快照（`valid_at` 时刻），整段行程统一使用，不逐分钟滚动；无实时车辆位置；`realtime_available=false`。
- **范围**：未来 72 小时内、最多 1 次上车；不含共享单车/电动车/公交/地铁/打车；`cost_cny=null`。
- **高德/百度**：未接入（无 key）；坐标为 WGS84。混用需 GCJ-02 转换。

## 文档索引

- [`docs/08-三校区路网与天气感知设计.md`](docs/08-三校区路网与天气感知设计.md) —— **本次升级总设计**（数据、图、天气、算法、智能体、限制、验收结果）
- [`docs/11-校园地图与地点扩展.md`](docs/11-校园地图与地点扩展.md) —— **2026-12-20 追加**：官方 GIS + OSM 地图、无高德 key、宿舍/食堂/学院 29 个新节点、OCN→WGS 拟合与限制
- [`docs/09-需求梳理与关键问题.md`](docs/09-需求梳理与关键问题.md) —— **需求逐条对照 + 要你确认的关键问题 + 更好的思路**（先看这个）
- [`docs/10-实现规范-v0.3.md`](docs/10-实现规范-v0.3.md) —— 算法/智能体逐字段实现规范（契约 v0.2、打分、概率、天气折算、NLU 验收问句）
- [`docs/07-叮叮车运营资料档.md`](docs/07-叮叮车运营资料档.md) —— 5 条线路原文要点 + 入图情况 + 估算/待核实清单
- [`docs/06-算法设计-鉴湖主楼到博学主楼.md`](docs/06-算法设计-鉴湖主楼到博学主楼.md) —— v0.1 时代单 OD 设计（保留作背景；新语义以 docs/08 为准）
- [`docs/05-ADR-001-规划器语言选型.md`](docs/05-ADR-001-规划器语言选型.md) —— 为什么规划器用 C++
- [`docs/02-算法与智能体设计-v0.1.md`](docs/02-算法与智能体设计-v0.1.md) —— 通用图模型、准时概率、LLM 边界（v0.1）
- [`docs/03-事实核查与合规清单.md`](docs/03-事实核查与合规清单.md) —— 校区事实、地图 API、合规红线
- [`contract/v0.2/README.md`](contract/v0.2/README.md) —— 接口契约与错误码
- [`framework.md`](framework.md) —— 路线 B：Java 唯一网关的调用关系（不含 Java 实现）
