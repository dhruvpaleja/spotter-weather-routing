import { forwardRef, useEffect, useImperativeHandle, useRef } from "react";
import * as maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?url";
import type { FeatureCollection } from "geojson";
import { HeatCanvas } from "../map/heatCanvas";
import { positionAt } from "../map/geometry";
import { RISK_COLORS, ROUTE_COLORS } from "../risk";
import { escapeHtml, fmtDateTime } from "../format";
import type { Checkpoint, HeatLayer, HeatmapResponse, PlanResponse, RouteOption } from "../types";

const STYLE_URL = "https://tiles.openfreemap.org/styles/positron";

// MapLibre 6 ships its worker as a separate module; let Vite fingerprint it.
maplibregl.setWorkerUrl(workerUrl);

export interface MapHandle {
  setHour(hour: number): void;
  focusCheckpoint(routeId: string, index: number): void;
}

interface Props {
  plan: PlanResponse | null;
  heat: HeatmapResponse | null;
  heatLayer: HeatLayer;
  showHeat: boolean;
  selectedRoute: string | null;
  onSelectRoute(id: string): void;
}

const empty: FeatureCollection = { type: "FeatureCollection", features: [] };

function riskColorExpr(): maplibregl.ExpressionSpecification {
  return [
    "match",
    ["get", "risk"],
    "Low", RISK_COLORS.Low,
    "Moderate", RISK_COLORS.Moderate,
    "High", RISK_COLORS.High,
    "Severe", RISK_COLORS.Severe,
    "No Travel", RISK_COLORS["No Travel"],
    "#888",
  ];
}

function routeColorExpr(): maplibregl.ExpressionSpecification {
  return ["match", ["get", "id"], "A", ROUTE_COLORS.A, "B", ROUTE_COLORS.B, "C", ROUTE_COLORS.C, "#475569"];
}

function routesGeoJSON(plan: PlanResponse | null, selected: string | null): FeatureCollection {
  if (!plan) return empty;
  return {
    type: "FeatureCollection",
    features: plan.routes.map((r) => ({
      type: "Feature",
      properties: {
        id: r.id,
        recommended: r.recommended,
        selected: r.id === selected,
        sort: (r.id === selected ? 10 : 0) + (r.recommended ? 5 : 0),
      },
      geometry: { type: "LineString", coordinates: r.geometry },
    })),
  };
}

function checkpointsGeoJSON(plan: PlanResponse | null, selected: string | null): FeatureCollection {
  if (!plan) return empty;
  return {
    type: "FeatureCollection",
    features: plan.routes.flatMap((r) =>
      r.checkpoints.map((c) => ({
        type: "Feature" as const,
        id: `${r.id}-${c.index}`,
        properties: {
          route: r.id,
          index: c.index,
          risk: c.risk,
          score: c.risk_score,
          selected: r.id === selected,
          sort: (r.id === selected ? 100 : 0) + c.risk_score,
        },
        geometry: { type: "Point" as const, coordinates: [c.lon, c.lat] },
      })),
    ),
  };
}

function popupHtml(route: RouteOption, c: Checkpoint): string {
  const factor = (name: string, value: string, level: string) =>
    `<div class="pp-row"><span>${name}</span><b>${value}</b><i class="dot" style="background:${RISK_COLORS[level as keyof typeof RISK_COLORS]}" title="${level}"></i></div>`;
  return `
    <div class="pp">
      <div class="pp-head">
        <span class="pp-route" style="--c:${ROUTE_COLORS[route.id]}">${route.label}</span>
        <span class="pp-mile">mile ${Math.round(c.mile)}</span>
      </div>
      <div class="pp-risk" style="--rc:${RISK_COLORS[c.risk]}">${c.risk}</div>
      <div class="pp-eta">ETA ${escapeHtml(fmtDateTime(c.eta))}<br><span>+${c.hours_from_departure.toFixed(1)} h after departure</span></div>
      ${factor("Wind", `${c.wind_mph.toFixed(0)} mph <small>gust ${c.gust_mph.toFixed(0)}</small>`, c.factors.wind)}
      ${factor("Rain", `${c.rain_in_hr.toFixed(2)} in/hr`, c.factors.rain)}
      ${factor("Snow", `${c.snow_in_hr.toFixed(2)} in/hr`, c.factors.snow)}
      <ul class="pp-reasons">${c.reasons.map((r) => `<li>${escapeHtml(r)}</li>`).join("")}</ul>
    </div>`;
}

export const MapView = forwardRef<MapHandle, Props>(function MapView(
  { plan, heat, heatLayer, showHeat, selectedRoute, onSelectRoute },
  ref,
) {
  const container = useRef<HTMLDivElement>(null);
  const tooltip = useRef<HTMLDivElement>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const readyRef = useRef(false);
  const heatCanvas = useRef(new HeatCanvas());
  const hourRef = useRef(0);
  const planRef = useRef(plan);
  const heatRef = useRef(heat);
  const popupRef = useRef<maplibregl.Popup | null>(null);
  const onSelectRef = useRef(onSelectRoute);
  planRef.current = plan;
  heatRef.current = heat;
  onSelectRef.current = onSelectRoute;

  const updateTrucks = () => {
    const map = mapRef.current;
    const p = planRef.current;
    if (!map || !readyRef.current) return;
    const src = map.getSource("trucks") as maplibregl.GeoJSONSource | undefined;
    if (!src) return;
    if (!p) {
      src.setData(empty);
      return;
    }
    src.setData({
      type: "FeatureCollection",
      features: p.routes.map((r) => {
        const { lngLat, arrived } = positionAt(r, hourRef.current);
        return {
          type: "Feature",
          properties: { id: r.id, arrived },
          geometry: { type: "Point", coordinates: lngLat },
        };
      }),
    });
  };

  const openPopup = (routeId: string, index: number, lngLat?: [number, number]) => {
    const map = mapRef.current;
    const route = planRef.current?.routes.find((r) => r.id === routeId);
    const cp = route?.checkpoints[index];
    if (!map || !route || !cp) return;
    popupRef.current?.remove();
    popupRef.current = new maplibregl.Popup({ maxWidth: "280px", offset: 10, className: "cp-popup" })
      .setLngLat(lngLat ?? [cp.lon, cp.lat])
      .setHTML(popupHtml(route, cp))
      .addTo(map);
  };

  useImperativeHandle(ref, () => ({
    setHour(hour: number) {
      hourRef.current = hour;
      heatCanvas.current.setHour(hour);
      updateTrucks();
    },
    focusCheckpoint(routeId: string, index: number) {
      const cp = planRef.current?.routes.find((r) => r.id === routeId)?.checkpoints[index];
      if (!cp || !mapRef.current) return;
      mapRef.current.easeTo({ center: [cp.lon, cp.lat], zoom: Math.max(mapRef.current.getZoom(), 7), duration: 600 });
      openPopup(routeId, index);
    },
  }));

  // Create the map once.
  useEffect(() => {
    const map = new maplibregl.Map({
      container: container.current!,
      style: STYLE_URL,
      center: [-97.5, 38.5],
      zoom: 3.6,
      attributionControl: { compact: true },
      dragRotate: false,
      pitchWithRotate: false,
    });
    map.touchZoomRotate.disableRotation();
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
    map.addControl(new maplibregl.ScaleControl({ unit: "imperial" }), "top-right");
    mapRef.current = map;

    map.on("load", () => {
      const firstSymbol = map.getStyle().layers.find((l) => l.type === "symbol")?.id;

      map.addSource("routes", { type: "geojson", data: empty });
      map.addSource("checkpoints", { type: "geojson", data: empty });
      map.addSource("trucks", { type: "geojson", data: empty });
      map.addSource("endpoints", { type: "geojson", data: empty });

      // Recommended route glow sits under everything else.
      map.addLayer(
        {
          id: "route-glow",
          type: "line",
          source: "routes",
          filter: ["==", ["get", "recommended"], true],
          layout: { "line-join": "round", "line-cap": "round" },
          paint: { "line-color": routeColorExpr(), "line-width": 16, "line-opacity": 0.16, "line-blur": 4 },
        },
        firstSymbol,
      );
      map.addLayer({
        id: "route-casing",
        type: "line",
        source: "routes",
        layout: { "line-join": "round", "line-cap": "round", "line-sort-key": ["get", "sort"] },
        paint: {
          "line-color": "#ffffff",
          "line-width": ["case", ["get", "selected"], 9, 6],
          "line-opacity": ["case", ["get", "selected"], 1, 0.8],
        },
      });
      map.addLayer({
        id: "route-line",
        type: "line",
        source: "routes",
        layout: { "line-join": "round", "line-cap": "round", "line-sort-key": ["get", "sort"] },
        paint: {
          "line-color": routeColorExpr(),
          "line-width": ["case", ["get", "selected"], 5.5, 3.5],
          "line-opacity": ["case", ["get", "selected"], 1, 0.55],
        },
      });
      map.addLayer({
        id: "checkpoints",
        type: "circle",
        source: "checkpoints",
        layout: { "circle-sort-key": ["get", "sort"] },
        paint: {
          "circle-color": riskColorExpr(),
          "circle-radius": ["interpolate", ["linear"], ["zoom"], 4, ["case", ["get", "selected"], 4, 2.5], 9, ["case", ["get", "selected"], 8, 5]],
          "circle-stroke-color": "#ffffff",
          "circle-stroke-width": ["case", ["get", "selected"], 1.5, 1],
          "circle-opacity": ["case", ["get", "selected"], 1, 0.7],
          "circle-stroke-opacity": ["case", ["get", "selected"], 1, 0.7],
        },
      });
      map.addLayer({
        id: "endpoints",
        type: "circle",
        source: "endpoints",
        paint: {
          "circle-radius": 7,
          "circle-color": "#0f172a",
          "circle-stroke-color": "#ffffff",
          "circle-stroke-width": 2.5,
        },
      });
      map.addLayer({
        id: "endpoint-labels",
        type: "symbol",
        source: "endpoints",
        layout: {
          "text-field": ["get", "name"],
          "text-font": ["Noto Sans Bold"],
          "text-size": 12,
          "text-offset": [0, 1.3],
          "text-anchor": "top",
        },
        paint: { "text-color": "#0f172a", "text-halo-color": "#ffffff", "text-halo-width": 1.6 },
      });
      map.addLayer({
        id: "trucks",
        type: "circle",
        source: "trucks",
        paint: {
          "circle-radius": 10,
          "circle-color": routeColorExpr(),
          "circle-stroke-color": "#ffffff",
          "circle-stroke-width": 2.5,
          "circle-opacity": ["case", ["get", "arrived"], 0.5, 1],
        },
      });
      map.addLayer({
        id: "truck-labels",
        type: "symbol",
        source: "trucks",
        layout: {
          "text-field": ["get", "id"],
          "text-font": ["Noto Sans Bold"],
          "text-size": 11,
          "text-allow-overlap": true,
          "text-ignore-placement": true,
        },
        paint: { "text-color": "#ffffff" },
      });

      map.on("click", "checkpoints", (e) => {
        const f = e.features?.[0];
        if (!f) return;
        const { route, index } = f.properties as { route: string; index: number };
        openPopup(route, Number(index), (f.geometry as GeoJSON.Point).coordinates as [number, number]);
      });
      map.on("click", "route-line", (e) => {
        if (map.queryRenderedFeatures(e.point, { layers: ["checkpoints"] }).length) return;
        const id = e.features?.[0]?.properties?.id as string | undefined;
        if (id) onSelectRef.current(id);
      });
      for (const layer of ["checkpoints", "route-line"]) {
        map.on("mouseenter", layer, () => (map.getCanvas().style.cursor = "pointer"));
        map.on("mouseleave", layer, () => (map.getCanvas().style.cursor = ""));
      }

      map.on("mousemove", (e) => showHeatTooltip(e));
      map.on("mouseout", () => tooltip.current && (tooltip.current.style.display = "none"));

      readyRef.current = true;
      syncData();
      syncHeat();
    });

    return () => {
      readyRef.current = false;
      map.remove();
      mapRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const showHeatTooltip = (e: maplibregl.MapMouseEvent) => {
    const tip = tooltip.current;
    const g = heatRef.current;
    const map = mapRef.current;
    if (!tip || !map) return;
    const overFeature = map.queryRenderedFeatures(e.point, { layers: ["checkpoints", "trucks"] }).length > 0;
    const vis = map.getLayer("heat") && map.getLayoutProperty("heat", "visibility") !== "none";
    if (!g || !vis || overFeature) {
      tip.style.display = "none";
      return;
    }
    const { lng, lat } = e.lngLat;
    const [west, north] = g.corners[0];
    const [east, south] = g.corners[2];
    if (lng < west || lng > east || lat < south || lat > north) {
      tip.style.display = "none";
      return;
    }
    const col = Math.min(g.cols - 1, Math.max(0, Math.round((lng - g.lons[0]) / ((g.lons[g.cols - 1] - g.lons[0]) / (g.cols - 1)))));
    let row = 0;
    for (let r = 1; r < g.rows; r++) if (Math.abs(g.lats[r] - lat) < Math.abs(g.lats[row] - lat)) row = r;
    const v = heatCanvas.current.valuesAt(col, row);
    if (!v) return;
    tip.style.display = "block";
    tip.style.transform = `translate(${e.point.x + 14}px, ${e.point.y + 14}px)`;
    tip.innerHTML = `<b>+${hourRef.current.toFixed(1)} h</b> &middot; wind ${v.wind.toFixed(0)} mph &middot; rain ${v.rain.toFixed(2)} &middot; snow ${v.snow.toFixed(2)} in/hr`;
  };

  const syncData = () => {
    const map = mapRef.current;
    if (!map || !readyRef.current) return;
    const p = planRef.current;
    (map.getSource("routes") as maplibregl.GeoJSONSource).setData(routesGeoJSON(p, selectedRef.current));
    (map.getSource("checkpoints") as maplibregl.GeoJSONSource).setData(checkpointsGeoJSON(p, selectedRef.current));
    (map.getSource("endpoints") as maplibregl.GeoJSONSource).setData(
      p
        ? {
            type: "FeatureCollection",
            features: [p.origin, p.destination].map((pl) => ({
              type: "Feature",
              properties: { name: pl.name.split(",")[0] },
              geometry: { type: "Point", coordinates: [pl.lon, pl.lat] },
            })),
          }
        : empty,
    );
    updateTrucks();
  };

  const syncHeat = () => {
    const map = mapRef.current;
    const g = heatRef.current;
    if (!map || !readyRef.current) return;
    if (!g) {
      if (map.getLayer("heat")) map.setLayoutProperty("heat", "visibility", "none");
      return;
    }
    heatCanvas.current.setGrid(g);
    const coords = g.corners as maplibregl.CanvasSourceSpecification["coordinates"];
    const src = map.getSource("heat") as maplibregl.CanvasSource | undefined;
    if (src) {
      src.setCoordinates(coords);
    } else {
      map.addSource("heat", { type: "canvas", canvas: heatCanvas.current.canvas, coordinates: coords, animate: true });
      map.addLayer(
        {
          id: "heat",
          type: "raster",
          source: "heat",
          paint: { "raster-opacity": 0.85, "raster-fade-duration": 0, "raster-resampling": "linear" },
        },
        "route-glow",
      );
    }
    map.setLayoutProperty("heat", "visibility", showHeatRef.current ? "visible" : "none");
  };

  const selectedRef = useRef(selectedRoute);
  selectedRef.current = selectedRoute;
  const showHeatRef = useRef(showHeat);
  showHeatRef.current = showHeat;

  useEffect(() => {
    syncData();
    popupRef.current?.remove();
    const map = mapRef.current;
    if (map && plan) {
      const [w, s, e, n] = plan.bbox;
      const narrow = window.innerWidth < 860;
      map.fitBounds(
        [
          [w, s],
          [e, n],
        ],
        { padding: narrow ? { top: 40, bottom: 150, left: 30, right: 30 } : { top: 60, bottom: 190, left: 60, right: 60 }, duration: 900 },
      );
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [plan]);

  useEffect(() => {
    syncData();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedRoute]);

  useEffect(() => {
    syncHeat();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [heat]);

  useEffect(() => {
    heatCanvas.current.setLayer(heatLayer);
  }, [heatLayer]);

  useEffect(() => {
    const map = mapRef.current;
    if (map && readyRef.current && map.getLayer("heat")) {
      map.setLayoutProperty("heat", "visibility", showHeat ? "visible" : "none");
    }
  }, [showHeat]);

  return (
    <div className="map-wrap">
      <div ref={container} className="map" aria-label="Route map" />
      <div ref={tooltip} className="heat-tip" />
    </div>
  );
});
