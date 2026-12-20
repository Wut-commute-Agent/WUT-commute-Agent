"""FastAPI 服务：把智能体层暴露成 HTTP，供后端（Java）直接调用。

启动（在仓库根目录）：
    python -m pip install -r agent/requirements.txt
    python -m agent.web_service            # 等价于 uvicorn agent.web_service:app --port 8000
    uvicorn agent.web_service:app --reload --port 8000

端点：
    GET  /health        健康检查（规划器后端、图版本、天气配置）
    GET  /weather?date=YYYY-MM-DD[&at=ISO]   当天天气日报 + 目标时刻快照
    POST /nlu/parse     只解析自然语言（意图 / query / 天气目标 / 是否需要澄清）
    POST /plan          直接转发契约 PlannerRequest（不查天气、不改写）
    POST /chat          全链路：parse → 天气 → plan → render（推荐入口）

`/chat` 请求体（TextIn）：
    {"text": "从爱特楼到博学主楼，八点前到", "use_weather": true, "graph": null, "now": null}
    - use_weather=false：不查天气，按晴好天气规划；天气问句直接返回 weather_disabled；
    - graph：覆盖图路径（默认 data/graph.campus-mm.json / PLANNER_GRAPH）；
    - now：调试用固定时间 ISO 8601（默认服务器当前时间，+08:00）。

`/chat` 响应字段与 stage 语义见 agent/README.md（stage：ok / late / no_route /
invalid_request / need_clarification / weather_ok / weather_error / weather_disabled / error）。
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from . import chat as chat_core
from . import places, planner_client, reply_renderer, text_parser
from . import weather_client as weather_client_mod

TZ = timezone(timedelta(hours=8))
VERSION = "0.3.0"
MAP_DIR = Path(__file__).resolve().parents[1] / "data" / "map"
MAP_LAYERS = {
    "zones": "whut_campus_zones.geojson",
    "roads": "whut_campus_roads.geojson",
    "buildings": "whut_campus_buildings.geojson",
    "pois": "whut_campus_pois.geojson",
    "hotspots": "whut_official_hotspots.geojson",
}

app = FastAPI(title="WUT Commute Agent", version=VERSION, description="三校区 · 天气感知 · 多候选路线智能体")


class TextIn(BaseModel):
    text: str = Field(..., min_length=1, max_length=300)
    graph: str | None = None
    use_weather: bool = True
    now: str | None = Field(default=None, description="调试用固定当前时间（ISO 8601，如 2026-12-20T07:00:00+08:00）")


class QueryIn(BaseModel):
    query: dict[str, Any]
    graph: str | None = None


def _now_from(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"now 不是合法的 ISO 8601 时间：{value!r}") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=TZ)
    return dt


def _now_iso() -> str:
    return datetime.now(TZ).replace(microsecond=0).isoformat(timespec="seconds")


@app.get("/health")
def health() -> dict:
    try:
        backend = planner_client.describe_backend()
    except planner_client.PlannerError as exc:
        backend = f"unavailable: {exc}"
    graph_info: dict = {}
    try:
        graph_info = {
            "path": str(places.graph_path()),
            "version": places.graph_version(),
            "nodes": len(places.nodes()),
            "aliases_ready": True,
        }
    except places.PlacesError as exc:
        graph_info = {"error": str(exc)}
    return {
        "status": "ok",
        "version": VERSION,
        "planner_backend": backend,
        "graph": graph_info,
        "weather": {
            "source": "open-meteo",
            "cache_ttl_seconds": weather_client_mod.CACHE_TTL_SECONDS,
            "timeout_seconds": weather_client_mod.TIMEOUT_SECONDS,
            "endpoint": "/weather",
        },
    }


def _weather_payload(date: str | None = None, at: str | None = None) -> dict:
    client = weather_client_mod.get_default_client()
    try:
        report = client.get_day_report(date)
    except weather_client_mod.WeatherError as exc:
        return {
            "stage": "weather_error",
            "available": False,
            "error": {"code": "WEATHER_UNAVAILABLE", "message": str(exc)},
        }
    target_at = at
    if not target_at:
        today = client.now().date().isoformat()
        target_at = client.now().isoformat() if report["date"] == today else f"{report['date']}T08:00:00+08:00"
    snapshot = None
    try:
        snapshot = client.snapshot_for(report["date"], target_at)
    except weather_client_mod.WeatherError:
        snapshot = None
    return {
        "stage": "weather_ok",
        "available": True,
        "date": report["date"],
        "weather": snapshot,
        "report": report,
        "source": report.get("source"),
        "fetched_at": report.get("fetched_at"),
    }


@app.get("/weather")
def weather(date: str | None = Query(default=None, description="YYYY-MM-DD，缺省今天"), at: str | None = Query(default=None, description="目标时刻 ISO 8601，缺省今天=现在 / 未来日期=08:00")):
    # 直接调用 handler（测试/内部）时 FastAPI 的 Query 默认值不会被注入，这里兜底成 None
    if not isinstance(date, str):
        date = None
    if not isinstance(at, str):
        at = None
    payload = _weather_payload(date, at)
    if not payload.get("available"):
        return JSONResponse(status_code=503, content=payload)
    return payload


@app.post("/nlu/parse")
def nlu_parse(body: TextIn) -> dict:
    parsed = text_parser.parse(body.text, now=_now_from(body.now))
    return {**parsed, "need_confirmation": text_parser.needs_confirmation(parsed)}


@app.post("/plan")
def plan(body: QueryIn):
    try:
        return planner_client.plan(body.query, graph=body.graph)
    except planner_client.PlannerError as exc:
        return JSONResponse(
            status_code=503,
            content={
                "schema_version": "0.2",
                "status": "PLANNER_ERROR",
                "generated_at": _now_iso(),
                "error": {"code": "PLANNER_ERROR", "message": str(exc)},
            },
        )


@app.post("/chat")
def chat(body: TextIn) -> dict:
    """全链路问答。任何业务失败都返回 200 + stage（不会 500）。"""
    return chat_core.ask(
        body.text,
        graph=body.graph,
        use_weather=body.use_weather,
        weather_client=weather_client_mod.get_default_client(),
        now=_now_from(body.now),
    )


@app.get("/map")
def map_manifest() -> dict:
    """校园地图图层索引（不含高德 key；数据来自官方校园 GIS + OSM，已转 WGS84）。

    前端可直接按 manifest.layers[].file 取 `/map/{id}` 的 GeoJSON 画图；
    `/map/preview` 是静态 PNG，可用于答辩/PPT。
    """
    path = MAP_DIR / "manifest.json"
    if not path.exists():
        raise HTTPException(status_code=404, detail="校园地图尚未生成：运行 python tools/build_campus_map.py")
    return json.loads(path.read_text(encoding="utf-8"))


@app.get("/map/preview")
def map_preview():
    path = MAP_DIR / "whut_campus_map.png"
    if not path.exists():
        raise HTTPException(status_code=404, detail="静态地图尚未生成：python tools/build_campus_map.py")
    return FileResponse(path, media_type="image/png", filename="whut_campus_map.png")


@app.get("/map/{layer}")
def map_layer(layer: str):
    """返回指定图层的 GeoJSON（zones/roads/buildings/pois/hotspots）。"""
    if layer not in MAP_LAYERS:
        raise HTTPException(status_code=404, detail=f"未知图层 {layer}；可选：{', '.join(MAP_LAYERS)}")
    path = MAP_DIR / MAP_LAYERS[layer]
    if not path.exists():
        raise HTTPException(status_code=404, detail="校园地图尚未生成：运行 python tools/build_campus_map.py")
    return JSONResponse(json.loads(path.read_text(encoding="utf-8")))


def main() -> None:
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)


if __name__ == "__main__":
    main()
