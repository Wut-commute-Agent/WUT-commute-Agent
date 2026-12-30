import type { DataSourceMode } from "../types/contract";

export interface LaunchConfig {
  mode: DataSourceMode;
  apiBase: string;
  autoQuery: string;
}

const MODE_KEY = "wut.mode";
const API_KEY = "wut.api";
const JAVA_API_KEY = "wut.javaApi";

/**
 * 部署子路径（Vite base）。GitHub Pages 项目站点形如 /WUT-commute-Agent/；
 * 开发模式缺省为 /。静态资源必须经 withBase() 拼接，才能在 Pages 子路径下正确加载。
 */
export function withBase(path: string): string {
  if (/^(?:https?:)?\/\//.test(path) || path.startsWith("data:") || path.startsWith("blob:")) return path;
  const raw = String((import.meta as any).env?.BASE_URL || "/");
  const base = raw.endsWith("/") ? raw : `${raw}/`;
  return `${base}${path.replace(/^\/+/, "")}`;
}

function envValue(name: string): string {
  const env = (import.meta as any).env || {};
  return typeof env[name] === "string" ? env[name] : "";
}

/** 线上部署可通过 VITE_AGENT_API 固化后端地址；未配置时沿用本机 /agent 代理。 */
function defaultApiBase(): string {
  return (envValue("VITE_AGENT_API") || "/agent").replace(/\/+$/, "") || "/agent";
}

/** 线上部署可通过 VITE_DEFAULT_SOURCE=agent 直接把默认数据源设为 AGENT。 */
function defaultSourceMode(): DataSourceMode {
  return envValue("VITE_DEFAULT_SOURCE") === "agent" ? "agent" : "mock";
}

function storageGet(key: string): string {
  try {
    const v = uni.getStorageSync(key);
    return typeof v === "string" ? v : "";
  } catch (e) {
    return "";
  }
}

export function storageSet(key: string, value: string): void {
  try {
    uni.setStorageSync(key, value);
  } catch (e) {
    /* ignore storage failures */
  }
}

function h5QueryString(): string {
  if (typeof window === "undefined" || !window.location) return "";
  const parts: string[] = [];
  const hash = window.location.hash || "";
  const qi = hash.indexOf("?");
  if (qi >= 0) parts.push(hash.slice(qi + 1));
  const search = (window.location.search || "").replace(/^\?/, "");
  if (search) parts.push(search);
  return parts.join("&");
}

export function readQueryParams(): Record<string, string> {
  const out: Record<string, string> = {};
  const qs = h5QueryString();
  if (!qs) return out;
  try {
    const usp = new URLSearchParams(qs);
    usp.forEach((value, key) => {
      out[key] = value;
    });
  } catch (e) {
    qs.split("&").forEach((pair) => {
      if (!pair) return;
      const [k, v] = pair.split("=");
      try {
        out[decodeURIComponent(k)] = decodeURIComponent((v || "").replace(/\+/g, " "));
      } catch (err) {
        /* ignore malformed param */
      }
    });
  }
  return out;
}

/** 读取启动参数（H5：?source=agent&api=http://127.0.0.1:8000&q=...）；无参数时优先使用本地记录的模式。 */
export function readLaunchConfig(): LaunchConfig {
  const params = readQueryParams();
  const savedMode = storageGet(MODE_KEY);
  const paramMode = params.source || params.mode;
  const fallbackMode = defaultSourceMode();
  const mode: DataSourceMode = paramMode === "agent" || paramMode === "mock" ? paramMode : savedMode === "agent" || savedMode === "mock" ? savedMode : fallbackMode;
  const fallbackApi = defaultApiBase();
  const apiBase = (params.api || storageGet(API_KEY) || fallbackApi).replace(/\/+$/, "") || fallbackApi;
  return {
    mode,
    apiBase,
    autoQuery: params.q || "",
  };
}

/** Java 手动查询接口基地址：环境 VITE_JAVA_API > 启动参数 javaApi > 本地记录 > /api 代理。 */
function defaultJavaApiBase(): string {
  const raw = envValue("VITE_JAVA_API") || "/api";
  return raw.replace(/\/+$/, "") || "/api";
}

export function readJavaApiBase(): string {
  const params = readQueryParams();
  const raw = params.javaApi || storageGet(JAVA_API_KEY) || defaultJavaApiBase();
  return raw.replace(/\/+$/, "") || defaultJavaApiBase();
}

export function saveJavaApiBase(base: string): void {
  storageSet(JAVA_API_KEY, base);
}
