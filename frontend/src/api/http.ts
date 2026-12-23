import type { ChatPayload, PlanRequest, PlanResponse } from "../types/contract";

export class AgentHttpError extends Error {
  status: number;
  body: any;

  constructor(status: number, body: any, message: string) {
    super(message);
    this.name = "AgentHttpError";
    this.status = status;
    this.body = body;
  }
}

function parseBody(data: any): any {
  if (typeof data !== "string") return data;
  const s = data.trim();
  if (!s) return "";
  if (s.startsWith("{") || s.startsWith("[")) {
    try {
      return JSON.parse(s);
    } catch (e) {
      return data;
    }
  }
  return data;
}

function describeError(status: number, body: any): string {
  if (body && typeof body === "object") {
    const detail = (body as any).detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail) && detail.length) {
      return detail
        .map((d: any) => (typeof d === "string" ? d : [d?.loc?.join("."), d?.msg].filter(Boolean).join(" ")))
        .filter(Boolean)
        .join("；");
    }
    const msg = (body as any).error?.message || (body as any).message;
    if (typeof msg === "string" && msg) return msg;
  }
  if (typeof body === "string" && body && body.length < 160) return body;
  return `HTTP ${status}`;
}

export function requestJson<T>(base: string, path: string, method: "GET" | "POST", data?: any, timeout = 30000): Promise<T> {
  const root = (base || "").replace(/\/+$/, "");
  const url = `${root}${path}`;
  return new Promise<T>((resolve, reject) => {
    uni.request({
      url,
      method,
      data: method === "POST" ? data : undefined,
      timeout,
      header: {
        Accept: "application/json",
        ...(method === "POST" ? { "Content-Type": "application/json" } : {}),
      },
      success: (res: any) => {
        const status = Number(res?.statusCode ?? 0);
        const body = parseBody(res?.data);
        if (status >= 200 && status < 300) {
          resolve(body as T);
        } else {
          reject(new AgentHttpError(status, body, describeError(status, body)));
        }
      },
      fail: (err: any) => {
        const msg = err?.errMsg || err?.message || "网络不可达";
        reject(new AgentHttpError(0, null, `无法连接 ${url}：${msg}`));
      },
    });
  });
}

export interface AgentHealth {
  status?: string;
  version?: string;
  planner_backend?: string;
  graph?: { path?: string; version?: string; nodes?: number; [key: string]: any };
  weather?: Record<string, any>;
}

export function agentHealth(base: string): Promise<AgentHealth> {
  // Render 免费实例休眠后冷启动可能需要数十秒；探活保持较短，避免页面长时间卡在 checking
  return requestJson<AgentHealth>(base, "/health", "GET", undefined, 20000);
}

export function agentChat(base: string, text: string): Promise<ChatPayload> {
  // 首次请求可能触发 Render 免费实例冷启动（约 30–60s），给足等待时间
  return requestJson<ChatPayload>(base, "/chat", "POST", { text, use_weather: true }, 120000);
}

export function agentPlan(base: string, query: PlanRequest): Promise<PlanResponse> {
  return requestJson<PlanResponse>(base, "/plan", "POST", { query }, 30000);
}
