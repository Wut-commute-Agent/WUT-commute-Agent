export interface BeijingParts {
  date: string;
  time: string;
}

const BEIJING_OFFSET_MS = 8 * 60 * 60 * 1000;

function pad2(n: number): string {
  return n < 10 ? `0${n}` : String(n);
}

/** 将任意时刻换算为北京时间（+08:00）的日期与 HH:mm，不依赖设备本地时区。 */
export function beijingParts(at: Date | number = new Date()): BeijingParts {
  const ms = typeof at === "number" ? at : at.getTime();
  const shifted = new Date(ms + BEIJING_OFFSET_MS);
  const date = `${shifted.getUTCFullYear()}-${pad2(shifted.getUTCMonth() + 1)}-${pad2(shifted.getUTCDate())}`;
  const time = `${pad2(shifted.getUTCHours())}:${pad2(shifted.getUTCMinutes())}`;
  return { date, time };
}

/** 组合为 Java OffsetDateTime 可解析的 +08:00 ISO 字符串；无法构成有效北京时间时返回 null。 */
export function beijingIsoFromParts(dateStr: string, timeStr: string): string | null {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(dateStr) || !/^\d{2}:\d{2}$/.test(timeStr)) return null;
  const iso = `${dateStr}T${timeStr}:00+08:00`;
  const ms = Date.parse(iso);
  if (!Number.isFinite(ms)) return null;
  const round = beijingParts(ms);
  if (round.date !== dateStr || round.time !== timeStr) return null;
  return iso;
}

/** 校验 arrive_by 的日期时间：必须合法、晚于当前时刻、且不超过 72 小时。 */
export function validateArriveByParts(dateStr: string, timeStr: string, nowMs: number = Date.now()): string | null {
  const iso = beijingIsoFromParts(dateStr, timeStr);
  if (!iso) return "请选择有效的到达日期和时间";
  const ms = Date.parse(iso);
  if (ms <= nowMs) return "到达时间需晚于当前北京时间";
  if (ms > nowMs + 72 * 3600 * 1000) return "仅支持未来 72 小时内的到达时间";
  return null;
}

/** 默认到达时间：当前时刻 + 1 小时，向上取整到 5 分钟。 */
export function defaultArriveParts(now: Date | number = new Date()): BeijingParts {
  const ms = typeof now === "number" ? now : now.getTime();
  const step = 5 * 60 * 1000;
  const target = Math.ceil((ms + 60 * 60 * 1000) / step) * step;
  return beijingParts(target);
}

/** 日期选择器的可选日期范围（北京时间，未来 72 小时）。 */
export function arriveDateRange(now: Date | number = new Date()): { start: string; end: string } {
  const ms = typeof now === "number" ? now : now.getTime();
  return {
    start: beijingParts(ms).date,
    end: beijingParts(ms + 72 * 3600 * 1000).date,
  };
}

export function beijingNowLabel(now: Date | number = new Date()): string {
  const p = beijingParts(now);
  return `${p.date} ${p.time}`;
}
