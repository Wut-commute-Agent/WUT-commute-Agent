import type { Journey, OnTimeLevel } from "../types/contract";

/** 取 ISO 时间里的墙上时钟 HH:mm（合同时间均为 +08:00，直接按字符串展示，避免受设备时区影响） */
export function clockHM(iso?: string | null): string {
  if (!iso) return "--:--";
  const m = String(iso).match(/T(\d{2}):(\d{2})/);
  if (m) return `${m[1]}:${m[2]}`;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "--:--";
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

export function clockHMS(date: Date): string {
  return [date.getHours(), date.getMinutes(), date.getSeconds()].map((n) => String(n).padStart(2, "0")).join(":");
}

export function dateLine(date: Date): string {
  const week = ["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"][date.getDay()];
  return `${date.getFullYear()}.${String(date.getMonth() + 1).padStart(2, "0")}.${String(date.getDate()).padStart(2, "0")} / ${week}`;
}

/** 取 ISO 日期里的 MM月DD日 */
export function dateMD(dateStr?: string | null): string {
  if (!dateStr) return "--";
  const m = String(dateStr).match(/(\d{4})-(\d{2})-(\d{2})/);
  if (!m) return String(dateStr);
  return `${Number(m[2])}月${Number(m[3])}日`;
}

export function shortDate(dateStr?: string | null): string {
  if (!dateStr) return "--";
  const m = String(dateStr).match(/(\d{4})-(\d{2})-(\d{2})/);
  if (!m) return String(dateStr);
  return `${m[2]}/${m[3]}`;
}

export function durationText(minutes?: number | null): string {
  if (minutes == null || Number.isNaN(minutes)) return "--";
  const m = Math.round(minutes);
  if (m < 60) return `${m} 分钟`;
  return `${Math.floor(m / 60)} 小时 ${m % 60} 分`;
}

export function metersText(m?: number | null): string {
  if (m == null || Number.isNaN(m)) return "--";
  if (m >= 1000) return `${(m / 1000).toFixed(1)} km`;
  return `${Math.round(m)} m`;
}

export function probabilityText(p?: number | null): string | null {
  if (p == null || Number.isNaN(p)) return null;
  const v = p * 100;
  return `${v >= 99.95 ? "100" : v >= 10 ? Math.round(v).toString() : v.toFixed(1)}%`;
}

export function tempText(v?: number | null): string {
  if (v == null || Number.isNaN(v)) return "--";
  return `${Math.round(v * 10) / 10}°`;
}

const LEVEL_LABEL: Record<string, string> = {
  safe: "余量充足",
  tight: "时间偏紧",
  late: "无法准时",
  unknown: "无截止时间",
};

export function onTimeLabel(level?: OnTimeLevel | string | null): string {
  return LEVEL_LABEL[String(level)] || "无截止时间";
}

export function onTimeDetail(journey: Journey): string {
  const ot = journey.on_time;
  if (!ot) return "未提供准时信息";
  const prob = probabilityText(ot.probability);
  if (ot.level === "late") {
    return `最早 ${clockHM(journey.summary.arrive_at)} 到达`;
  }
  if (ot.level === "unknown") return "未提供到达截止时间";
  return prob ? `准时概率 ${prob}` : "无截止时间";
}

export function onTimeTone(level?: OnTimeLevel | string | null): "safe" | "tight" | "late" | "unknown" {
  if (level === "safe" || level === "tight" || level === "late") return level;
  return "unknown";
}

const JOURNEY_LABEL: Record<string, string> = {
  recommended: "推荐",
  alternative: "备选",
  fastest: "最快",
};

export function journeyLabelText(label?: string | null): string {
  return JOURNEY_LABEL[String(label)] || "方案";
}

const MODE_LABEL: Record<string, string> = {
  walk: "步行",
  wait: "候车",
  campus_bus: "叮叮车",
  bus: "公交",
};

export function modeLabel(mode?: string | null): string {
  return MODE_LABEL[String(mode)] || String(mode || "路段");
}

/** 文本截断（按字符） */
export function clip(text?: string | null, max = 60): string {
  const s = String(text || "");
  return s.length > max ? s.slice(0, max - 1) + "…" : s;
}

export function escapeHtml(text?: string | null): string {
  return String(text ?? "").replace(/[&<>"']/g, (c) => {
    switch (c) {
      case "&":
        return "&amp;";
      case "<":
        return "&lt;";
      case ">":
        return "&gt;";
      case '"':
        return "&quot;";
      default:
        return "&#39;";
    }
  });
}
