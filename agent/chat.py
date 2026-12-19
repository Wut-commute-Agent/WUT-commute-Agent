"""问答全链路（CLI 与 FastAPI 共用）：理解 → 天气 → 规划 → 表达。

    from agent.chat import ask
    result = ask("从爱特楼到博学主楼，八点前到", now=datetime(2026,12,20,7,0,tzinfo=TZ))

`ask` 返回结构化 dict（`/chat` 直接返回它）：
    stage            见下
    intent           route | weather | clarify
    reply            最终中文回复
    parsed           text_parser.parse 的结果（含 query / weather_target / missing / ambiguous）
    weather          注入规划器的天气快照（contract weather 对象），失败/关闭时 None
    weather_report   天气意图的当天日报（route 时为 None）
    weather_status   ok | failed | disabled | not_requested
    weather_error    天气失败原因（成功/关闭时 None）
    query            实际发给规划器的 request（含 weather；仅调试/透明）
    response         规划器原始响应（未调用时为 None）
    journeys / best_journey_id / error
    render_mode      template | template-fallback | weather-template
    render_warnings  事实校验问题（空 = 通过）
    need_confirmation

stage 语义：
    ok                 路线规划成功（status=OK），已给出推荐+备选
    late               NO_ROUTE/DEADLINE_INFEASIBLE（有 fastest_partial，最快也会迟到）
    no_route           NO_ROUTE/NO_EDGE 等没有候选
    invalid_request    规划器返回 INVALID_REQUEST（如时间已过/起终点相同）
    need_clarification 缺起点/终点、地名歧义、今天时刻已过、起终点相同、低置信
    weather_ok         天气意图回答成功（无路线）
    weather_error      天气意图查询失败
    weather_disabled   天气意图但 use_weather=False
    error              规划器进程/协议错误（PlannerError 或异常响应）
"""

from __future__ import annotations

import copy
from datetime import datetime, time as dtime, timedelta, timezone

from . import planner_client, reply_renderer, text_parser
from . import weather_client as weather_client_mod
from . import weather_reply

TZ = timezone(timedelta(hours=8))

#: 叮叮车末班车（数据见 data/graph.campus-mm.json 的 departures；校园巴士更早收班）
LAST_BUS_TIME = dtime(21, 20)
NIGHT_HINT = "当前已过班车运营时间（最晚班次 21:20），如需乘车请查明天或更早时段。"


def _coerce_now(now) -> datetime | None:
    if now is None:
        return None
    if isinstance(now, datetime):
        return now
    try:
        dt = datetime.fromisoformat(str(now).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=TZ)
    return dt


def _hint(parsed: dict) -> dict:
    """澄清所需的上下文（供前端做快捷选项）。"""
    return {
        "missing": list(parsed.get("missing") or []),
        "ambiguous": parsed.get("ambiguous") or [],
        "time_in_past_today": bool(parsed.get("time_in_past_today")),
        "same_place": bool(parsed.get("same_place")),
    }


def _late_night_hint(parsed: dict, response: dict, now: datetime) -> str | None:
    """深夜 depart_now 且候选只有步行时，在回复末尾提示已过班车运营时间。

    判定完全基于 response 的 journeys 与当前时间，不编造班次/时间。
    """
    journeys = response.get("journeys") or []
    if not journeys:
        return None
    query = parsed.get("query") or {}
    if (query.get("time") or {}).get("mode") != "depart_now":
        return None
    if any("campus_bus" in (j.get("modes") or []) for j in journeys if isinstance(j, dict)):
        return None
    if now.timetz().replace(tzinfo=None) <= LAST_BUS_TIME:
        return None
    return NIGHT_HINT


def build_clarify_reply(parsed: dict) -> str:
    """根据 missing / ambiguous / time_in_past_today / same_place 生成反问。"""
    pieces: list[str] = []

    if parsed.get("time_in_past_today"):
        value = parsed.get("time_value") or (parsed.get("time") or {}).get("value") or ""
        hhmm = value[11:16] if len(value) >= 16 else ""
        if hhmm:
            try:
                tomorrow = datetime.fromisoformat(value) + timedelta(days=1)
                tomorrow_txt = tomorrow.strftime("%H:%M")
            except ValueError:
                tomorrow_txt = hhmm
            pieces.append(
                f"今天 {hhmm} 已经过了，要查明天 {tomorrow_txt} 吗？"
                f"请换个时间，或直接说“明天{tomorrow_txt}出发”。"
            )
        else:
            pieces.append("今天这个时刻已经过了，请换个时间，或说明要查明天几点。")

    if parsed.get("same_place") and parsed.get("query", {}).get("origin"):
        name = parsed["query"]["origin"].get("name") or parsed["query"]["origin"].get("node_id")
        pieces.append(f"起点和终点都是「{name}」，请换一个目的地。")

    for amb in parsed.get("ambiguous") or []:
        names = "、".join(c.get("name") or c.get("node_id") or "" for c in amb.get("candidates") or [])
        slot_txt = "起点" if amb.get("slot") == "origin" else "终点"
        pieces.append(f"你说的「{amb.get('matched')}」{slot_txt}是指哪一个：{names}？")

    missing = parsed.get("missing") or []
    if "origin" in missing:
        pieces.append("你从哪里出发？")
    if "destination" in missing:
        pieces.append("你要去哪里？")

    if not pieces:
        pieces.append("能再说清楚一点吗？请按“从A到B，几点前到/几点出发”告诉我。")
    return " ".join(pieces)


def _need_clarify(parsed: dict, **extra) -> dict:
    return {
        "stage": "need_clarification",
        "intent": parsed.get("intent") or "clarify",
        "reply": build_clarify_reply(parsed),
        "parsed": parsed,
        "need_confirmation": True,
        "clarify": _hint(parsed),
        "weather": None,
        "weather_report": None,
        "weather_status": "not_requested",
        "weather_error": None,
        "query": None,
        "response": None,
        "journeys": [],
        "best_journey_id": None,
        "error": None,
        "render_mode": None,
        "render_warnings": [],
        **extra,
    }


def ask(
    text: str,
    *,
    graph: str | None = None,
    use_weather: bool = True,
    weather_client=None,
    now=None,
    planner=None,
) -> dict:
    """跑完整问答链路。测试可注入 weather_client / now / planner；线上用默认值。"""
    local_now = _coerce_now(now)
    parsed = text_parser.parse(text, now=local_now)
    intent = parsed.get("intent") or "clarify"
    client = weather_client if weather_client is not None else weather_client_mod.get_default_client()
    planner_fn = planner if planner is not None else planner_client.plan

    # ------------------------------------------------------------------ 天气意图
    if intent == "weather":
        base = {
            "intent": "weather",
            "parsed": parsed,
            "weather_target": parsed.get("weather_target"),
            "weather": None,
            "weather_report": None,
            "weather_status": "not_requested",
            "weather_error": None,
            "query": None,
            "response": None,
            "journeys": [],
            "best_journey_id": None,
            "error": None,
            "render_mode": "weather-template",
            "render_warnings": [],
            "need_confirmation": False,
        }
        if not use_weather:
            return {
                **base,
                "stage": "weather_disabled",
                "weather_status": "disabled",
                "reply": "已关闭天气查询（use_weather=false / --no-weather），无法回答天气问题；去掉该选项后重试。",
            }
        target = parsed.get("weather_target") or {}
        date = target.get("date")
        at = target.get("at")
        try:
            report = client.get_day_report(date)
        except weather_client_mod.WeatherError as exc:
            return {
                **base,
                "stage": "weather_error",
                "weather_status": "failed",
                "weather_error": str(exc),
                "reply": f"未获取到天气数据：{exc}。请稍后再试。",
            }
        snapshot = None
        try:
            snapshot = client.snapshot_for(date, at)
        except weather_client_mod.WeatherError:
            snapshot = None
        reply = weather_reply.render_report(
            report, snapshot=snapshot, at_specified=bool(target.get("at_specified"))
        )
        return {
            **base,
            "stage": "weather_ok",
            "weather_status": "ok",
            "weather": snapshot,
            "weather_report": report,
            "reply": reply,
            "weather_target": target,
        }

    # ------------------------------------------------------------------ 澄清
    if text_parser.needs_confirmation(parsed):
        return _need_clarify(parsed)

    # ------------------------------------------------------------------ 路线：天气 → 规划 → 渲染
    query = copy.deepcopy(parsed["query"])
    snapshot = None
    weather_report = None
    weather_error = None
    if not use_weather:
        weather_status = "disabled"
    else:
        target = parsed.get("weather_target") or {}
        try:
            snapshot = client.snapshot_for(target.get("date"), target.get("at"))
            weather_status = "ok"
            if isinstance(snapshot, dict):
                query["weather"] = snapshot
            else:  # 防御：注入失败/非 dict 时按无天气规划
                snapshot = None
                weather_status = "failed"
                weather_error = "天气快照格式异常"
        except weather_client_mod.WeatherError as exc:
            weather_status = "failed"
            weather_error = str(exc)
            snapshot = None
        except Exception as exc:  # noqa: BLE001 - 天气任何异常都不能阻断路线
            weather_status = "failed"
            weather_error = f"{type(exc).__name__}: {exc}"
            snapshot = None

    base = {
        "intent": "route",
        "parsed": parsed,
        "weather": snapshot,
        "weather_report": weather_report,
        "weather_status": weather_status,
        "weather_error": weather_error,
        "query": query,
        "response": None,
        "journeys": [],
        "best_journey_id": None,
        "error": None,
        "render_mode": None,
        "render_warnings": [],
        "need_confirmation": False,
    }

    try:
        response = planner_fn(query, graph=graph)
    except planner_client.PlannerError as exc:
        return {
            **base,
            "stage": "error",
            "error": {"code": exc.code, "message": str(exc)},
            "reply": f"路线服务暂时不可用（{exc.code}）：{exc}。请稍后重试。",
        }
    except Exception as exc:  # noqa: BLE001 - /chat 不应 500
        return {
            **base,
            "stage": "error",
            "error": {"code": "PLANNER_ERROR", "message": f"{type(exc).__name__}: {exc}"},
            "reply": f"路线服务暂时不可用：{type(exc).__name__}: {exc}。请稍后重试。",
        }

    if not isinstance(response, dict):
        return {
            **base,
            "stage": "error",
            "error": {"code": "PLANNER_ERROR", "message": "规划器返回格式异常"},
            "reply": "路线服务暂时不可用：规划器返回格式异常。请稍后重试。",
        }

    rendered = reply_renderer.render(response, weather=snapshot, weather_status=weather_status)
    status = str(response.get("status") or "")
    error_obj = response.get("error") if isinstance(response.get("error"), dict) else None
    err_code = (error_obj or {}).get("code")

    if status == "OK" and response.get("journeys"):
        stage = "ok"
    elif status == "NO_ROUTE" and err_code == "DEADLINE_INFEASIBLE":
        stage = "late"
    elif status == "NO_ROUTE":
        stage = "no_route"
    elif status == "INVALID_REQUEST":
        stage = "invalid_request"
    else:
        stage = "error"

    reply_text = rendered["text"]
    night_hint = None
    if stage == "ok":
        night_hint = _late_night_hint(parsed, response, local_now or datetime.now(TZ))
        if night_hint:
            reply_text = reply_text + "\n" + night_hint

    return {
        **base,
        "stage": stage,
        "reply": reply_text,
        "night_hint": night_hint,
        "render_mode": rendered["mode"],
        "render_warnings": rendered["warnings"],
        "response": response,
        "journeys": response.get("journeys") or [],
        "best_journey_id": response.get("best_journey_id"),
        "error": error_obj,
        "weather_used": bool(snapshot is not None and (response.get("weather") or {}).get("provided")),
    }


__all__ = ["ask", "build_clarify_reply"]
