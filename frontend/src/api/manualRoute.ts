import type { Journey } from "../types/contract";
import { AgentHttpError, requestJson } from "./http";

export interface JavaPlace {
  id: string;
  name: string;
  campus: string;
}

export interface JavaPlaces {
  graphVersion: string;
  places: JavaPlace[];
}

export interface JavaHealth {
  status?: string;
  dataReady?: boolean;
  plannerReady?: boolean;
  state?: string;
  graphVersion?: string;
  [key: string]: any;
}

export type JavaTimeMode = "depart_now" | "arrive_by";

/** POST /api/v1/route-queries 的唯一四个合法字段。 */
export interface JavaRouteQuery {
  originId: string;
  destinationId: string;
  timeMode: JavaTimeMode;
  timeValue: string | null;
}

export interface JavaRouteErrorBody {
  code: string;
  message: string;
}

export interface JavaRouteResponse {
  status?: "OK" | "NO_ROUTE" | (string & {});
  graphVersion?: string;
  best_journey_id?: string | null;
  journeys?: Journey[];
  fastest_partial?: Journey | null;
  warnings?: string[];
  error?: JavaRouteErrorBody | null;
}

export interface JavaUiError {
  status: number;
  code: string;
  title: string;
  message: string;
  hint: string;
  requestId: string;
  retryable: boolean;
}

export function javaPlaces(base: string, timeout = 15000): Promise<JavaPlaces> {
  return requestJson<JavaPlaces>(base, "/v1/places", "GET", undefined, timeout);
}

export function javaHealth(base: string, timeout = 8000): Promise<JavaHealth> {
  return requestJson<JavaHealth>(base, "/v1/health", "GET", undefined, timeout);
}

export function javaQueryRoute(base: string, query: JavaRouteQuery, timeout = 20000): Promise<JavaRouteResponse> {
  return requestJson<JavaRouteResponse>(base, "/v1/route-queries", "POST", query, timeout);
}

/** 将 Java API 的 HTTP/业务/网络错误映射为前端可展示文案。 */
export function parseJavaRouteError(err: unknown, base: string): JavaUiError {
  const status = err instanceof AgentHttpError ? err.status : 0;
  const body: any = err instanceof AgentHttpError ? err.body : null;
  const code = String(body?.error?.code || body?.code || (status === 0 ? "NETWORK_ERROR" : ""));
  const message =
    (typeof body?.error?.message === "string" && body.error.message) ||
    (typeof body?.message === "string" && body.message) ||
    (err instanceof Error && err.message) ||
    "请求失败";
  const requestId = String(body?.requestId || "");

  let title = "路线查询失败";
  let hint = "请稍后重试；若持续失败请查看后端日志。";
  let retryable = status >= 500;

  if (status === 0) {
    title = "无法连接 Java 服务";
    hint = `请确认 Java 后端已启动（compose 后监听 8080）；开发时检查 Vite 的 /api 代理，或在本面板「接口配置」中修改地址（当前：${base}）。`;
    retryable = true;
  } else if (status === 400 || code === "INVALID_INPUT") {
    title = "查询条件有误";
    hint = "请检查起终点与到达时间后重试。";
    retryable = false;
  } else if (status === 503 || code === "PLANNER_UNAVAILABLE" || code === "PLANNER_BUSY") {
    title = code === "PLANNER_BUSY" ? "规划服务繁忙" : "规划服务尚未就绪";
    hint = "Java 服务已响应，但常驻规划器暂时不可用，请稍后重试。";
    retryable = true;
  } else if (status === 502 || code === "PLANNER_INVALID_RESPONSE") {
    title = "规划结果异常";
    hint = "后端返回的数据未通过校验，请稍后重试或联系后端同学。";
    retryable = true;
  } else if (status === 504 || code === "PLANNER_TIMEOUT") {
    title = "路线计算超时";
    hint = "常驻规划器未在规定时间内返回，请重试。";
    retryable = true;
  } else if (status === 404) {
    title = "Java 接口不存在";
    hint = "请检查接口地址是否指向 Java 服务根路径（默认 /api）。";
    retryable = false;
  } else if (status === 401 || status === 403) {
    title = "无权限访问 Java 服务";
    hint = "请检查网关或接口配置。";
    retryable = false;
  }

  return { status, code, title, message, hint, requestId, retryable };
}
