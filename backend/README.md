# Java 后端：手动路线查询

前端用地点 ID 和时间发起查询，Java 校验输入并调用常驻 C++ 规划器。地点和路线使用同一张地图。这个模块不提供 H5 页面，也不代理 Python 的 `/chat`、天气或登录服务。现有前端不会因加入本目录自动切换接口。

## Windows 快速启动（Docker Desktop）

安装并启动 Docker Desktop，选择 Linux 容器（推荐 WSL 2 引擎）。使用包含根目录 `compose.yaml` 的分支，在仓库根目录打开 PowerShell。无需另装 JDK、Maven、CMake 或 Linux 发行版内的开发工具。首次构建需要联网下载镜像、Ubuntu 软件包和 Maven 依赖。

```powershell
docker compose up -d --build --wait --wait-timeout 90
```

命令会构建 Java、C++ 并打包当前地图。`--wait` 等待目录和规划器均就绪，90 秒是启动等待上限，不含首次构建耗时。检查和发起一次真实查询：

```powershell
$base = 'http://127.0.0.1:8080'
Invoke-RestMethod "$base/api/v1/health"
(Invoke-RestMethod "$base/api/v1/places").places.Count
$body = @{ originId='jh_aite'; destinationId='jh_xuehai'; timeMode='depart_now'; timeValue=$null }
$r = Invoke-RestMethod -Method Post -Uri "$base/api/v1/route-queries" -ContentType 'application/json' -Body ($body | ConvertTo-Json)
$r | Select-Object status, graphVersion, best_journey_id
```

预期 `plannerReady=True`、`state=READY`，当前地图 106 个地点，查询返回 `OK` 和推荐 ID。这里只提供 API，打开根地址 `/` 不会显示地图。端口只绑定本机，手机或另一台电脑不能共用此地址。

- 启动失败：先用 `docker compose ps -a` 和 `docker compose logs --tail 80 backend` 查看原因。确认 Docker Desktop 引擎已启动、8080 空闲、Compose 支持 `--wait`。不要同时启动下面的本地 Java 实例。
- 更新后端、规划器或地图后，重新执行上面的启动命令。无需在 Windows 设置 `WUT_PLANNER_*` 环境变量。
- 结束联调：在同一目录执行 `docker compose down`，移除本项目的容器和网络，保留构建缓存。

## Linux / WSL2 源码启动（不用 Docker）

使用 Linux 或 WSL2（普通用户、可读 `/proc`、`/usr/bin/setsid`），准备 CMake、C++17 编译器、JDK 21 和 Maven。Java 编译目标为 17。首次 Maven 构建需要能下载依赖。使用本分支的 C++ 源码，不要复用不支持 `--serve` 的旧程序。Java 启动规划器时不继承 `LD_LIBRARY_PATH`，请在目标 Linux 环境本地编译并确保运行库在系统默认搜索路径中。现有 Render 镜像不运行这个 Java 服务。

```bash
cmake -S planner-cpp -B planner-cpp/build -DCMAKE_BUILD_TYPE=Release
cmake --build planner-cpp/build -j 4
export WUT_PLANNER_EXE="$PWD/planner-cpp/build/planner_cli"
export WUT_PLANNER_GRAPH="$PWD/data/graph.campus-mm.json"
mvn -ntp -f backend/pom.xml -DskipTests package
java -Xmx1024m -jar backend/target/wut-commute-brain-0.0.1-SNAPSHOT.jar --server.address=127.0.0.1 --server.port=8080
```

上面是本机联调启动，不是测试命令。常驻进程异步握手，HTTP 端口开放不等于已就绪。另开终端检查：

```bash
base=http://127.0.0.1:8080
curl -sS "$base/api/v1/health"
curl -sS "$base/api/v1/places"
curl -i "$base/api/v1/route-queries" -H 'Content-Type: application/json' \
  -d '{"originId":"jh_aite","destinationId":"jh_xuehai","timeMode":"depart_now","timeValue":null}'
```

确认 `dataReady` 和 `plannerReady` 均为 `true`、`state` 为 `READY`。当前图为 `campus-mm-0.6`，目录有 106 个地点。示例应返回 HTTP 200、`status: OK`，`best_journey_id` 对应 `journeys` 中的一项。用 Ctrl+C 关闭 Java；不要另起常驻进程。若长期未就绪，先检查两个环境变量的绝对路径、执行权限和图版本；换图后需重启。

## 前端切换

浏览器开发时可把下列路径通过前端开发服务器同源代理到 Java。不要把 Python 的整个 API 地址直接替换为 Java 地址。新查询使用 `v1`，不是旧的 `/api/route-queries`，也不直接发送 C++ 的 v0.2 报文。

| 方法与路径 | 用法 |
|---|---|
| `GET /api/v1/health` | HTTP 200 表示能读取状态；以布尔字段判断是否可查。不会触发算路。 |
| `GET /api/v1/places` | 读取 `graphVersion` 和 `places[]`（`id`、`name`、`campus`）。选择地点用 `id`，不要按名称猜测。 |
| `POST /api/v1/route-queries` | JSON 只接受示例中的四个字段，起终点必须不同。现在出发用 `depart_now` 和 `null`；指定到达用 `arrive_by` 和带 `+08:00` 的 ISO 时间，须晚于当前时刻且不超过 72 小时。 |

生成两小时后的到达时间并查询（GNU date，沿用上面的 `base`）：

```bash
arrival=$(TZ=Asia/Shanghai date -d '+2 hours' '+%Y-%m-%dT%H:%M:00+08:00')
curl -i "$base/api/v1/route-queries" -H 'Content-Type: application/json' \
  -d "{\"originId\":\"jh_aite\",\"destinationId\":\"jh_xuehai\",\"timeMode\":\"arrive_by\",\"timeValue\":\"$arrival\"}"
```

- `200 OK` 且 `status=OK`：用 `best_journey_id` 匹配 `journey_id`，展示 `summary`、`legs` 及可用的 `on_time`；未知费用不要当成 0。
- `200` 且 `status=NO_ROUTE`：`journeys` 为空，没有推荐。`error.code` 为 `NO_EDGE` 或 `DEADLINE_INFEASIBLE`；有 `fastest_partial` 时只能作为参考。
- `400` 输入有误；`502` 规划响应异常；`503` 繁忙、准备中或不可用；`504` 超时。按 `code` 区分，展示 `message`，排查用 `requestId`。不要自动重复提交。两个查询入口共享 10 个名额，排队和执行共用 5 秒预算。

## 完整回归（不是启动前提）

在仓库根目录、已构建 C++ 并设置 `WUT_PLANNER_EXE` 的终端执行。需要完整 Git 历史、Python 3（含 `/usr/bin/python3`，验证环境为 3.14）、JDK、Maven。旧图只用于兼容性测试，从本仓历史提取到临时目录，不覆盖当前图。子 shell 退出后运行配置不变。

```bash
(
  set -e
  tmp=$(mktemp -d)
  trap 'rm -f "$tmp/graph-05.json"; rmdir "$tmp"' EXIT
  git show 68aab118e58c3b751136e022f22c559348c7e8e2:data/graph.campus-mm.json > "$tmp/graph-05.json"
  export WUT_PLANNER_GRAPH="$tmp/graph-05.json"
  export WUT_PLANNER_GRAPH_06="$PWD/data/graph.campus-mm.json"
  cd backend
  mvn -ntp clean verify
  python3 -B -m unittest discover -s scripts -p 'test_*.py'
)
```

进一步阅读：[地图](docs/map-snapshot.md) · [协议](docs/planner-protocol.md) · [进程与配置](docs/planner-lifecycle.md) · [执行与故障](docs/planner-execution.md) · [压测](docs/load-validation.md) · [迁入前历史验收](docs/java-architecture-acceptance.md)。
