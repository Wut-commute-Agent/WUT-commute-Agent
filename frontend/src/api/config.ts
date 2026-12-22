import type { DataSourceMode } from "../types/contract";

export interface LaunchConfig {
  mode: DataSourceMode;
  apiBase: string;
  autoQuery: string;
}

const MODE_KEY = "wut.mode";
const API_KEY = "wut.api";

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
  const mode: DataSourceMode = paramMode === "agent" || paramMode === "mock" ? paramMode : savedMode === "agent" ? "agent" : "mock";
  const apiBase = (params.api || storageGet(API_KEY) || "/agent").replace(/\/+$/, "") || "/agent";
  return {
    mode,
    apiBase,
    autoQuery: params.q || "",
  };
}
