<template>
  <view class="mc-root">
    <view id="wut-map-canvas" class="mc-canvas"></view>
    <view class="mc-vignette"></view>

    <view v-if="loading" class="mc-status">
      <view class="mc-spinner"></view>
      <text class="mc-status-text">正在加载离线校园地图…</text>
      <text class="mc-status-sub mono">WGS84 · LOCAL GEOJSON · NO TILES</text>
    </view>

    <view v-if="errorMsg" class="mc-status is-error">
      <UiIcon name="warning" :size="18" color="#ffd86b" />
      <text class="mc-status-text">{{ errorMsg }}</text>
      <view class="mc-retry" hover-class="mc-retry-hover" @click="retry">
        <text>重试</text>
      </view>
    </view>

    <view class="mc-toolbar">
      <view class="mc-btn" tabindex="0" hover-class="mc-btn-hover" title="放大" @click="zoomIn">
        <UiIcon name="plus" :size="17" color="#dff5ff" />
      </view>
      <view class="mc-btn" tabindex="0" hover-class="mc-btn-hover" title="缩小" @click="zoomOut">
        <UiIcon name="minus" :size="17" color="#dff5ff" />
      </view>
      <view class="mc-btn" tabindex="0" hover-class="mc-btn-hover" title="适配当前方案" @click="fitSelected(true)">
        <UiIcon name="fit" :size="16" color="#dff5ff" />
      </view>
      <view class="mc-btn" tabindex="0" :class="{ active: layerPanelOpen }" hover-class="mc-btn-hover" title="图层与图例" @click="layerPanelOpen = !layerPanelOpen">
        <UiIcon name="layers" :size="17" color="#dff5ff" />
      </view>
    </view>

    <view v-if="layerPanelOpen" class="mc-panel wut-scroll">
      <view class="mc-panel-head">
        <view class="mc-panel-title-wrap">
          <text class="mc-panel-kicker mono">MAP LAYERS</text>
          <text class="mc-panel-title">图层 / 图例</text>
        </view>
        <view class="mc-panel-close" hover-class="mc-btn-hover" @click="layerPanelOpen = false">
          <UiIcon name="close" :size="14" color="#dff5ff" />
        </view>
      </view>

      <view
        v-for="d in LAYER_DEFS"
        :key="d.id"
        class="mc-layer-row"
        :class="{ disabled: !layerReady[d.id] }"
        @click="toggleLayer(d.id)"
      >
        <view class="mc-check" :class="{ on: layerState[d.id] }">
          <view class="mc-check-dot"></view>
        </view>
        <view class="mc-layer-texts">
          <text class="mc-layer-name">{{ d.label }}</text>
          <text class="mc-layer-desc">{{ d.desc }}</text>
        </view>
        <text class="mc-layer-count mono">{{ layerCount(d.id) }}</text>
      </view>

      <view class="mc-legend">
        <view class="lg-row">
          <view class="lg-line walk"></view>
          <text>步行段（选中方案）</text>
        </view>
        <view class="lg-row">
          <view class="lg-line bus"></view>
          <text>校园巴士（线路几何）</text>
        </view>
        <view class="lg-row">
          <view class="lg-line bus-fallback"></view>
          <text>巴士几何暂缺（浅蓝虚线示意）</text>
        </view>
        <view class="lg-row">
          <view class="lg-line alt"></view>
          <text>备选方案</text>
        </view>
        <view class="lg-row">
          <view class="lg-pins">
            <text class="lg-pin a">A</text>
            <text class="lg-pin b">B</text>
          </view>
          <text>起点 / 终点</text>
        </view>
      </view>

      <text class="mc-panel-foot">底图不加载在线瓦片 · WGS84 · 无 API key</text>
    </view>
  </view>
</template>

<script setup lang="ts">
import { onMounted, onUnmounted, reactive, ref, watch } from "vue";
import type { Journey } from "../types/contract";
import type { MapBounds, MapManifest } from "../types/map";
import { withBase } from "../api/config";
import UiIcon from "./UiIcon.vue";

const props = withDefaults(
  defineProps<{
    journeys: Journey[];
    selectedId?: string | null;
    pad?: { top: number; right: number; bottom: number; left: number };
  }>(),
  {
    selectedId: null,
    pad: () => ({ top: 84, right: 420, bottom: 24, left: 24 }),
  }
);

const emit = defineEmits<{
  (e: "loaded", manifest: MapManifest): void;
}>();

const MAP_DIR = withBase("/static/map");
const FALLBACK_BOUNDS: MapBounds = { west: 114.3205, south: 30.503, east: 114.3565, north: 30.5295 };

const rootEl: any = ref(null);
const loading = ref(true);
const errorMsg = ref("");
const layerPanelOpen = ref(false);
const manifestRef = ref<MapManifest | null>(null);

const LAYER_DEFS = [
  { id: "zones", label: "校园边界 / 功能分区", desc: "官方 GIS 功能区块面" },
  { id: "roads", label: "道路网络", desc: "OpenStreetMap 道路线" },
  { id: "buildings", label: "建筑轮廓", desc: "OpenStreetMap 建筑面" },
  { id: "pois", label: "地点清单", desc: "106 规划节点 + 校门" },
  { id: "hotspots", label: "官方建筑热点", desc: "仅展示，不参与规划" },
];

const layerState = reactive<Record<string, boolean>>({
  zones: true,
  roads: true,
  buildings: true,
  pois: true,
  hotspots: false,
});
const layerReady = reactive<Record<string, boolean>>({});
const layerCounts = reactive<Record<string, number>>({});

let leafletLib: any = null;
let map: any = null;
let routeGroup: any = null;
let routeRenderer: any = null;
const baseLayers: Record<string, any> = {};
let resizeTimer: any = null;

async function ensureLeaflet(): Promise<any> {
  if (leafletLib) return leafletLib;
  // #ifdef H5
  const mod: any = await import("leaflet");
  leafletLib = mod.default || mod;
  // #endif
  return leafletLib;
}

async function fetchJson(url: string): Promise<any> {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`${url} HTTP ${res.status}`);
  return res.json();
}

function destroyMap() {
  Object.keys(baseLayers).forEach((k) => delete baseLayers[k]);
  routeGroup = null;
  routeRenderer = null;
  if (map) {
    try {
      map.remove();
    } catch (_e) {
      /* noop */
    }
    map = null;
  }
  Object.keys(layerReady).forEach((k) => delete layerReady[k]);
  Object.keys(layerCounts).forEach((k) => delete layerCounts[k]);
}

async function initMap() {
  loading.value = true;
  errorMsg.value = "";
  try {
    const L = await ensureLeaflet();
    if (!L || typeof L.map !== "function") throw new Error("Leaflet 未加载");

    destroyMap();

    const manifest = await fetchJson(`${MAP_DIR}/manifest.json`);
    const [zoneData, roadData, buildingData, poiData, hotspotData] = await Promise.all([
      fetchJson(`${MAP_DIR}/whut_campus_zones.geojson`),
      fetchJson(`${MAP_DIR}/whut_campus_roads.geojson`),
      fetchJson(`${MAP_DIR}/whut_campus_buildings.geojson`),
      fetchJson(`${MAP_DIR}/whut_campus_pois.geojson`),
      fetchJson(`${MAP_DIR}/whut_official_hotspots.geojson`),
    ]);
    manifestRef.value = manifest;

    const b = manifest.bounds || FALLBACK_BOUNDS;
    map = L.map("wut-map-canvas", {
      zoomControl: false,
      attributionControl: false,
      minZoom: 12,
      maxZoom: 19,
      zoomSnap: 0.25,
      zoomDelta: 0.5,
      wheelPxPerZoomLevel: 110,
      preferCanvas: true,
      doubleClickZoom: true,
      scrollWheelZoom: true,
      boxZoom: false,
      keyboard: false,
      maxBounds: [
        [b.south - 0.2, b.west - 0.2],
        [b.north + 0.2, b.east + 0.2],
      ],
    });
    map.setView([(b.south + b.north) / 2, (b.west + b.east) / 2], 15);

    const paneDefs: [string, number][] = [
      ["mcZones", 310],
      ["mcBuildings", 320],
      ["mcRoads", 330],
      ["mcPois", 340],
      ["mcHotspots", 345],
      ["mcRoutes", 360],
    ];
    paneDefs.forEach(([name, z]) => {
      const pane = map.createPane(name);
      pane.style.zIndex = String(z);
    });

    const canvasZones = L.canvas({ pane: "mcZones", padding: 0.3 });
    const canvasBuildings = L.canvas({ pane: "mcBuildings", padding: 0.3 });
    const canvasRoads = L.canvas({ pane: "mcRoads", padding: 0.3 });
    const canvasPois = L.canvas({ pane: "mcPois", padding: 0.3 });
    const canvasHotspots = L.canvas({ pane: "mcHotspots", padding: 0.3 });

    baseLayers.zones = L.geoJSON(zoneData, {
      renderer: canvasZones,
      pane: "mcZones",
      interactive: false,
      style: zoneStyle,
    });
    layerCounts.zones = countFeatures(zoneData);

    baseLayers.buildings = L.geoJSON(buildingData, {
      renderer: canvasBuildings,
      pane: "mcBuildings",
      interactive: false,
      style: buildingStyle,
    });
    layerCounts.buildings = countFeatures(buildingData);

    baseLayers.roads = L.geoJSON(roadData, {
      renderer: canvasRoads,
      pane: "mcRoads",
      interactive: false,
      style: roadStyle,
    });
    layerCounts.roads = countFeatures(roadData);

    baseLayers.pois = L.geoJSON(poiData, {
      renderer: canvasPois,
      pane: "mcPois",
      pointToLayer: (feature: any, latlng: any) => {
        const p = feature?.properties || {};
        const st = poiStyle(p);
        const marker = L.circleMarker(latlng, {
          renderer: canvasPois,
          pane: "mcPois",
          ...st,
        });
        marker.bindTooltip(poiTip(p), {
          direction: "top",
          offset: [0, -5],
          className: "mc-tip",
          opacity: 0.96,
        });
        return marker;
      },
    });
    layerCounts.pois = countFeatures(poiData);

    baseLayers.hotspots = L.geoJSON(hotspotData, {
      renderer: canvasHotspots,
      pane: "mcHotspots",
      pointToLayer: (feature: any, latlng: any) => {
        const p = feature?.properties || {};
        const marker = L.circleMarker(latlng, {
          renderer: canvasHotspots,
          pane: "mcHotspots",
          radius: 2.2,
          stroke: false,
          fillColor: "#8fc3e8",
          fillOpacity: 0.55,
        });
        if (p.name) {
          marker.bindTooltip(`${p.name} · 官方热点（仅展示）`, {
            direction: "top",
            offset: [0, -3],
            className: "mc-tip",
            opacity: 0.96,
          });
        }
        return marker;
      },
    });
    layerCounts.hotspots = countFeatures(hotspotData);

    LAYER_DEFS.forEach((d) => {
      const layer = baseLayers[d.id];
      if (!layer) return;
      layerReady[d.id] = true;
      if (layerState[d.id]) layer.addTo(map);
    });

    routeRenderer = L.svg({ pane: "mcRoutes", padding: 0.6 });
    routeGroup = L.layerGroup().addTo(map);

    layerPanelOpen.value = false;
    loading.value = false;

    // 等容器尺寸稳定后再适配
    setTimeout(() => {
      if (!map) return;
      try {
        map.invalidateSize();
      } catch (_e) {
        /* noop */
      }
      renderRoutes(true);
    }, 60);

    emit("loaded", manifest);
  } catch (e: any) {
    loading.value = false;
    errorMsg.value = `离线地图加载失败：${e?.message || e || "未知错误"}`;
  }
}

function retry() {
  initMap();
}

function countFeatures(data: any): number {
  return Array.isArray(data?.features) ? data.features.length : 0;
}

function toggleLayer(id: string) {
  if (!map || !layerReady[id] || !baseLayers[id]) return;
  layerState[id] = !layerState[id];
  if (layerState[id]) baseLayers[id].addTo(map);
  else map.removeLayer(baseLayers[id]);
}

function layerCount(id: string): string | number {
  if (layerCounts[id] != null) return layerCounts[id];
  const m = manifestRef.value?.layers?.find((l: any) => l.id === id);
  return m?.count ?? "—";
}

function zoomIn() {
  if (map) map.zoomIn(0.5);
}

function zoomOut() {
  if (map) map.zoomOut(0.5);
}

function zoneStyle(feature: any) {
  const p = feature?.properties || {};
  if (p.kind === "campus") {
    return {
      color: "#7fe3ff",
      weight: 1.4,
      opacity: 0.62,
      fillColor: "#17618f",
      fillOpacity: 0.1,
      dashArray: "5 4",
    };
  }
  const fill = typeof p.color === "string" && /^#[0-9a-fA-F]{3,8}$/.test(p.color) ? p.color : "#66ccff";
  return {
    color: fill,
    weight: 0.7,
    opacity: 0.5,
    fillColor: fill,
    fillOpacity: 0.085,
  };
}

const ROAD_STYLES: Record<string, { color: string; weight: number; opacity: number; dashArray?: string }> = {
  trunk: { color: "#2f79b5", weight: 2.4, opacity: 0.56 },
  primary: { color: "#2f79b5", weight: 2.1, opacity: 0.54 },
  secondary: { color: "#3272a3", weight: 1.8, opacity: 0.5 },
  tertiary: { color: "#336a94", weight: 1.4, opacity: 0.46 },
  residential: { color: "#2c5d84", weight: 1.1, opacity: 0.46 },
  unclassified: { color: "#2c5d84", weight: 1, opacity: 0.42 },
  service: { color: "#285478", weight: 0.8, opacity: 0.36 },
  footway: { color: "#4b9cc7", weight: 1, opacity: 0.44, dashArray: "2 3" },
  pedestrian: { color: "#4b9cc7", weight: 1.1, opacity: 0.44, dashArray: "2 3" },
  steps: { color: "#4b9cc7", weight: 1, opacity: 0.44, dashArray: "2 3" },
  path: { color: "#4b9cc7", weight: 0.9, opacity: 0.38, dashArray: "2 3" },
  cycleway: { color: "#3f8fb5", weight: 0.9, opacity: 0.38 },
};

function roadStyle(feature: any) {
  const hw = String(feature?.properties?.highway || "");
  const base = hw.replace(/_link$/, "");
  const s = ROAD_STYLES[hw] || ROAD_STYLES[base] || { color: "#2a5275", weight: 0.7, opacity: 0.3 };
  return { ...s, lineCap: "round", lineJoin: "round" };
}

function buildingStyle(feature: any) {
  const p = feature?.properties || {};
  const named = Boolean(p.name);
  return {
    color: "#5f9bc0",
    weight: 0.55,
    opacity: named ? 0.5 : 0.34,
    fillColor: "#6fb5d8",
    fillOpacity: named ? 0.16 : 0.09,
  };
}

const POI_TYPES: Record<string, { color: string; radius: number; label: string }> = {
  stop: { color: "#ffe066", radius: 4.6, label: "站点" },
  gate: { color: "#c2f4ff", radius: 4.2, label: "校门" },
  canteen: { color: "#ffb35c", radius: 4.2, label: "食堂" },
  dormitory: { color: "#9bd3ff", radius: 3.8, label: "宿舍" },
  college: { color: "#6fe3ff", radius: 3.9, label: "学院" },
  building: { color: "#7cc7f2", radius: 3.6, label: "建筑" },
  landmark: { color: "#ffffff", radius: 4.2, label: "地标" },
};

function poiStyle(p: any) {
  const t = POI_TYPES[String(p.type)] || { color: "#7cc7f2", radius: 3.6, label: "地点" };
  return {
    radius: t.radius,
    color: "#03192e",
    weight: 1,
    opacity: 0.9,
    fillColor: t.color,
    fillOpacity: 0.95,
  };
}

function poiTip(p: any): string {
  const name = String(p.short_name || p.name || "地点");
  const t = POI_TYPES[String(p.type)]?.label || "地点";
  const campus = p.campus ? ` · ${p.campus}` : "";
  return `${name} · ${t}${campus}`;
}

function escapeHtml(s: any): string {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function toLatLngs(geometry: any): [number, number][] {
  const out: [number, number][] = [];
  if (!Array.isArray(geometry)) return out;
  geometry.forEach((pos: any) => {
    if (Array.isArray(pos) && pos.length >= 2) {
      const lon = Number(pos[0]);
      const lat = Number(pos[1]);
      if (Number.isFinite(lon) && Number.isFinite(lat)) out.push([lat, lon]);
    }
  });
  return out;
}

function endpointOf(place: any): [number, number] | null {
  if (!place) return null;
  const lat = Number(place.lat);
  const lon = Number(place.lon);
  if (Number.isFinite(lat) && Number.isFinite(lon)) return [lat, lon];
  return null;
}

function selectedJourney(): Journey | null {
  if (!props.journeys?.length) return null;
  return props.journeys.find((j) => j.journey_id === props.selectedId) || props.journeys[0];
}

function selectedPad(L: any): { paddingTopLeft: any; paddingBottomRight: any } {
  const size = map ? map.getSize() : { x: 1000, y: 700 };
  let l = Math.max(0, Number(props.pad?.left) || 0);
  let t = Math.max(0, Number(props.pad?.top) || 0);
  let r = Math.max(0, Number(props.pad?.right) || 0);
  let b = Math.max(0, Number(props.pad?.bottom) || 0);
  const maxW = Math.max(0, size.x - 140);
  const maxH = Math.max(0, size.y - 120);
  if (l + r > maxW && l + r > 0) {
    const k = maxW / (l + r);
    l *= k;
    r *= k;
  }
  if (t + b > maxH && t + b > 0) {
    const k = maxH / (t + b);
    t *= k;
    b *= k;
  }
  return { paddingTopLeft: L.point(l, t), paddingBottomRight: L.point(r, b) };
}

function journeyBounds(L: any, journey: Journey): any {
  const bounds = L.latLngBounds([]);
  journey.legs.forEach((leg) => {
    if ((leg as any).geometry) {
      toLatLngs((leg as any).geometry).forEach((ll) => bounds.extend(ll));
    }
    const a = endpointOf((leg as any).from);
    const c = endpointOf((leg as any).to);
    if (a) bounds.extend(a);
    if (c) bounds.extend(c);
  });
  return bounds;
}

function manifestBounds(L: any): any {
  const b = manifestRef.value?.bounds || FALLBACK_BOUNDS;
  return L.latLngBounds([b.south, b.west], [b.north, b.east]);
}

function fitSelected(animate: boolean) {
  if (!map || !leafletLib) return;
  const L = leafletLib;
  const sel = selectedJourney();
  let bounds = sel ? journeyBounds(L, sel) : null;
  if (!bounds || !bounds.isValid()) bounds = manifestBounds(L);
  if (!bounds || !bounds.isValid()) return;
  const pad = selectedPad(L);
  try {
    map.fitBounds(bounds, {
      paddingTopLeft: pad.paddingTopLeft,
      paddingBottomRight: pad.paddingBottomRight,
      maxZoom: 17.5,
      animate,
      duration: 0.45,
    });
  } catch (_e) {
    map.fitBounds(bounds, { maxZoom: 17.5, animate: false });
  }
}

function drawJourney(L: any, journey: Journey, isSel: boolean) {
  const addPolyline = (latlngs: [number, number][], opts: any) => {
    if (!latlngs.length) return;
    L.polyline(latlngs, {
      renderer: routeRenderer,
      interactive: false,
      lineCap: "round",
      lineJoin: "round",
      ...opts,
    }).addTo(routeGroup);
  };

  journey.legs.forEach((leg: any) => {
    if (leg.mode === "walk") {
      const pts = toLatLngs(leg.geometry);
      if (pts.length >= 2) {
        if (isSel) {
          addPolyline(pts, { color: "#eaf7ff", weight: 7.6, opacity: 0.82 });
          addPolyline(pts, { color: "#2f95ff", weight: 4.2, opacity: 1 });
        } else {
          addPolyline(pts, { color: "#6fb8ff", weight: 2, opacity: 0.3, dashArray: "1 7" });
        }
      }
      return;
    }
    if (leg.mode === "campus_bus") {
      const pts = toLatLngs(leg.geometry);
      let drawPts = pts;
      let fallback = false;
      if (drawPts.length < 2) {
        const from = endpointOf(leg.from);
        const to = endpointOf(leg.to);
        if (!from || !to) return;
        // 线路几何暂缺时：以浅蓝直线虚线连接起终点，保持整条路线连续，明确区别于真实线路几何。
        drawPts = [from, to];
        fallback = true;
      }
      if (isSel) {
        if (fallback) {
          addPolyline(drawPts, { color: "#e8f7ff", weight: 6.2, opacity: 0.42, dashArray: "4 8" });
          addPolyline(drawPts, { color: "#9fdfff", weight: 2.6, opacity: 1, dashArray: "4 8" });
        } else {
          addPolyline(drawPts, { color: "#fff1fb", weight: 7.4, opacity: 0.78 });
          addPolyline(drawPts, { color: "#ff76c8", weight: 3.6, opacity: 1, dashArray: "8 6" });
        }
        if (!fallback) {
          const start = drawPts[0];
          const end = drawPts[drawPts.length - 1];
          const mid: [number, number] = [(start[0] + end[0]) / 2, (start[1] + end[1]) / 2];
          const label = `${leg.line_name || "校园巴士"}${leg.direction ? ` · ${leg.direction}` : ""}`;
          const chipStyle = "position:absolute;left:0;top:0;transform:translate(-50%,-50%);white-space:nowrap;font-family:var(--font-mono);font-size:10px;font-weight:700;letter-spacing:0.02em;color:#2b0820;background:#ff8fd4;border:1px solid #ffffff;padding:2px 7px;border-radius:2px;box-shadow:0 4px 12px rgba(0,0,0,0.35);pointer-events:none;";
          const html = `<div class="mc-bus-chip" style="${chipStyle}">${escapeHtml(label)}</div>`;
          L.marker(mid, {
            icon: L.divIcon({ className: "mc-divicon", html, iconSize: [0, 0], iconAnchor: [0, 0] }),
            interactive: false,
            zIndexOffset: 900,
          }).addTo(routeGroup);
        }
      } else if (fallback) {
        addPolyline(drawPts, { color: "#9fdfff", weight: 1.8, opacity: 0.38, dashArray: "4 8" });
      } else {
        addPolyline(drawPts, { color: "#ff9ed8", weight: 2.2, opacity: 0.28, dashArray: "6 7" });
      }
    }
  });

  const firstLeg: any = journey.legs[0];
  const lastLeg: any = journey.legs[journey.legs.length - 1];
  const start = endpointOf(firstLeg?.from) || (firstLeg?.geometry ? toLatLngs(firstLeg.geometry)[0] : null);
  const end = endpointOf(lastLeg?.to) || (lastLeg?.geometry ? toLatLngs(lastLeg.geometry).slice(-1)[0] : null);

  const addPin = (ll: [number, number] | null, letter: "A" | "B", name: string, extraClass: string) => {
    if (!ll) return;
    const isEnd = extraClass === "is-end";
    const badgeBg = isEnd ? "#6fe3ff" : "#ffe066";
    const badgeGlow = isEnd
      ? "0 0 0 2px rgba(111,227,255,0.26), 0 6px 14px rgba(0,0,0,0.42)"
      : "0 0 0 2px rgba(255,224,102,0.26), 0 6px 14px rgba(0,0,0,0.42)";
    // Leaflet 动态插入的元素拿不到 scoped 样式，这里直接内联，确保 A/B 名称在深色地图上可读
    const html =
      `<div class="mc-pin ${extraClass}" style="position:absolute;left:0;top:0;display:flex;flex-direction:column;align-items:center;gap:4px;transform:translate(-50%,${isEnd ? "0" : "-100%"});pointer-events:none;white-space:nowrap;opacity:${isSel ? "1" : "0.4"};">` +
      `<div class="mc-pin-badge" style="width:24px;height:24px;border-radius:50%;display:flex;align-items:center;justify-content:center;font-family:var(--font-mono);font-weight:700;font-size:12px;color:#031426;background:${badgeBg};border:2px solid #ffffff;box-shadow:${badgeGlow};">${letter}</div>` +
      `<div class="mc-pin-name" style="max-width:180px;overflow:hidden;text-overflow:ellipsis;font-size:12px;font-weight:600;letter-spacing:0.01em;line-height:1.35;color:#ffffff;background:rgba(255,255,255,0.22);border:1px solid rgba(255,255,255,0.55);padding:3px 9px;border-radius:9px;box-shadow:0 4px 14px rgba(0,0,0,0.32);text-shadow:0 1px 2px rgba(0,0,0,0.55);backdrop-filter:blur(3px);-webkit-backdrop-filter:blur(3px);">${escapeHtml(name)}</div>` +
      `</div>`;
    L.marker(ll, {
      icon: L.divIcon({ className: "mc-divicon", html, iconSize: [0, 0], iconAnchor: [0, 0] }),
      interactive: false,
      zIndexOffset: 1200,
    }).addTo(routeGroup);
  };

  addPin(start, "A", firstLeg?.from?.name || "起点", "is-start");
  addPin(end, "B", lastLeg?.to?.name || "终点", "is-end");
}

function renderRoutes(fit: boolean) {
  if (!map || !leafletLib || !routeGroup) return;
  const L = leafletLib;
  routeGroup.clearLayers();
  const sel = selectedJourney();
  const ordered: Journey[] = [];
  if (sel) {
    props.journeys.forEach((j) => {
      if (sel && j.journey_id === sel.journey_id) return;
      ordered.push(j);
    });
    ordered.push(sel);
  } else {
    props.journeys.forEach((j) => ordered.push(j));
  }
  ordered.forEach((j) => {
    drawJourney(L, j, Boolean(sel && j.journey_id === sel.journey_id));
  });
  if (fit) fitSelected(true);
}

function handleResize() {
  if (!map) return;
  if (resizeTimer) clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => {
    if (!map) return;
    try {
      map.invalidateSize();
    } catch (_e) {
      /* noop */
    }
    fitSelected(false);
  }, 160);
}

watch(
  () => props.selectedId,
  () => {
    if (map) renderRoutes(true);
  }
);

watch(
  () => props.journeys,
  () => {
    if (map) renderRoutes(true);
  },
  { deep: true }
);

watch(
  () => props.pad,
  () => {
    if (!map) return;
    try {
      map.invalidateSize();
    } catch (_e) {
      /* noop */
    }
    fitSelected(true);
  },
  { deep: true }
);

onMounted(() => {
  // #ifdef H5
  initMap();
  window.addEventListener("resize", handleResize);
  // #endif
  // #ifndef H5
  loading.value = false;
  errorMsg.value = "离线地图目前仅在 H5 端渲染（小程序端仅保留路由与文本面板）。";
  // #endif
});

onUnmounted(() => {
  // #ifdef H5
  window.removeEventListener("resize", handleResize);
  // #endif
  if (resizeTimer) clearTimeout(resizeTimer);
  destroyMap();
});
</script>

<style scoped>
.mc-root {
  position: absolute;
  inset: 0;
  overflow: hidden;
  background-color: #04162b;
  background-image:
    radial-gradient(circle at 50% 42%, rgba(21, 91, 152, 0.42) 0%, rgba(4, 19, 36, 0.88) 62%, #020d1a 100%),
    linear-gradient(rgba(90, 196, 255, 0.065) 1px, transparent 1px),
    linear-gradient(90deg, rgba(90, 196, 255, 0.065) 1px, transparent 1px);
  background-size: 100% 100%, 44px 44px, 44px 44px;
}

.mc-root::before {
  content: "";
  position: absolute;
  left: 0;
  right: 0;
  top: 0;
  height: 2px;
  z-index: 5;
  background: linear-gradient(90deg, transparent, rgba(111, 227, 255, 0.5) 30%, rgba(255, 230, 102, 0.55) 50%, rgba(111, 227, 255, 0.5) 70%, transparent);
  opacity: 0.5;
  pointer-events: none;
}

.mc-canvas {
  position: absolute;
  inset: 0;
  z-index: 2;
  width: 100%;
  height: 100%;
  background: transparent;
}

.mc-vignette {
  position: absolute;
  inset: 0;
  z-index: 500;
  pointer-events: none;
  background: radial-gradient(ellipse at 50% 46%, transparent 52%, rgba(1, 9, 20, 0.52) 100%);
}

.mc-status {
  position: absolute;
  left: 50%;
  top: 46%;
  transform: translate(-50%, -50%);
  z-index: 1200;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  padding: 16px 22px;
  max-width: min(360px, 86vw);
  background: rgba(4, 21, 40, 0.9);
  border: 1px solid rgba(111, 227, 255, 0.34);
  border-radius: 10px;
  box-shadow: 0 12px 34px rgba(0, 0, 0, 0.45);
  backdrop-filter: blur(6px);
}

.mc-status.is-error {
  border-color: rgba(255, 216, 107, 0.5);
}

.mc-status-text {
  font-size: 12px;
  line-height: 1.55;
  color: #e2f5ff;
  text-align: center;
  word-break: break-word;
}

.mc-status-sub {
  font-size: 8.5px;
  letter-spacing: 0.16em;
  color: #7fb8da;
}

.mc-spinner {
  width: 18px;
  height: 18px;
  border-radius: 50%;
  border: 2px solid rgba(111, 227, 255, 0.22);
  border-top-color: #ffe066;
  animation: mc-spin 0.9s linear infinite;
}

@keyframes mc-spin {
  to {
    transform: rotate(360deg);
  }
}

.mc-retry {
  margin-top: 2px;
  padding: 5px 18px;
  font-size: 11.5px;
  font-weight: 600;
  color: #06192e;
  background: linear-gradient(120deg, #ffe066, #ffcf33);
  border-radius: 8px;
  cursor: pointer;
}

.mc-retry-hover {
  filter: brightness(1.08);
}

.mc-toolbar {
  position: absolute;
  left: 50%;
  bottom: 22px;
  transform: translateX(-50%);
  z-index: 1000;
  display: flex;
  gap: 6px;
  padding: 5px;
  background: rgba(4, 20, 38, 0.78);
  border: 1px solid rgba(111, 227, 255, 0.3);
  border-radius: 10px;
  box-shadow: 0 10px 26px rgba(0, 0, 0, 0.36);
  backdrop-filter: blur(8px);
}

/* From Uiverse.io by OnCloud125252 - https://uiverse.io/OnCloud125252/angry-dragonfly-77
   MIT License, Copyright (c) OnCloud125252 (OnCloud) */
.mc-btn {
  --mc-btn-side: 36px;
  --mc-btn-tri: 12px;
  position: relative;
  overflow: hidden;
  width: var(--mc-btn-side);
  height: 34px;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 8px;
  border: 1px solid rgba(111, 227, 255, 0.16);
  background: rgba(10, 44, 78, 0.42);
  cursor: pointer;
  transition: background 0.15s ease, border-color 0.15s ease;
}

.mc-btn::before {
  position: absolute;
  content: "";
  top: 0;
  right: 0;
  width: 0;
  height: 0;
  border-width: 0 var(--mc-btn-tri) var(--mc-btn-tri) 0;
  border-style: solid;
  border-color: transparent #ffffff transparent transparent;
  transition-timing-function: ease-in-out;
  transition-duration: 0.2s;
  pointer-events: none;
}

.mc-btn:hover,
.mc-btn:focus-visible {
  cursor: pointer;
}

.mc-btn:hover::before,
.mc-btn:focus-visible::before {
  --mc-btn-tri: calc(var(--mc-btn-side) * 2);
}

.mc-btn > .ui-icon {
  position: relative;
  z-index: 1;
  transition-timing-function: ease-in-out;
  transition-duration: 0.2s;
  transition-property: transform, color;
}

.mc-btn:hover > .ui-icon,
.mc-btn:focus-visible > .ui-icon {
  color: #06192e !important;
  transform: rotate(180deg);
}

.mc-btn-hover {
  background: rgba(31, 122, 224, 0.5);
  border-color: rgba(111, 227, 255, 0.55);
}

.mc-btn.active {
  background: rgba(255, 224, 102, 0.18);
  border-color: rgba(255, 224, 102, 0.7);
}

.mc-panel {
  position: absolute;
  left: 50%;
  bottom: 78px;
  transform: translateX(-50%);
  z-index: 1001;
  width: 252px;
  max-height: min(70vh, 460px);
  overflow-y: auto;
  padding: 12px 12px 10px;
  background: linear-gradient(160deg, rgba(6, 26, 48, 0.96), rgba(4, 18, 34, 0.96));
  border: 1px solid rgba(111, 227, 255, 0.4);
  border-radius: 10px;
  box-shadow: 0 18px 44px rgba(0, 0, 0, 0.48);
  backdrop-filter: blur(10px);
}

.mc-panel-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding-bottom: 9px;
  margin-bottom: 4px;
  border-bottom: 1px solid rgba(111, 227, 255, 0.16);
}

.mc-panel-title-wrap {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.mc-panel-kicker {
  font-size: 8.5px;
  font-weight: 700;
  letter-spacing: 0.18em;
  color: #ffe066;
}

.mc-panel-title {
  font-size: 13px;
  font-weight: 700;
  letter-spacing: 0.08em;
  color: #eaf8ff;
}

.mc-panel-close {
  width: 24px;
  height: 24px;
  display: flex;
  align-items: center;
  justify-content: center;
  border: 1px solid rgba(111, 227, 255, 0.22);
  border-radius: 8px;
  background: rgba(10, 44, 78, 0.38);
  cursor: pointer;
}

.mc-layer-row {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 2px;
  border-bottom: 1px dashed rgba(111, 227, 255, 0.1);
  cursor: pointer;
}

.mc-layer-row.disabled {
  opacity: 0.38;
  cursor: default;
}

.mc-check {
  width: 14px;
  height: 14px;
  flex-shrink: 0;
  border: 1px solid rgba(111, 227, 255, 0.45);
  border-radius: 6px;
  background: rgba(5, 22, 40, 0.7);
  display: flex;
  align-items: center;
  justify-content: center;
}

.mc-check.on {
  background: rgba(255, 224, 102, 0.9);
  border-color: #ffe066;
}

.mc-check-dot {
  width: 6px;
  height: 6px;
  border-radius: 1px;
  background: #06192e;
  opacity: 0;
}

.mc-check.on .mc-check-dot {
  opacity: 1;
}

.mc-layer-texts {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 1px;
  min-width: 0;
}

.mc-layer-name {
  font-size: 11.5px;
  font-weight: 600;
  color: #dff3ff;
}

.mc-layer-desc {
  font-size: 9.5px;
  color: #7fa8c8;
}

.mc-layer-count {
  font-size: 10px;
  font-weight: 600;
  color: #a9d6f5;
}

.mc-legend {
  margin-top: 10px;
  padding-top: 9px;
  border-top: 1px solid rgba(111, 227, 255, 0.16);
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.lg-row {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 10px;
  color: #a9c9e1;
}

.lg-line {
  width: 26px;
  height: 4px;
  border-radius: 2px;
  flex-shrink: 0;
}

.lg-line.walk {
  background: #2f95ff;
  box-shadow: 0 0 0 1.5px rgba(234, 247, 255, 0.75);
}

.lg-line.bus {
  height: 0;
  border-top: 3px dashed #ff76c8;
  background: transparent;
}

.lg-line.bus-fallback {
  height: 0;
  border-top: 2px dashed #9fdfff;
  background: transparent;
}

.lg-line.alt {
  height: 0;
  border-top: 2px dashed #6fb8ff;
  background: transparent;
  opacity: 0.55;
}

.lg-pins {
  width: 26px;
  display: flex;
  gap: 2px;
  flex-shrink: 0;
}

.lg-pin {
  width: 12px;
  height: 12px;
  border-radius: 50%;
  font-family: var(--font-mono);
  font-size: 7px;
  font-weight: 700;
  line-height: 12px;
  text-align: center;
  color: #06192e;
}

.lg-pin.a {
  background: #ffe066;
}

.lg-pin.b {
  background: #6fe3ff;
}

.mc-panel-foot {
  display: block;
  margin-top: 9px;
  font-size: 8.5px;
  letter-spacing: 0.06em;
  color: #6f9ab9;
}

@media (max-width: 1023px) {
  .mc-toolbar {
    left: auto;
    right: 12px;
    bottom: auto;
    top: 86px;
    transform: none;
    flex-direction: column;
  }
  .mc-panel {
    left: auto;
    right: 12px;
    bottom: auto;
    top: 138px;
    transform: none;
    width: 236px;
    max-width: calc(100vw - 24px);
    max-height: 54vh;
  }
}
</style>

<style>
/* Leaflet 动态 DOM（scoped 样式无法命中），统一在这里覆盖 */
.leaflet-container {
  background: transparent !important;
  font-family: inherit;
  outline: none;
}

.leaflet-container a {
  color: #6fe3ff;
}

.mc-divicon {
  background: transparent;
  border: none;
}

.mc-pin {
  position: absolute;
  left: 0;
  top: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  transform: translate(-50%, -100%);
  pointer-events: none;
  white-space: nowrap;
}

.mc-pin.is-end {
  transform: translate(-50%, 0);
}

.mc-pin.is-dim {
  opacity: 0.38;
}

.mc-pin-badge {
  width: 24px;
  height: 24px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  font-family: var(--font-mono);
  font-weight: 700;
  font-size: 12px;
  color: #031426;
  background: #ffe066;
  border: 2px solid #ffffff;
  box-shadow: 0 0 0 2px rgba(255, 224, 102, 0.26), 0 6px 14px rgba(0, 0, 0, 0.42);
}

.mc-pin.is-end .mc-pin-badge {
  background: #6fe3ff;
  box-shadow: 0 0 0 2px rgba(111, 227, 255, 0.26), 0 6px 14px rgba(0, 0, 0, 0.42);
}

.mc-pin-name {
  max-width: 180px;
  overflow: hidden;
  text-overflow: ellipsis;
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.01em;
  line-height: 1.35;
  color: #ffffff;
  background: rgba(255, 255, 255, 0.22);
  border: 1px solid rgba(255, 255, 255, 0.55);
  padding: 3px 9px;
  border-radius: 9px;
  box-shadow: 0 4px 14px rgba(0, 0, 0, 0.32);
  text-shadow: 0 1px 2px rgba(0, 0, 0, 0.55);
  backdrop-filter: blur(3px);
  -webkit-backdrop-filter: blur(3px);
}

.mc-bus-chip {
  position: absolute;
  left: 0;
  top: 0;
  transform: translate(-50%, -50%);
  white-space: nowrap;
  font-family: var(--font-mono);
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.02em;
  color: #2b0820;
  background: #ff8fd4;
  border: 1px solid #ffffff;
  padding: 2px 7px;
  border-radius: 6px;
  box-shadow: 0 4px 12px rgba(0, 0, 0, 0.35);
  pointer-events: none;
}

.leaflet-tooltip.mc-tip {
  background: rgba(5, 24, 44, 0.95);
  border: 1px solid rgba(111, 227, 255, 0.42);
  color: #dcf4ff;
  border-radius: 6px;
  font-family: inherit;
  font-size: 11px;
  padding: 5px 8px;
  box-shadow: 0 6px 16px rgba(0, 0, 0, 0.36);
}

.leaflet-tooltip-top.mc-tip::before {
  border-top-color: rgba(111, 227, 255, 0.42);
}

.leaflet-tooltip-bottom.mc-tip::before {
  border-bottom-color: rgba(111, 227, 255, 0.42);
}

.leaflet-pane.mc-routes svg path {
  filter: drop-shadow(0 0 3px rgba(72, 180, 255, 0.5));
}
</style>
