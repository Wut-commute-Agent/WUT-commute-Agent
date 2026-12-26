# agent · Python 智能体服务（v0.3 三校区 · 天气感知）

**自然语言进，带天气解释的路线出。** 本目录只做「理解」「查天气」「调用规划器」「表达」，**不做路线计算**——
路线永远由 C++ 规划器（`planner-cpp/`）或同语义参考实现（`tools/planner_reference.py`）算，中间只传
`contract/v0.2/` 的 JSON。唯一实现依据：`docs/10-实现规范-v0.3.md` §3、§5。

- 地点/别名：**运行时**从 `data/graph.campus-mm.json` 的 `nodes[].aliases` 与顶层 `ambiguous_aliases` 读取（图更新自动生效，无硬编码）。
- 天气：Open-Meteo（武汉理工大学 30.514, 114.336；Asia/Shanghai）；只用标准库 `urllib`，10 分钟内存缓存，超时 8s。
- 天气失败/关闭：**不阻断路线**，按晴好天气估算并在回复里明说。
- 测试**全程离线**：天气注入假 fetcher，规划器注入 fake；不联网、不起子进程。

## 文件

| 文件 | 职责 |
| --- | --- |
| `places.py` | 运行时读图：`nodes[].aliases` + `name`/`short_name` + `ambiguous_aliases` → `resolve()` / `display_name()` / `all_aliases()` / `all_road_names()` |
| `weather_client.py` | Open-Meteo：WMO code→`condition`/中文 `label`、`snapshot_for(date, at_iso)`（契约 weather 对象）、`get_day_report(date)`、缓存/超时/`WeatherError` |
| `weather_reply.py` | `render_report()` 天气日报 → 中文；`weather_advice()` 规则化建议（1–3 条） |
| `text_parser.py` | 规则 NLU：`intent` / 契约 `query` / `weather_target` / `missing` / `ambiguous` / `notes` / `confidence` / 时间语义 |
| `reply_renderer.py` | `render(response, weather=..., weather_status=...)` → `{text, mode, warnings}`；`validate_text()` 事实校验；含 9 段回复结构与失败态文案 |
| `chat.py` | 全链路 `ask()`（CLI 与 `/chat` 共用）；`build_clarify_reply()`；`stage` 判定；夜间班车提示 |
| `planner_client.py` | 调规划器：默认图 `data/graph.campus-mm.json`；优先 `planner_cli.exe`，退回 `planner_reference.py` |
| `web_service.py` | FastAPI：`/health` `/weather` `/nlu/parse` `/plan` `/chat` + 校园地图 `/map` `/map/{layer}` `/map/preview` |
| `cli.py` | `python -m agent.cli "..."`（`--json` `--no-weather` `--graph` `--now`） |
| `llm_adapter.py` | LLM 可选适配层（预留，未接入；规则解析优先） |
| `tests/` | 离线单测（236 条）+ `fixtures.py`（假 Open-Meteo 响应、假 PlannerResponse、假 fetcher/planner） |

## 数据流

```
用户文字
  └─ text_parser.parse(text, now=...) ──▶ intent=route|weather|clarify
        ├─ weather：get_day_report(date) [+ snapshot_for]
        │            └─ weather_reply.render_report() ──▶ 回复（无路线）
        └─ route：needs_confirmation? ──是──▶ need_clarification（不查天气、不调规划器）
                    │否
                    ├─ weather_client.snapshot_for(weather_target.date, weather_target.at)
                    │     └─ 失败/关闭 → weather=None，query 不带 weather
                    ├─ query["weather"] = snapshot（契约 weather；成功时）
                    ├─ planner_client.plan(query) ──▶ PlannerResponse
                    └─ reply_renderer.render(response, weather=snapshot, weather_status=...)
                                              └─ validate_text() 不过 → 极简事实模板
```

## 运行

```bash
# 命令行（默认查天气；天气失败自动降级）
python -m agent.cli "从鉴湖爱特楼到学海楼怎么走"
python -m agent.cli "今天天气怎么样"
python -m agent.cli --json "从爱特楼到博学主楼，八点前到"
python -m agent.cli --no-weather "从鉴湖爱特楼到学海楼怎么走"
python -m agent.cli --graph data/graph.campus-mm.json "从鉴湖到马房山图书馆怎么走"
python -m agent.cli --now 2026-12-20T07:00:00+08:00 "从爱特楼到博学主楼，八点前到"   # 调试：固定 NLU/天气参考时间
```

> `--now` 只固定 **NLU 解析与天气目标**的参考时间；`depart_now` 的出发时刻仍由规划器按机器当前时间计算
> （契约 `depart_now` 无时间字段）。做确定性 e2e 请用 `arrive_by` / `depart_at`（如"明天早上8点前到"）。
> 未来日期/明天用 `now` 的**本地日期（+08:00）** 推算，不依赖运行机器时区。

```bash
# HTTP 服务（在仓库根目录；先 pip install -r agent/requirements.txt）
python -m agent.web_service                  # 127.0.0.1:8000
# 或：uvicorn agent.web_service:app --host 0.0.0.0 --port 8000

# 单测（全部离线）
python -m unittest discover -s agent/tests -v
```

环境变量：

| 变量 | 作用 |
| --- | --- |
| `PLANNER_GRAPH` | 覆盖规划器图路径（默认 `data/graph.campus-mm.json`） |
| `PLANNER_CLI` | 覆盖规划器可执行文件；若是 `.py` 则按参考实现（`--graph` 方式）调用 |
| `PLANNER_BACKEND=reference` | 联调用：强制走 `tools/planner_reference.py`（默认仍优先 `planner_cli.exe`；最终验收走 exe） |
| `AGENT_GRAPH` | 覆盖 places 读取的图（默认 `data/graph.campus-mm.json`）；一般不用设 |

依赖：`agent/requirements.txt` 仅 `fastapi` / `uvicorn` / `pydantic`（Web 服务需要；NLU/天气/CLI/单测纯标准库）。
Python 3.10+（开发用 3.12）。

## 测试

```bash
python -m unittest discover -s agent/tests -v
```

当前 **236 条**，全部离线、约 0.4s 跑完：

| 文件 | 覆盖 |
| --- | --- |
| `test_weather.py` (31) | WMO 全 code 映射、未知 code 兜底、URL 字段（`weather_code` 非 `weathercode`）、快照选源（今天≤now+30min 用 current，否则整点 hourly；`valid_at`/`is_forecast`/字段完整）、明天/后天/AQI、日报 min/max/体感/风级/早中晚/当前实况、AQI 失败降级、超时/非 JSON/缺字段 → `WeatherError`、10 分钟缓存与过期、8s 超时传参 |
| `test_text_parser.py` (58) | §5.3 验收问句 NLU、明天/后天/今天已过/顺延明天、本地日期非 UTC、时间段/半/冒号/中文数字/分钟后/现在、偏好、只走路/只坐车/否定、天气关键词与 route 优先、`weather_target.at`、歧义组（博学楼 4 / 图书馆 3 / 教学楼 6）、同起终点、契约 query 形状 |
| `test_weather_reply.py` (21) | 日报中文（含/不含 AQI、当前实况、所问时刻、分时、来源与获取时间）、`weather_advice` 各规则与 1–3 条上限 |
| `test_reply_renderer.py` (50) | 雨天推荐公交的完整 9 段；路线节点/全部 steps/候车/乘车；最晚出发+小数概率；备选与数据驱动差异；为什么推荐；天气缺失/未启用/失败话术；禁止编造时间/日期/分钟/米/温度/%/AQI/UV/风级/地名/路名；weather 数字白名单；概率 `0.995→99.5%`、`1.0→100%`；tight/safe 措辞；impacts 速度因子兜底；跨天"次日"；DEADLINE_INFEASIBLE/NO_EDGE/INVALID_REQUEST/PLANNER_ERROR；校验失败回退模板 |
| `test_chat.py` (36) | 全链路：weather 注入与 `valid_at`；天气失败降级但路线 OK；`use_weather=False` 不取数；明天日期取明天天气；雨天/无天气推荐可不同；错误/无效/迟到/无路 stage；澄清不查天气不规划；天气意图 4 种问法；夜间班车提示（>21:20 且仅步行且 depart_now） |
| `test_places.py` (11) | 运行时读图、长别名优先、歧义组、`display_name`（short/full）、路名（含 `站前步道`）、重载后路名缓存失效 |
| `test_web_service.py` (18) | 直接调用 handler：`/health` `/nlu/parse` `/weather` `/plan` `/chat`；`use_weather`、澄清、失败降级、planner 异常 503、`/weather` 越界 503、坏 `now` 400 |
| `test_cli.py` (11) | `cli.ask` 注入；`--json/--no-weather/--graph/--now` 传参；stdout/stderr 与退出码（error→3） |

## `text_parser.parse(text, now=...)` 输出

```jsonc
{
  "intent": "route",                 // route | weather | clarify
  "query": {                         // 契约 v0.2 PlannerRequest（不含 weather）；weather 意图时为 {}
    "origin": {"node_id": "jh_aite", "name": "爱特楼"},
    "destination": {"node_id": "nh_bohu_zhu", "name": "博学主楼"},
    "time": {"mode": "arrive_by", "value": "2026-12-20T08:00:00+08:00"},
    "preferences": [],               // [] | ["fastest"] | ["least_walk"] | ["least_transfer"]（最多 1 个）
    "options": {"max_candidates": 5, "include_modes": ["walk", "campus_bus"], "locale": "zh-CN"}
  },
  "weather_target": {                // 天气取数目标（route 与 weather 都有）
    "date": "2026-12-20", "at": "2026-12-20T08:00:00+08:00",
    "is_today": true, "at_specified": true
  },
  "missing": [],                     // ["origin"] / ["destination"] / 两者
  "ambiguous": [                     // [{"slot","matched","candidates":[{"node_id","name"}]}]
    {"slot": "origin", "matched": "图书馆",
     "candidates": [{"node_id": "nh_library", "name": "南湖图书馆"}, ...]}
  ],
  "notes": ["..."],                  // 顺延明天、默认现在出发、多个偏好只取第一个等
  "confidence": 0.98,
  "raw_text": "原始输入",
  "time_in_past_today": false,       // 明确"今天"且时刻已过 → 上层澄清，不悄悄改明天
  "same_place": false,               // 起点 == 终点
  "time": {"mode": "arrive_by", "value": "..."}, "time_mode": "...", "time_value": "..."
}
```

- `needs_confirmation(parsed)`：`missing` / `ambiguous` / 置信度 < 0.6 / `time_in_past_today` / `same_place`；**天气意图恒为 False**。
- `to_query()` 旧用法保留（返回契约 request）；`ParseResult.to_weather_query()` 返回 `weather_target`。
- **意图**：有起终点（≥2 个地点，或有"从/到/去/往/回/怎么走/出发…"强路线信号）→ `route`（即使说"下雨天"）；
  无起终点 + 天气关键词（天气/气温/温度/下雨/下雪/刮风/风大/冷不冷/热不热/带伞/空气质量/AQI/雾霾/紫外线/晒不晒/适合出门…）→ `weather`；
  其余无地点 → `clarify`（缺起终点）。
  - "今天适合去图书馆吗" → `route` 澄清（缺起点 + 图书馆歧义）；"图书馆天气怎么样" → `weather`（无路线信号，单个地点不当作起终点）。
- **槽位**：按"从/由/自/我在/到/去/往/回/怎么走/出发"判定起终点，不靠出现顺序；"明天早上8点前到学海楼，从爱特楼出发"可正确分出 origin=爱特楼、dest=学海楼。
- **时间**：
  - `今天/明天/后天` + `凌晨/早上/上午/中午/下午/傍晚/晚上` + `H点/H点半/H点M分/H:MM`（中文数字/全角/冒号均可）；`现在/马上/立刻`；`X分钟后/半小时后/X小时后`；`今晚/明晚/明早` 隐含时段；`8点出发`→`depart_at`；`8点(之前/以前/前)(要)到/赶到/到达`→`arrive_by`；裸时刻（如"8点半"）按 `depart_at` 并 note；未提时间 → `depart_now` + note。
  - 无日期且目标时刻已过 → 顺延**明天**并 note（如 20:26 说"八点前到"→ 次日 08:00）。
  - 明确"今天"且已过 → `time_in_past_today=true`，`time` 保留今天（**不**改明天），`needs_confirmation=true`，chat 返回 `need_clarification` 并问"要查明天吗？"。
  - 明天/后天用 `now` 的本地日期（+08:00）。
- **偏好**：最快→`fastest`；少走路/不想走/近一点→`least_walk`；少换乘/直达→`least_transfer`；多个只取第一个并 note。
- **方式**：`只走路/步行过去/纯步行/不坐车/不坐叮叮车/…`→`include_modes=["walk"]`（先判"只走路"，"不坐叮叮车"不会被误判成坐车）；
  `只坐车/坐叮叮车/坐校车/只坐校园巴士/…`→`["campus_bus"]`；缺省两者。
- **天气目标**：`weather_target.date` 按 今天/明天/后天；`at` = 指定时刻 / "现在"→now / `depart_now`→now / `arrive_by`→deadline / `depart_at`→出发时刻；
  未指定时刻的**未来日期**天气问句（"明天会下雨吗"）`at` 取当天 **08:00**（不代表出发），`at_specified=false`；"明天下午"→14:00、"明晚"→19:00 等时段默认。
- **歧义组**来自图顶层 `ambiguous_aliases`：`博学楼`→博学主/东/西/北楼；`图书馆`→南湖/马房山/西院图书馆；`教学楼`→6 个教学楼。
  歧义别名仍给一个默认 `node_id`（第一候选），但 `ambiguous` 非空 → 必然先澄清。
- `weather_target.at` 在 route 中即注入天气的 `valid_at`。

## 天气（weather_client / weather_reply）

- 接口：`https://api.open-meteo.com/v1/forecast`（`current=…`、`hourly=…`、`daily=…`、`forecast_days=4`、`timezone=Asia/Shanghai`）；
  空气质量可选：`https://air-quality-api.open-meteo.com/v1/air-quality`（`current=pm2_5,us_aqi` + `hourly=us_aqi,pm2_5` 做逐时 AQI），失败只让 `aqi=null`，不阻断。
- 字段名：`current/hourly` 均为 **`weather_code`**（旧版 `weathercode` 是坑；兼容读取但请求只用 `weather_code`）。
- WMO→`condition`/`label` 见 `weather_client.WMO_CONDITION` / `WMO_LABEL`（按规范 §5.1；56/57 标"冻雨"；未知 code → `cloudy`/"未知天气"，不 500）。
- `snapshot_for(date, at_iso)` 返回**契约 weather 对象**（15 字段）：`valid_at, condition, label, temperature_c, feels_like_c, precipitation_probability, precipitation_mm, wind_speed_kmh, wind_direction_deg, humidity, uv_index, aqi, source, fetched_at, is_forecast`。
  - `valid_at` = 用户问的那个时刻（不是接口 `current.time`）；`fetched_at` = 取数时刻；`source="open-meteo"`。
  - 选源：`date` 是今天且 `at <= now+30min` → `current`（`is_forecast=false`，降水概率/UV 从同小时预报借）；否则用当天对应整点 `hourly`（`YYYY-MM-DDTHH:00`，`is_forecast=true`）。
  - 日期超出 4 天预报 → `WeatherError`（不编造）。
- `get_day_report(date)`：`date/day_label(今天|明天|后天|周X)/weekday/weekday_label/condition/label/temperature_min_c/max_c/feels_like_min_c/max_c/precipitation_probability/precipitation_mm/wind_speed_kmh/wind_direction_deg/wind_direction_label/wind_level/humidity/uv_index/aqi/aqi_label/sunrise/sunset/periods(早上/下午/晚上)/hourly(24h 明细)/current(仅今天)/source/fetched_at/is_forecast/location`。
- 缓存：forecast 与 AQI 各 10 分钟（`monotonic` 计时，可注入时钟测试）；`clear_cache()`；线程锁保护。
- 失败：超时/DNS/非 200/非 JSON/缺 `hourly`/接口 `error` → 抛 `WeatherError`；`chat` 捕获后照常规划并按晴好估算。
- `weather_advice(weather, report=None)` 规则（最多 3 条，去重）：
  rain/heavy_rain/thunderstorm→带伞+防滑+优先坐车；drizzle→带伞/防水外套；snow→防滑保暖+优先坐车；fog→能见度；
  体感/最高温≥33→防晒补水少走路（≥30 偏热）；体感/最低温≤2→保暖（≤8 偏冷）；uv≥6→防晒；aqi≥151→减少户外（101–150 敏感人群）；
  wind≥30→防风；非雨但降水概率≥60→带伞；低降水概率（<20%）→"一般不用特意带伞"（最低优先级）。
- 天气回复 `render_report(report, snapshot=None, at_specified=False)`：武汉 · 日次（M月D日）+ 天气 + 温度范围 + 体感 + 降水概率 + 风向风级 + 湿度 + UV + AQI（缺 AQI 则整段不提，来源也改称"天气预报接口"）+ 当前实况/所问时刻 + 早中晚分时 + 日出日落 + 建议 + 数据来源&获取时间 + "预报可能变化"声明。**无 AQI 不提 AQI。**

## 渲染（reply_renderer）

`render(response, *, weather=None, weather_report=None, weather_status="ok") -> {"text","mode","warnings"}`。
`mode`：`template`（正常）/ `template-fallback`（校验失败退回极简事实模板，`warnings` 带问题）。`weather_status`：`ok|failed|disabled`（也接受默认）。

正常回复（`status=OK` 且有 journeys）按规范 9 段：

1. `天气：{label}（M月D日 HH:MM），{temp}℃，体感…，降水概率…%。对行程的影响：{response.weather.impacts}`。
   - 缺天气：`天气：未获取到天气，按晴好天气估算（实时天气获取失败 / 未启用天气查询）。`；天气建议给"出行前请自行确认天气"。
   - impacts 只用 `response.weather`；若 `walk_speed_factor != 1` 但 impacts 没提速度（如只有舒适度一项），**兜底**补 `{label}：步行速度 ×{factor}`（来自 response 字段，不编造）；impacts 为空 → `无天气调整`。
   - 天气缺失不会编温度/降水概率。
2. `【推荐】{title}：{HH:MM} 出发 → {HH:MM} 到，全程 {total} 分钟（步行 {walk} 分钟 / 候车 {wait} 分钟 / 乘车 {ride} 分钟），步行 {walk_m} 米。`（跨天显示"次日 HH:MM"；**不假设 best 是步行**）
3. `路线节点：{path.waypoints}`（缺失时用 legs from/to 相邻去重兜底）。
4. `分步导航：` 逐 leg：walk → `步行段 N：from → to，约 X 分钟、Y 米` + 每条 `steps[].instruction` 编号输出（无 steps 则兜底一句）；wait → `候车：{notes}`（如"在叮叮车·鉴湖站等 8 分钟，乘 07:40 鉴湖线（去行）"）；campus_bus → `乘车：乘{vehicle} {line_name}（{direction}）{minutes} 分钟，从{from}到{to}` + `说明：{notes}`。
5. 准时：
   - 有 `deadline`：safe → `准时信息：最晚 {latest} 出发，按 p90 估算能赶上（准时概率 92.2%；截止 08:00）。`；tight → `时间偏紧，最晚 {latest} 出发，按 p90 估算准时概率 72.0%（截止 08:00），建议尽早出发。`（不写"能赶上"）；late → `按当前条件预计会迟到（准时概率 0.0%）…最晚 … 出发才可能赶上 … 前到达`。
   - 无 deadline：`预计 {HH:MM} 到达。`
   - `on_time.assumptions` 非空 → `估算假设：…`（最多 3 条）。
   - **概率格式**：至少 1 位小数（`f"{p*100:.1f}%"`）；0.995→`99.5%`、0.949→`94.9%`、0.999→`99.9%`；**只有 `probability==1.0` 才显示 `100%`**，绝不把 0.995 四舍五入成 100%。0 → `0.0%`。
6. 备选 1–3 条（`journeys[1:4]`）：`- 备选：{title}，{dep}→{arr}，{total} 分钟，步行 {walk_m} 米；与推荐相比：{差异}。`
   - 差异完全由两条 `summary` 计算：快/慢 N 分钟、用时相同、多/少步行 N 米、步行距离相同、多/少候车 N 分钟、多/少乘车 N 次；**不写死"步行更省时"**。
   - 无备选：`备选路线：当前只找到这一条可行路线（纯步行/含乘车），没有其他备选。`；>3 条：`（另有 N 条备选未列出。）`
7. `为什么推荐：` 综合评分 + 五项 breakdown + "在 N 条候选中排第 1 / 唯一可行路线" + `score.reasons`（最多 3 条，如"乘 鉴湖线（去行）约 9 分钟…""已按小雨折算…"）；无 reasons 时用 summary 兜底。
8. `天气建议：…`；缺天气时给确认天气提示。
9. `数据说明：` `unverified_conditions`（步行估算 / 含人工估算路段 / 乘车时长与发班间隔假设 / 未含满载拒载；**不写死"纯步行 L1"**）+ 无实时车辆到站数据 + 图版本 + `confidence`（L0/L1…）+ 天气来源与获取时间（或"天气按晴好天气估算"）。

失败态（由 `status`/`error.code` 决定文案，均过校验）：
- `NO_ROUTE/DEADLINE_INFEASIBLE`（有 `fastest_partial`）：`未能按时到达：{message}` + `最快方案：…`（完整最快路线 + 路线节点 + 分步导航 + 准时信息）+ 提前出发建议；
- `NO_ROUTE/NO_EDGE`：`没有找到可行路线：{message}` + 提示 + 建议；
- `INVALID_REQUEST`：`无法规划这条路线：{message}` + 提示 + 建议；
- `PLANNER_ERROR`：`路线规划服务暂时不可用：{message}` + 稍后重试。
（失败态也会带天气行与数据说明。）

`validate_text(text, facts)`（`facts` 可传 `Facts` 或 response dict；传 dict 时无天气快照）检查：
- 禁用词：`保证 绝对 肯定能 一定能 准时到达 绝对方 必定 百分百 包准 铁定`（旧词保留 + 新词）；
- `HH:MM` 必须在事实包时间集合（response/天气/日报里出现过的时刻，含 leg notes、摘要、deadline/latest、valid_at/fetched_at 等）；
- 日期 `M月D日` / `YYYY-MM-DD` 必须能在事实包里找到；
- `N 分钟`/`N 米`/`N℃`/`N%`/`AQI N`/`紫外线指数 N`/`N 级`/`N 毫米` 的数字必须属于事实包（含 summary/legs/steps、备选差值、天气快照/日报的数值、on_time 概率换算值；差值由 summary 相减得到）；
- 图上地名（`all_aliases` 中长度≥3）与路名（`all_road_names` 长度≥2）出现在回复中时，必须在 response/天气事实里出现过（子串包含也算，如"南湖图书馆"含"图书馆"）；
- **允许 weather 的温度/体感/降水概率/湿度/UV/AQI/风级/日期等数字**（进入白名单）；不允许编造其他时间/地名/数字。
- 校验失败 → `_fallback()` 极简事实模板（标题+时间+全程+步行米数+路线节点+错误信息+天气缺失句+无实时声明），`mode="template-fallback"`，`warnings` 返回原问题（+ fallback 自检问题）。

## `chat.ask` 与 `/chat`

```python
from agent.chat import ask
result = ask("从爱特楼到博学主楼，八点前到", now=datetime(2026,12,20,7,0,tzinfo=TZ))
```
可注入：`graph`、`use_weather`、`weather_client`、`now`（datetime 或 ISO 字符串）、`planner`（测试 fake）。
`ask` 返回（`/chat` 直接返回它，HTTP 200；业务失败也 200 + stage，不 500）：

| 字段 | 说明 |
| --- | --- |
| `stage` | 见下表 |
| `intent` | `route` / `weather` |
| `reply` | 最终中文回复（normal route 已过 `validate_text`；夜间提示句在末尾） |
| `parsed` | `text_parser` 输出（`query` 不含 weather；`weather_target` 等） |
| `weather` | 注入规划器的天气快照（契约 weather）；失败/关闭/澄清时为 `null` |
| `weather_report` | 天气意图的当天日报；route 时为 `null` |
| `weather_status` | `ok` / `failed` / `disabled` / `not_requested` |
| `weather_error` | 天气失败原因（成功/关闭/未请求时 `null`） |
| `weather_used` | 规划器响应 `weather.provided` 且注入了快照（仅 route 成功结果有） |
| `weather_target` | 天气意图时回显 `parsed["weather_target"]` |
| `query` | 实际发给规划器的 request（含注入的 weather；澄清/天气意图为 `null`） |
| `response` | 规划器原始响应（未调用为 `null`） |
| `journeys` / `best_journey_id` / `error` | 透传规划器（NO_ROUTE/INVALID 时 `journeys=[]`、`best_journey_id=null`） |
| `render_mode` / `render_warnings` | 渲染模式 / 事实校验问题（空=通过） |
| `need_confirmation` / `clarify` | 澄清标记与 `{missing, ambiguous, time_in_past_today, same_place}` |
| `night_hint` | 夜间提示句或 `null`（见下） |

**stage 语义**：

| stage | 触发条件 | 说明 |
| --- | --- | --- |
| `ok` | `status=OK` 且有 journeys | 推荐+备选（天气可能 `failed`/`disabled`，看 `weather_status`；只要路线成功就是 `ok`） |
| `late` | `NO_ROUTE` 且 `error.code=DEADLINE_INFEASIBLE`（有 `fastest_partial`） | 最快也会迟到；回复给出最快方案与准时概率 |
| `no_route` | `NO_ROUTE` 其他（如 `NO_EDGE`） | 无候选 |
| `invalid_request` | `INVALID_REQUEST` | 如 deadline 已过（直接调规划器 / 今天已过被绕过澄清时） |
| `need_clarification` | `needs_confirmation(parsed)`：缺槽位/歧义/低置信/`time_in_past_today`/`same_place` | **不查天气、不调规划器**；`reply` 为反问（含"要查明天吗？"） |
| `weather_ok` | 天气意图成功 | 无路线；`journeys=[]`、`response=null` |
| `weather_error` | 天气意图取数失败 | 回复"未获取到天气数据…请稍后再试" |
| `weather_disabled` | 天气意图但 `use_weather=false` / `--no-weather` | 回复说明已关闭天气查询 |
| `error` | `PlannerError`（超时/无法启动/无输出/非法 JSON）或规划器响应格式异常/未知 status | `error={code,message}`；CLI 退出码 3 |

**夜间班车提示**（`night_hint`，加在 `reply` 末尾）：当
`parsed["query"]["time"]["mode"] == "depart_now"`、`response.journeys` 非空且**所有候选都不含 `campus_bus`**、且当前本地时间 **晚于 21:20**（叮叮车末班车时间，图里最晚 21:20；校园巴士更早收班）时，追加：
`当前已过班车运营时间（最晚班次 21:20），如需乘车请查明天或更早时段。`
判定只依赖 response 的 journeys 与当前时间，不编造班次；`depart_at`/`arrive_by` 查询不触发。

## HTTP API（web_service.py）

`TextIn`：`{"text": "...", "use_weather": true, "graph": null, "now": null}`（`text` 1–300 字；`now` 调试用 ISO 8601；`use_weather` 缺省 true）。
`QueryIn`：`{"query": {契约 PlannerRequest}, "graph": null}`。

| 方法/路径 | 说明 |
| --- | --- |
| `GET /health` | `{status, version, planner_backend, graph:{path,version,nodes,aliases_ready}, weather:{source,cache_ttl_seconds,timeout_seconds,endpoint}}` |
| `GET /weather?date=YYYY-MM-DD[&at=ISO]` | 成功 200：`{stage:"weather_ok", available:true, date, weather(快照), report(日报), source, fetched_at}`；缺省 `date`=今天；缺省 `at`：今天=现在、未来日期=08:00。失败/越界 503：`{stage:"weather_error", available:false, error:{code:"WEATHER_UNAVAILABLE", message}}` |
| `POST /nlu/parse` | `{...parsed, need_confirmation}`；`now` 非法 → 400 |
| `POST /plan` | 原样转发 `query` 给规划器（不查天气、不改写）；规划器进程失败 → 503 + `{schema_version,status:"PLANNER_ERROR",generated_at,error}` |
| `POST /chat` | 全链路，返回 `chat.ask` 结果（200；失败看 `stage`） |
| `GET /map` | 校园地图图层索引（`data/map/manifest.json`）：layers、bounds、署名、`no_api_key` 说明 |
| `GET /map/{layer}` | GeoJSON：`zones` / `roads` / `buildings` / `pois` / `hotspots`；未知图层 404 |
| `GET /map/preview` | 静态地图 PNG（`data/map/whut_campus_map.png`，2000×1500） |

```bash
curl -X POST http://127.0.0.1:8000/chat -H "Content-Type: application/json" \
  -d '{"text":"从爱特楼到博学主楼，八点前到"}'
curl -X POST http://127.0.0.1:8000/chat -H "Content-Type: application/json" \
  -d '{"text":"今天天气怎么样"}'
curl -X POST http://127.0.0.1:8000/chat -H "Content-Type: application/json" \
  -d '{"text":"从鉴湖爱特楼到学海楼怎么走","use_weather":false}'
curl "http://127.0.0.1:8000/weather?date=2026-12-20&at=2026-12-20T08:00:00%2B08:00"
curl -X POST http://127.0.0.1:8000/nlu/parse -H "Content-Type: application/json" \
  -d '{"text":"博学楼怎么走","now":"2026-12-20T07:00:00+08:00"}'
curl http://127.0.0.1:8000/map          # 图层索引
curl http://127.0.0.1:8000/map/pois     # 106 节点 + 7 校门（113 点；余区/徐东 5 点在静态图视野外）GeoJSON
curl -o campus.png http://127.0.0.1:8000/map/preview
```

> 地图数据（`data/map/`）由 `tools/build_campus_map.py` 从官方校园 GIS 快照 + OSM 生成，**不调用高德/百度 key**；
> 新增地点（食堂/宿舍/学院）来自官方 GIS，见 [docs/11-校园地图与地点扩展.md](../docs/11-校园地图与地点扩展.md)。`/map` 需要先生成过地图资产（仓库已提交）。

## 验收问句与时间语义（重要）

`data/graph.campus-mm.json` 的 **校园巴士只在周一至周五运营**（service_days: 周一–周四 + 周五；周末停运；慧园专线周一至周五），叮叮车最晚约 21:20 收班。这是数据事实，**智能体不会在周末/深夜假装有班车**。因此演示/验收请用合适的日期与时刻：

| 问句 | 说明 |
| --- | --- |
| `从鉴湖爱特楼到学海楼怎么走` | 纯步行（经工大路，404m/5min），不依赖班次；路线节点 `爱特楼 → 工大路 → 学海楼` |
| `明天早上8点前到学海楼，从爱特楼出发` | **明天日期**正确（以本机现在日期为准）；天气按明天 08:00 取；周日晚：步行/鉴湖线/西院线，**无校园巴士（正确）** |
| `从东院教四楼到管理学院，后天早上8点前到` | 后天=周一（以 2026-12-19 为今天时是 2026-12-21）→ 实测（雾天）：**校园巴士（去行）25 分钟、P=91.2% safe、best**；步行 46 分钟为备选；周末同样不会出现校巴 |
| `从鉴湖到马房山图书馆，明天早上8点前到` | 跨校区；周日有西院线等，周一有校园巴士；途经路名多（工大路/工大北路/武工路…） |
| `从爱特楼到博学主楼，八点前到` | 若"八点"已过，NLU 自动顺延明天（note）；若已说"今天"且已过 → 澄清；天气按目标时刻取 |
| `从南湖图书馆到西院图书馆，现在出发` | `depart_now`；深夜无班次时只有步行（正常）；白天/明天早上会有公交候选 |
| `下雨天从爱特楼到博学主楼怎么走`（注入雨中天气） | 回复含天气与影响；planner 会按天气缩放/打分（雨天可能推荐叮叮车）；晴朗无天气时可能推荐步行 → 推荐可不同 |
| `今天天气怎么样` / `明天会下雨吗` | 天气报告，无路线；后者日期=明天、`at=08:00`，天气注入按明天 |
| `博学楼怎么走` / `从图书馆到爱特楼` | 歧义反问（4 个博学楼 / 3 个图书馆），不查天气不规划 |
| `从爱特楼到爱特楼` | 澄清"起点和终点都是「爱特楼」"；直接 `/plan` 则由规划器返回 INVALID_REQUEST |
| `今天7点出发`（现在 07:00 之后） | `time_in_past_today=true` → `need_clarification`，问"今天 07:00 已经过了，要查明天 07:00 吗？"（不悄悄改明天） |
| `从东院教四楼到管理学院，现在出发` | 深夜班车已收班 → 只有步行 + 末尾提示"当前已过班车运营时间（最晚班次 21:20）…" |

注意：
- `--now` / `now` 注入不影响规划器的 `depart_now`（它按自己的当前时间）；确定性 e2e 请用 `arrive_by`/`depart_at`。
- 单测固定 `now=2026-12-20 07:00 +08:00`（周日）；"后天"相关测试用 `2026-12-19 23:30`（周六）验证后天=周一 2026-12-21。
- 本机真实 e2e 的输出取决于运行时的日期/时刻/天气/规划器版本；示例见交付说明。

### 真实全链路实测样例（2026-12-19 23:37–23:42；最终图 mtime 23:39:38 + 最终 exe mtime 23:40:38 + 真实 Open-Meteo）

以下为默认 `python -m agent.cli "<问句>"` 的实际关键行（完整回复还有分步导航、备选、为什么推荐、数据说明等，均已通过 `validate_text`，`render_warnings=[]`）：

1. `从鉴湖爱特楼到学海楼怎么走`（`depart_now`，纯步行）：

```
天气：晴（12月19日 23:37），-0.2℃，体感 -4.5℃，降水概率 0%。对行程的影响：晴：步行速度 ×0.95；晴：步行/候车计入舒适度惩罚。
【推荐】步行 · 经工大路：23:37 出发 → 23:42 到，全程 5 分钟（步行 5 分钟 / 候车 0 分钟 / 乘车 0 分钟），步行 404 米。
路线节点：爱特楼 → 工大路 → 学海楼。
...（2 条 steps：校内道路 156 米（27 米接入 + 129 米）→ 工大路 248 米；总 404 米）
预计 23:42 到达。
备选路线：当前只找到这一条可行路线（纯步行），没有其他备选。
...
当前已过班车运营时间（最晚班次 21:20），如需乘车请查明天或更早时段。
```

2. `从爱特楼到博学主楼，明天早上8点前到`（`arrive_by`，天气按明天 08:00 取；晴、低温）：

```
天气：晴（12月20日 08:00），-2℃，体感 -5.5℃，降水概率 0%。对行程的影响：晴：步行速度 ×0.95；晴：步行/候车计入舒适度惩罚。
【推荐】步行 · 经地下通道：07:36 出发 → 07:54 到，全程 18 分钟（步行 18 分钟 / 候车 0 分钟 / 乘车 0 分钟），步行 1179 米。
路线节点：爱特楼 → 地下通道 → 南湖地下通道 → 博学路 → 博学主楼。
...（8 条 steps）...
准时信息：最晚 07:36 出发，按 p90 估算能赶上（准时概率 99.5%；截止 08:00）。
- 备选：叮叮车 · 鉴湖线（去行），07:29→07:51，22 分钟，步行 501 米；与推荐相比：比推荐慢 4 分钟、少步行 678 米、多候车 8 分钟、多乘车 1 次。
```

3. `从东院教四楼到管理学院，后天早上8点前到`（`arrive_by`，后天=周一；雾天）：

```
天气：雾（12月21日 08:00），-1.3℃，体感 -4.3℃，降水概率 0%。对行程的影响：雾：步行速度 ×0.85；雾：上车后乘车时间 +1 分钟；雾：步行/候车计入舒适度惩罚。
【推荐】校园巴士（去行）：07:32 出发 → 07:57 到，全程 25 分钟（步行 2 分钟 / 候车 7 分钟 / 乘车 16 分钟），步行 93 米。
路线节点：东院教四楼（弘毅楼） → 东院教四楼站 → 管理学院站 → 管理学院楼。
...（步行段1 58 米 → 候车：在东院教四楼站等 7 分钟，乘 07:40 校园巴士（去行）→ 乘校园巴士（去行）16 分钟 → 步行段2 35 米："从校园巴士·管理学院站出发，沿站前步道向西北步行约 35 米到达管理学院楼"）...
准时信息：最晚 07:32 出发，按 p90 估算能赶上（准时概率 91.2%；截止 08:00）。
- 备选：步行 · 经桂竹园北路，06:58→07:44，46 分钟，步行 3717 米；与推荐相比：比推荐慢 21 分钟、多步行 3624 米、少候车 7 分钟、少乘车 1 次。
```

4. 雨天 fixture 注入 + 真实 exe（`下雨天从爱特楼到博学主楼，明天早上8点前到`，小雨 8.4℃/体感 5.6℃）：
   `best = 叮叮车 · 鉴湖线（去行）`，23 分钟，P=92.1%；备选 `步行 · 经地下通道` 16 分钟（P=99.5%）、`叮叮车 · 西院线（去行）` 22 分钟；回复含 `对行程的影响：小雨：步行速度 ×0.85；…`。
   即同一 OD 晴天/低温推荐步行、雨天推荐叮叮车（由 planner 按天气折算/打分决定，agent 不干预候选排序）。

## 已知限制 / 取舍

- 天气是 Open-Meteo 网格预报（非校园实测），AQI 用 `us_aqi` 近似展示并按中国档位标注；预报可能变化，回复已声明。
- 天气问句只答"武汉/武汉理工大学"当天/未来 4 天，不按单个校区/楼栋细分；"图书馆天气怎么样"按全校天气答（单个地点不当作路线起终点）。
- 今天且时刻已过："今天" → 澄清（不自动顺延）；无日期 → 自动顺延明天并 note（保留旧行为）。两者都写入 `notes`。
- `weather_target.at` 只代表取天气快照的时刻；整个行程按规范用同一快照（planner 决定如何折算）。
- `why` 的评分与 `reasons` 原样来自规划器；渲染器只做事实复述与备选差值计算（差值由 summary 相减，不写死方向）。
- 禁用词检测按字面；为避免误伤，文案不使用"保证/绝对/肯定能/准时到达"等措辞，也不承诺"准时到达"，只说"按 p90 估算能赶上（准时概率 X%）"。
- `validate_text` 的地名/路名白名单来自图；图外自造的小地名无法穷举检测，靠模板化渲染兜底。
- 要求 Python 3.10+；Web 服务依赖 `fastapi/uvicorn/pydantic`（未装时 Web 单测自动跳过，其余全跑）。
