# 并发承载与过载恢复验收（Ticket 08）

本文记录独立 Java 仓移植前的工具行为和历史验收，不代表团队版已完成压测。团队版测试和启动见 [README](../README.md)；实际容量须使用当前配套程序、地图及环境重新验证。

## 07C 工具增量：受限执行事件（Python 端，非正式压测结论）

`--execution-events` 必须同时指定 `--passive-readiness`，默认关闭；旧包继续不传此开关。
只有工具自启的回环 JVM 会收到 `-Dwut.planner.executionEvidence=true`（位于 `-jar` 前）。
每个 JVM 的 `cwd` 与 `java.io.tmpdir` 指向同一个新建的私有临时目录，实例间不复用。
关闭并等待该 JVM 退出后，读取固定 `planner-events.csv`，并在私有 `server.log` 核对唯一一行 `WUT_PLANNER_EVIDENCE_OK,<总事件数>`。只有文件关闭成功且写任务在关闭预算内完成，调用方才确认；确认行可能先于调用方检查截止或中断而被写出，故必须在该行之后再看到唯一一条 `PlannerCli` 的 `planner lifecycle=CLOSED close_ms=…`（在 `evidence.finish()` 成功返回后记录，耗时须小于默认 6000 ms）。关闭日志被禁用、格式不符或截断均不能通过，仅有 CSV 尾标、确认行或正常退出码也不能通过。没有事件 HTTP 接口或任意导出路径参数。
读取后只保留字段白名单结构化事件，原文件随私有目录删除，不复制进报告。

遵循冻结的 07C CSV 衔接格式：ASCII/LF、固定八列标题、每行八列、末行 `END,<总事件数>` 并换行；
最多 32768 事件，Python 限制 CSV 和私有日志各不超过 8 MiB；只读本用户的普通单链接文件，不跟随符号链接，
不阻塞读取 FIFO。拒绝缺失、截断、溢出、非法文本、序号缺口或倒序时钟；错误只报告固定说明，
不保存原始异常文本、路径、地点、HTTP ID 或原文件内容。仅 ADMITTED 分配从 1 连续递增的租约编号，
后续 STARTED/FINISHED/RELEASED 引用同一租约；REJECTED 的租约编号必须是 0，不占用名额或消耗编号。
工具单测通过不代表跨语言导出或正式容量已验收。

`planner_events.py` 从每实例零状态重放：按发压顺序以 ADMITTED+REJECTED 数切分轮次，
追踪旧轮租约直到实际释放，不把最后一次准入当作排空。核对 FIFO、单次终态/释放、真实计数与
occupied ≤10 / waiting ≤9 / executing ≤1；逐轮报告三个峰值、请求数、终态分类和 `final_zero`。
50 路可以复用席位而成功超过 10；周期资源采样即使错过短轮，也不能代替事件证明。
每轮事件终态数量须和实际 HTTP 客户端分类一致（如 200 有路/正常无路均对应 success，
503 PLANNER_UNAVAILABLE 对应 unavailable，502 PLANNER_INVALID_RESPONSE 对应 invalid_response，
504 对应 timeout，503 PLANNER_INTERRUPTED 对应 cancelled）；传输超时不冒充服务端 timeout。

`fault_recovery` 前的 `after_idle_crash` 只有一次观察，作为额外单请求片段重放和展示，
不混入恢复成功查询的样本数/吞吐。观察允许真实 200 成功、503 不可用或 502 坏响应；
不可用既可来自零占额 REJECTED，也可来自已接纳租约的 unavailable 终态。
已只读核对当前调用链：RouteQuery 在目录不可用时会在执行器前短路；PlannerCli 也可在分配席位前拒绝。
HTTP 503 本身不能证明拿过席位；若 HTTP 有观察而完整导出中没有相应事件，门禁阻塞，
不会补造 ADMITTED 或 REJECTED。该情况须由 Java 导出衔接复核，不自行扩大冻结协议。

报告顶层 `execution_events: true` 表示本次要求采集；每实例存已校验的同名结构化事件列表。
`finalize` 每次从原始结构化事件重新计算门禁和逐轮峰值，不信任旧摘要或调用方的 true 检查标记。
JSON、HTML 可见表格及 HTML 内嵌 JSON 使用同一份重算结果。
无开关的旧运行显示 `summary.execution_events.status=not_established`，不能宣称有事件容量证据，
但不因该能力差异阻断原有同工具稳态比较；原固定/动态、场景、地图、工具及就绪协议比较门禁均保留。
工具身份摘要纳入新增核心文件 `planner_events.py`；旧工具产生的数据仍不可混用。

仅获授权后，给新版原有动态/固定命令追加 `--passive-readiness --execution-events` 采集。
本次验证入口为定向 `test_execution_event*.py` 以及全套 Python unittest；未运行 Maven 或正式压测。
全套会执行原有两个独立 JVM/NMT 资源探针，它们不是业务 Java 构建或正式负载。

---

## 06 工具增量：显式被动就绪（当前复测入口）

以下是工具行为说明，**不是 06 真机压测通过结论**。下文 Ticket 08 数值与结论为历史记录。
本次仅执行 Python 工具测试；没有构建、运行真实 Java/C++ 或正式发压。

- 不传 `--passive-readiness`：完全保留 05 的监听就绪、独立冷测与首轮调度、
  故障后首查必须 503/502 的严格行为；不访问 health，不增加算路探针或预热。
  监听不代表规划就绪，旧版首查仍包含懒启动。
- 传 `--passive-readiness`：只访问 `GET /api/v1/health` 观察就绪。HTTP 必须 200；
  `applicationLive`、`dataReady`、`plannerReady` 必须是 JSON 布尔；`graphVersion` 为当前图或 null；
  本工具固定运行常驻模式，要求 `mode=persistent`，不接受 CLI 冒充真实握手。
  `state` 为大写状态，`handshakeMs` 为非负整数毫秒或 null；进入就绪必须三个布尔均为 true、
  图版本匹配、`state=READY` 且握手耗时非 null。缺字段、错误类型、版本错配或矛盾就绪立即失败。
  健康协议本身允许 CLI，但它只报告前置条件，不适用于本常驻负载验收。
- 每个独立冷测实例分别保留监听时间、真实目录 HTTP 可用时间、真实载图握手耗时、
  从启动至观察到规划就绪的时间与首次真实查询。目录时间与握手时间不是同一量：
  `handshakeMs` 是服务端实际握手持续时间，`planner_ready_ms` 是客户端启动后观察时间（含轮询误差）。
  目录先独立检查，轮询最多 30 秒，单次健康 HTTP 最多 5 秒且不越总期限。
- 另一个全新实例在健康信号就绪后立即放行首轮 10 路，前面只有 health GET，
  没有单路算路探针、并发预热或准备查询；10/10 成功门槛不变。
  资源采样从监听前开始，一直覆盖目录与被动就绪等待，不在监听时提前结束。
- 被动模式故障轮从采样开始后杀死已核验归属的空闲 worker，并用保留的 pidfd 确认旧进程退出。
  只发一次故障观察查询，允许真实成功、503 `PLANNER_UNAVAILABLE` 或 502 `PLANNER_INVALID_RESPONSE`；
  不允许忙、超时、断连、假 200 或其它错误。然后仅轮询健康，确认新的唯一 worker 身份及真实握手就绪，
  再发一条明确单列的恢复查询并完成真实业务响应校验。两条请求分别保留，不是自动重发；
  HTTP 客户端无重试。旧进程退出、新进程就绪、恢复查询、原有进程/采样/关闭/清理检查均不得缺漏。
- 保持只启动本工具的回环实例、过滤环境、独立临时目录、pidfd 归属保护、脱敏报告、
  独占新输出文件及中断证据保留。工具不写请求正文、完整行程、凭据或个人路径。

### 旧新版同工具比较

先冻结同一新版脚本、C++ 二进制、地图、环境、档位、负载及有效的北京时间整分钟固定到达时刻。
串行采集旧包（无开关）与新包（有开关），例如以下命令仅供获授权后实际复测：

```bash
python3 scripts/check-planner-load.py --jar OLD.jar --revision OLD_FULL_SHA \
  --profile quick --fixed-arrival FUTURE_BEIJING_MINUTE --output LOCAL/old-fixed.json
python3 scripts/check-planner-load.py --jar NEW.jar --revision NEW_FULL_SHA \
  --profile quick --fixed-arrival FUTURE_BEIJING_MINUTE --passive-readiness \
  --baseline LOCAL/old-fixed.json --output LOCAL/new-fixed.json
```

`FUTURE_BEIJING_MINUTE` 必须替换为两次采集开始均有效、未来 2–72 小时的相同 `+08:00` 到达时刻。
不能混用旧工具已采数据；窗口过期重采整个对照组。动态档仍须另外执行，不能被固定档替代。

跨就绪协议的相对判定只覆盖原有可比的 burst/steady/soak 成功 P95、有效吞吐及稳态 RSS；
固定档仍须相同到达时刻，动态档仍沿用原有的北京时间窗口、工作量和候选结果可比检查，
不因就绪协议不同而无条件跳过动态稳态比较。固定/动态不能混比，环境、工具摘要、地图、
请求构成、候选及固定档路线指纹原检查全部保留。
JSON/HTML 明确标记 `startup_comparison.status=not_comparable`：监听、握手、规划就绪、
首查/首轮 10 路都不是同口径启动对照，不纳入跨协议相对通过结论。
首次建立 06 启动项没有旧版等价基线，不能伪报相对通过。
同为被动协议时，监听、规划就绪及握手耗时仍按启动增长 15% 预警/30% 阻塞；零基线不可判定。
动态窗口不匹配、工作量/候选不匹配仍不可比；同窗口动态稳态恶化仍按原相对阈值阻塞。
绝对门槛不变：单路 P95 ≤200 ms、10 路 P95 ≤1 s、
每次满载拒绝 ≤500 ms、规划预算 5 s、首轮 10/10；相对通过不能覆盖绝对失败。
跨协议可比稳态通过不等于不可比启动项已获验证，更不等于 06 完整验收通过。

Python 测试中 `test_planner_resources` 的两个 JVM/NMT 测试会启动真实 Java，
“仅 Python、不运行真实程序”场景必须明确排除这两项并记录未验证，不用缺少 JDK 冒充通过。

---


## Ticket 08 历史结果与限制

移植前的旧脚本曾在 WSL2、0.5 图和当时配对的 Java/C++ 版本上测得：预热后 10 路均成功（P95 115.4 ms），50 路为 10 成功、40 繁忙（最大繁忙延迟 52.3 ms），恢复查询成功，应用退出后受管进程数为零。该轮采用单请求预热、固定 10+40 断言和 1 秒拒绝门槛，不能作为当前脚本或团队版的验收结论。

当时调查发现逐请求启动并重复加载图在并发下成本较高，故改为单常驻 worker 串行处理；并发请求数不是进程池大小。换机器、图或规划程序须重新测量。采样可能漏掉瞬时峰值，临时目录检查不代表全盘审计；不可杀进程及 `/proc` 失效未实机注入。历史测试所用版本与条件见[独立 Java 仓历史验收](java-architecture-acceptance.md)；团队测试和启动见 [README](../README.md)。
