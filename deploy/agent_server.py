"""Render / 公网托管入口：复用 agent.web_service.app，只负责部署适配。

不修改 `agent/**` 源码；本地开发仍使用：
    uvicorn agent.web_service:app --port 8000

本入口只额外做两件事：
- 加 CORS 中间件（GitHub Pages 静态站点跨域直连后端需要）；
- 按平台注入的 HOST / PORT 监听（Render 会设置 PORT，要求 0.0.0.0）。
"""

from __future__ import annotations

import os

from fastapi.middleware.cors import CORSMiddleware

from agent.web_service import app

_raw_origins = os.environ.get("AGENT_CORS_ORIGINS", "*")
_origins = [item.strip().rstrip("/") for item in _raw_origins.split(",") if item.strip()]
if "*" in _origins or not _origins:
    _origins = ["*"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


def main() -> None:
    import uvicorn

    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "10000"))
    uvicorn.run(
        app,
        host=host,
        port=port,
        proxy_headers=True,
        forwarded_allow_ips="*",
    )


if __name__ == "__main__":
    main()
