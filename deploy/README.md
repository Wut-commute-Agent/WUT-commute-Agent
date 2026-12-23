# 部署：GitHub Pages（前端）+ Render（AGENT 后端）

目标：把 H5 前端发布为公开静态站，把 Python agent 发布为公网 HTTPS 接口。仓库不引入新的运行时依赖，也不修改 `agent/**` 源码；`deploy/agent_server.py` 只是 Render 的部署包装层。

```text
浏览器
  │  https://wut-commute-agent.github.io/WUT-commute-Agent/
  ▼
GitHub Pages（frontend/dist/build/h5）
  │  HTTPS + CORS，直接调用
  ▼
Render Docker Web Service（deploy/agent_server.py）
  ├─ agent.web_service.app（FastAPI：/health /chat /plan /map ...）
  ├─ C++ planner_cli（Docker 多阶段构建）
  └─ data/graph.campus-mm.json + data/map
```

- 后端不需要高德/百度/LLM key；只有天气查询需要出网访问 `api.open-meteo.com`（无网络时 `use_weather=false` 仍可规划）。
- Render 免费实例 15 分钟无流量会休眠，冷启动约 30–60 秒（曾测得约 50 秒）；前端 `/chat` 超时已放宽到 120 秒，首次提问请耐心等待。

## 1. Render 后端（需要 Render 账号）

### 方式 A：Blueprint（推荐，分支合入 main 后）

1. 先把 `feat/frontend-h5` 合并到 `main`（`render.yaml` 跟踪 `branch: main`）。
2. Render Dashboard → **New → Blueprint** → 连接 `Wut-commute-Agent/WUT-commute-Agent`。
3. Render 读取根目录 `render.yaml`，创建免费 Docker Web Service `wut-commute-agent-api`：
   - Region：`singapore`
   - Runtime：Docker，Dockerfile `deploy/Dockerfile`，构建上下文为仓库根
   - Health Check Path：`/health`
   - 环境变量：`PLANNER_GRAPH=/app/data/graph.campus-mm.json`、`AGENT_CORS_ORIGINS=*`
4. 等待构建完成，打开 `https://<service>.onrender.com/health`，应返回 `status: ok`、`planner_backend: planner_cli ...`、图版本 `campus-mm-0.5`。

> 如果服务名被占用，Render 会生成带后缀的地址；以 Dashboard 显示的实际地址为准。  
> `AGENT_CORS_ORIGINS` 默认 `*`；上线稳定后可在 Render 环境变量里改成 `https://wut-commute-agent.github.io`（多个来源用英文逗号分隔）。

### 方式 B：分支未合入 main 时手动建服务

Render Dashboard → **New → Web Service** → 连接仓库 → Branch 选 `feat/frontend-h5` → Runtime **Docker**：

- Dockerfile Path：`./deploy/Dockerfile`
- Docker Build Context：`.`（仓库根）
- Plan：Free；Region：Singapore
- Health Check Path：`/health`
- 环境变量同上

### 本地验证包装层（可选）

```powershell
# 仓库根目录；需要先 pip install -r agent/requirements.txt
python -m deploy.agent_server
# 另开终端
curl http://127.0.0.1:8000/health
```

镜像本身是多阶段构建：`gcc:13-bookworm` 编译 `planner-cpp` 的 `planner_cli`，`python:3.12-slim-bookworm` 只保留 Python agent、规划器二进制、图/地图数据和 `deploy/`。本机没有 Docker 时无法本地构建镜像，但 Render 会执行同样的 `docker build`。

## 2. GitHub Pages 前端（需要仓库管理员开启 Pages）

前端 workflow：`.github/workflows/deploy-pages.yml`，push 到 `main`（且改动涉及 `frontend/**` 或 workflow）时自动构建并发布；也可在 Actions 页手动 `workflow_dispatch`。

1. **管理员** 打开仓库 Settings → Pages → Build and deployment → Source 选择 **GitHub Actions**（这是组织仓库权限，当前贡献者账号无法代开）。
2. 仓库 Settings → Secrets and variables → Actions → **Variables**（不是 Secrets）新增：
   - `VITE_AGENT_API` = `https://<render-service>.onrender.com`（完整 HTTPS，无尾斜杠；以 Render 实际地址为准）
   - `VITE_DEFAULT_SOURCE` = `agent`（不设置则默认仍为离线 MOCK）
   - `VITE_BASE` 不需要设置，workflow 会自动使用 `/<仓库名>/`
3. 触发 workflow（push main 或 Actions → Deploy frontend to GitHub Pages → Run workflow）。
4. 打开 `https://wut-commute-agent.github.io/WUT-commute-Agent/`；右上角可切 `MOCK / AGENT`，切到 AGENT 后应显示在线；首次请求需等免费实例唤醒。

### 临时预览（分支尚未合并时）

仓库已有 `gh-pages` 分支（之前构建的 H5 产物，默认 MOCK）。管理员可在 Settings → Pages 选择 **Deploy from a branch → gh-pages / (root)** 先获得一个可访问地址；该分支不会自动随 `main` 更新，正式使用请走上面的 GitHub Actions 方式并把 Pages Source 切到 GitHub Actions。

### 本地构建生产包

```powershell
cd frontend
$env:VITE_BASE = '/WUT-commute-Agent/'
$env:VITE_AGENT_API = 'https://<render-service>.onrender.com'
$env:VITE_DEFAULT_SOURCE = 'agent'
npm.cmd run type-check
npm.cmd run build:h5
# 产物：frontend/dist/build/h5/
```

## 3. 验证清单

- `GET https://<render-service>.onrender.com/health` 返回 200，`status` 为 `ok`，`planner_backend` 显示 `planner_cli`（说明 C++ 规划器构建成功）。
- 在 Pages 页面切到 AGENT 后，浏览器 Network 里 `/health`、`/chat` 无 CORS 报错；提问“从爱特楼到博学主楼，晚上7点前到”返回路线卡。
- 天气问题能返回 `weather_ok`（后端需能访问 `api.open-meteo.com`）。
- 若 AGENT 状态离线：先确认 Render 服务处于 Live（免费实例可能正在冷启动），刷新页面重试；Chrome/Edge 可从 Problems/Network 看是否为 CORS 来源配置问题。
- 页面默认 MOCK 仍可用，不依赖后端即可演示完整交互。

## 4. 权限与限制

- **GitHub Pages 开启**：需要仓库 admin（当前贡献者 token 无 admin 权限）。首次开启后，后续 workflow 自动部署。
- **Render 创建服务**：需要 Render 账号登录；仓库本身不需要保存 Render Secret（本项目无密钥；如需限制 CORS 直接改环境变量）。
- **免费套餐**：单实例 512MB / 0.1 CPU，休眠后冷启动较慢；图数据 `campus-mm-0.5` 随镜像打包，不依赖外部数据库。
- 管理后台、登录、历史记录等不在本次范围；本前端仍为单轮问答 + 地图/详情展示。
