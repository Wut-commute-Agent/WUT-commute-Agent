import type { WeatherReport, WeatherSnapshot } from "../types/contract";

export type WeatherGlyphName = "sun" | "cloud" | "overcast" | "rain" | "snow" | "thunder" | "fog" | "wind";

export function weatherGlyph(condition?: string | null): WeatherGlyphName {
  const c = String(condition || "").toLowerCase();
  if (c.includes("thunder") || c.includes("storm")) return "thunder";
  if (c.includes("snow") || c.includes("sleet")) return "snow";
  if (c.includes("drizzle") || c.includes("shower") || c.includes("rain")) return "rain";
  if (c.includes("fog") || c.includes("mist") || c.includes("haze")) return "fog";
  if (c.includes("wind")) return "wind";
  if (c.includes("overcast")) return "overcast";
  if (c.includes("cloud")) return "cloud";
  if (c.includes("clear") || c.includes("sun")) return "sun";
  return "cloud";
}

export function weatherConditionName(condition?: string | null): string {
  const c = String(condition || "").toLowerCase();
  if (c.includes("thunder")) return "雷阵雨";
  if (c.includes("snow")) return "降雪";
  if (c.includes("sleet")) return "雨夹雪";
  if (c.includes("drizzle")) return "毛毛雨";
  if (c.includes("shower")) return "阵雨";
  if (c.includes("rain")) return "降雨";
  if (c.includes("fog")) return "雾";
  if (c.includes("haze")) return "霾";
  if (c.includes("overcast")) return "阴";
  if (c.includes("cloud")) return "多云";
  if (c.includes("clear") || c.includes("sun")) return "晴";
  return "未知";
}

/**
 * 前端本地天气建议（Q17）：只从 weather_report / weather 快照生成出行建议，
 * 不做任何路线规划或重算。
 */
export function weatherAdvice(report?: WeatherReport | null, snapshot?: WeatherSnapshot | null): string[] {
  if (!report) return [];
  const out: string[] = [];
  const c = String(report.condition || "").toLowerCase();
  const prob = report.precipitation_probability;
  const wet = c.includes("rain") || c.includes("drizzle") || c.includes("shower") || c.includes("thunder") || c.includes("snow") || c.includes("sleet");
  if (c.includes("thunder")) {
    out.push("雷雨天气：尽量避开露天长路段与树下候车，优先选择有遮蔽的站点。");
  } else if (c.includes("snow") || c.includes("sleet")) {
    out.push("雨雪天路面湿滑：步行放慢，并在估算时间上多留 5–10 分钟。");
  } else if (wet || (prob != null && prob >= 50)) {
    out.push(`降水概率 ${prob ?? "--"}%：出门带伞或雨衣，优先叮叮车、缩短露天步行。`);
  }
  const feelsMin = report.feels_like_min_c ?? report.feels_like_c;
  const tMax = report.temperature_max_c;
  if (feelsMin != null && feelsMin <= 5) {
    out.push(`体感最低 ${feelsMin}℃：注意保暖，候车时选背风处。`);
  } else if (tMax != null && tMax >= 30) {
    out.push(`最高 ${tMax}℃：注意补水防晒，尽量走有遮阴的路线。`);
  }
  if (report.wind_level != null && report.wind_level >= 5) {
    out.push(`风力约 ${report.wind_level} 级：步行、骑行注意防风，候车远离广告牌。`);
  }
  if (report.uv_index != null && report.uv_index >= 6) {
    out.push(`紫外线指数 ${report.uv_index}：做好防晒（伞/帽子/防晒霜）。`);
  }
  if (report.aqi != null && report.aqi > 100) {
    out.push(`空气质量${report.aqi_label || "较差"}（AQI ${report.aqi}）：敏感人群减少长时间户外停留。`);
  }
  if (out.length === 0) {
    if (snapshot?.impacts?.length) {
      out.push(...snapshot.impacts.slice(0, 2));
    } else {
      out.push("天气对通勤影响较小：步行或叮叮车均可，仍建议预留 5 分钟缓冲。");
    }
  }
  return out.slice(0, 4);
}
