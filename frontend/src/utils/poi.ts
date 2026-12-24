import { withBase } from "../api/config";

/** 仅取规划图节点（source=graph），避免把展示用热点或校门当作可规划地点。 */
let labelsPromise: Promise<Record<string, string>> | null = null;

export function loadPoiLabels(): Promise<Record<string, string>> {
  if (!labelsPromise) {
    const url = withBase("/static/map/whut_campus_pois.geojson");
    labelsPromise = fetch(url)
      .then((res) => {
        if (!res.ok) throw new Error(`${url} HTTP ${res.status}`);
        return res.json();
      })
      .then((data: any) => {
        const out: Record<string, string> = {};
        const features = Array.isArray(data?.features) ? data.features : [];
        features.forEach((feature: any) => {
          const p = feature?.properties || {};
          if (p.source !== "graph" || !p.id) return;
          const label = String(p.short_name || p.name || "").trim();
          if (label) out[String(p.id)] = label;
        });
        return out;
      })
      .catch(() => ({}));
  }
  return labelsPromise;
}
