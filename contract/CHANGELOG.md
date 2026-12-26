# 契约变更记录

## 图数据 campus-mm-0.6（2026-12-26，非破坏性；契约仍 v0.2）

- 按官方 GIS 385 标注补齐**三校区学生/师生高频地点**：新增 **28 个节点**（宿舍聚合 4 / 校门 12 / 体育 4 / 服务 1 / 医院 2 / 教学科研 5）；节点 78 → **106**，步行边 6006 → **11130**，图 34.5MB → **58.1MB**；bus_rides 220 不变。
- 楼名/附属楼/小场地以**别名**挂到园区/主楼（北1–5舍、卓园、升升A–L、西4–28栋、东11–12舍、南1–8区、留学生公寓、逸夫/立字/科研楼群等）；范围、排除项、别名映射见 docs/13。
- 地图 `pois` 85 → **113**（106 节点 + 7 校门）；`official hotspots` 仍 385（默认关，仅展示）；静态 PNG 更新；前端 `frontend/src/static/map/*` 同步。
- 契约字段/枚举不变；旧 `contract/v0.2/examples/` 仍为 0.4（12-20）快照。余区（132 个标注）本轮未做；教工住宅/停车/配电/商铺/重复配楼仍只在热点层。


## 图数据 campus-mm-0.5（2026-12-23，非破坏性；契约仍 v0.2）

- 新增 **教学通勤班车** 1/2/3 号线（后勤集团 2026-11-09 通知）：余区⇌马区、南湖南院⇌余区、马区东院⇌南湖南院；逐班次时刻表；周一至周五；`vehicle="教学通勤班车"`；`board_buffer_minutes=5`。
- 节点 69 → **78**（+9 停靠点：余区大学生活动中心、希岸酒店门口、武车路（西）、江南车管所、友谊小区、数学与统计楼、南湖南院南门、东/西院大门口）；步行边 4692 → **6006**；`bus_rides` 41 → **220**（教学班车 179 条）。
- OSM 步行网扩到 `30.494–30.622°N / 114.300–114.385°E`（余区/徐东）；图 18.2MB → 34.5MB。
- 契约字段/枚举不变；`/map/pois` 扩为 85 点（78 节点 + 7 校门），`manifest.static_outside_ids` 标出 5 个不在静态图视野的余区/徐东停靠点。
- 2026-12-23 团队确认：**学生可乘坐教学通勤班车**；`bus_rides.note` 据此更新为“教学通勤班车（学生可乘坐，2026-12-23 团队确认）”，不再需要人群过滤。
- 旧 `contract/v0.2/examples/` 仍为 campus-mm-0.4（12-20）快照；schema 校验通过。详细见 docs/07 §8、docs/08 §4.3/§10.2。


> 规则：每次改 schema 或样例都记一行。改 prompt、改算法行为也记（联调时能救命）。

## 图数据 campus-mm-0.4（2026-12-20，非破坏性；契约仍 v0.2）

- 节点 40 → **69**（59 地点 + 10 站点）：新增食堂 7、宿舍园区 7、学院/单位 15；已有楼补学院别名（计算机学院→学海楼、信息工程学院→爱特楼、管理学院→管理学院楼…）。
- 步行边 1560 → **4692**；`bus_rides` 仍 41；人工估算段 18 → 19 对（新增 慧苑餐厅↔慧园专线慧苑食堂站）。
- `hy_canteen_stop`（慧园专线·慧苑食堂站）按官方 GIS 慧苑餐厅坐标更正：114.322856,30.511615（原按“隧道南侧”估算 114.33405,30.51210 有误）。
- 新增 `data/map/` 校园地图资产（官方 GIS + OSM，GeoJSON/PNG/manifest，**无高德 key**）与 agent `/map`、`/map/{layer}`、`/map/preview`；见 docs/11。
- 契约字段/枚举不变；`response.schema.json` 无需改动。样例已按新图与 2026-12-20 19:00 deadline 重生成（`resp-04` 的 deadline 为生成时 now+5min，属快照）。

## v0.2（2026-12-19，三校区 + 天气 + 多候选）—— 当前契约版本

**破坏性变更**：
- 图数据换为 `data/graph.campus-mm.json`（campus-mm-0.3，40 节点 / 1560 步行边 / 41 公交乘车段）；节点 id 全部重命名（如 `jh_main` → `jh_aite`）。
- `journeys[]` 现在返回**多条**候选（按综合分排序，best 第一）；`best_journey_id` 新增。
- 无 deadline 时 `on_time.probability=null`、`level="unknown"`（不再伪装 safe）。
- `preferences` 新增 `balanced`（缺省）；旧 `fastest`/`least_walk`/`least_transfer` 保留但权重重新定义。
- 响应新增 `schema_version:"0.2"`、`request_echo`、`weather`、`weather_adjustment`、`score`、`path`；`legs[].mode` 仅 `walk|wait|campus_bus`。
- `journey.title` 新增（如 `步行 · 经工大路`、`叮叮车 · 鉴湖线（回行）`）。
- `weather` 请求/响应字段新增；`weather.condition` 枚举 9 种；规划器只做确定性折算。
- 超时/可查询范围从 24h 放宽到 72h（为 今天/明天/后天 服务）。
- 取消 `options.allow_unverified` 与 `NO_EDGE` 之外的旧错误码（`OUT_OF_SERVICE_HOURS` 未实现，不列出）。
- `journeys[].legs[].steps[]` 新增（turn/direction/road_name/distance_m/minutes/instruction）；`geometry` 为 `[lon,lat]`（WGS84）。
- `summary` 新增 `wait_minutes`/`ride_minutes`/`boardings`；`cost_cny` 仍为 null。

**新增**：
- `weather` 请求（可缺省，缺省=晴好）与响应的折算明细（步行速度因子/公交延误/可靠性/暴露权重/impacts）。
- `options.include_modes`（walk / campus_bus）。
- `path.waypoints` 提供直接可展示的路线节点（如 爱特楼 → 工大路 → 学海楼）。
- 三校区地点、站点、路名（OSM）、班次（官方公众号）全部入图；`bus_rides` 支持 `service_days` 与中间站平移时刻。

**兼容性**：算法（C++ CLI）与 Python 智能体同步升级；旧 v0.1 schema/样例保留于 `contract/v0.1/`，不再作为接入依据。

## v0.1（提案，未冻结）

- 建立 `request.schema.json` / `response.schema.json`（JSON Schema 2020-12）。
- 时间统一为带 `+08:00` 的绝对时间；相对时间由 NLU 层解析。
- 请求 `additionalProperties: false`，响应允许新增字段。
- `journeys[]` 顺序即推荐顺序。
- 新增 `on_time`：`level`（safe/tight/late）、`probability`、`latest_depart_at`、`assumptions`。
- 新增 `legs[].confidence`（L3/L2/L1/L0/L-1）与 `source`。
- 新增 `data_freshness.realtime_available`，用于全链路降级。
- `leg.mode` 增加 `wait`，把候车单独成段（用户最不确定的就是这一段）。
- 错误码枚举：`NO_EDGE` / `DEADLINE_INFEASIBLE` / `DATA_MISSING` / `OUT_OF_SERVICE_HOURS` / `BAD_REQUEST` / `PLANNER_ERROR` / `TIMEOUT`。
- `DEADLINE_INFEASIBLE` 必须带 `fastest_partial`，用于说明「差多少」。

### 待确认（见 `contract/v0.1/README.md`）

- C-1 `journey_id` 是否需要稳定
- C-2 是否需要批量查询
- C-3 `label` 是否允许一条路线多标签
- C-4 错误是否带 `request_id`
