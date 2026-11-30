"use client";

import "maplibre-gl/dist/maplibre-gl.css";
import * as maplibregl from "maplibre-gl";
import type { GeoJSONSource, Map as MapLibre, StyleSpecification } from "maplibre-gl";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import type { MapData } from "@/lib/load-mode";
import { boundsOf, CLUSTER_MAX_ZOOM, clusterPlaces, DEFAULT_BOUNDS, restyle, type LonLat } from "@/lib/trip-map";
import { House } from "./icons";
import { PricePill } from "./price-pill";

// MapLibre's worker is a file of its own; the bundler puts it next to the app's other files.
maplibregl.setWorkerUrl(new URL("maplibre-gl/dist/maplibre-gl-worker.mjs", import.meta.url).toString());

const STYLES = { dark: "https://tiles.openfreemap.org/styles/dark", light: "https://tiles.openfreemap.org/styles/positron" };
const GIVE_UP_MS = 12_000;
type Theme = keyof typeof STYLES;

const currentTheme = (): Theme => (document.documentElement.dataset.theme === "light" ? "light" : "dark");
const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

async function loadStyle(theme: Theme, signal: AbortSignal): Promise<StyleSpecification> {
  const response = await fetch(STYLES[theme], { signal: AbortSignal.any([signal, AbortSignal.timeout(8000)]) });
  if (!response.ok) throw new Error(`style ${response.status}`);
  return restyle(await response.json(), theme) as StyleSpecification;
}

/** Keeps React content on a map position. */
function Pin({ map, at, z, children }: { map: MapLibre; at: LonLat; z: number; children: ReactNode }) {
  const [element] = useState(() => document.createElement("div"));
  const marker = useRef<maplibregl.Marker>(null);
  const [lon, lat] = at;
  useEffect(() => {
    const m = new maplibregl.Marker({ element }).setLngLat([lon, lat]).addTo(map);
    marker.current = m;
    const el = m.getElement(); // the content names itself
    for (const name of ["aria-label", "role", "tabindex"]) el.removeAttribute(name);
    return () => void m.remove();
  }, [map, element, lon, lat]);
  useEffect(() => {
    if (marker.current) marker.current.getElement().style.zIndex = String(z);
  }, [z, lon, lat]);
  return createPortal(children, element);
}

export default function TripMap({ data, onSelect, onFail }: { data: MapData; onSelect: (code: string) => void; onFail: () => void }) {
  const box = useRef<HTMLDivElement>(null);
  const [map, setMap] = useState<MapLibre | null>(null);
  const [styled, setStyled] = useState(0);
  const [zoom, setZoom] = useState(3);
  const fail = useRef(onFail);
  useEffect(() => {
    fail.current = onFail;
  });

  // --- the map itself, once
  useEffect(() => {
    const abort = new AbortController();
    let made: MapLibre | null = null;
    let tiles = false;
    const giveUp = setTimeout(() => !tiles && fail.current(), GIVE_UP_MS);
    loadStyle(currentTheme(), abort.signal)
      .then((style) => {
        if (abort.signal.aborted || !box.current) return;
        made = new maplibregl.Map({
          container: box.current, style, bounds: DEFAULT_BOUNDS, minZoom: 1.5, maxZoom: 11, dragRotate: false, pitchWithRotate: false, touchPitch: false,
          attributionControl: { compact: false }, fadeDuration: calm() ? 0 : 200,
        });
        const m = made;
        m.touchZoomRotate.disableRotation();
        m.keyboard.disableRotation();
        m.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
        // The wheel belongs to the page until the map was touched.
        m.scrollZoom.disable();
        m.on("mousedown", () => m.scrollZoom.enable());
        box.current.addEventListener("mouseleave", () => m.scrollZoom.disable());
        m.on("sourcedata", (e) => {
          if (e.sourceId === "openmaptiles" && "tile" in e && e.tile) tiles = true;
        });
        m.on("error", (e) => {
          const source = (e as unknown as { sourceId?: string }).sourceId;
          if (!tiles && (source === undefined || source === "openmaptiles")) fail.current();
        });
        m.on("style.load", () => setStyled((n) => n + 1));
        m.on("zoomend", () => setZoom(m.getZoom()));
        m.on("load", () => setZoom(m.getZoom()));
        setZoom(m.getZoom());
        setMap(m);
      })
      .catch(() => !abort.signal.aborted && fail.current());
    return () => {
      abort.abort();
      clearTimeout(giveUp);
      made?.remove();
    };
  }, []);

  // --- follow the theme switch
  useEffect(() => {
    if (!map) return;
    const abort = new AbortController();
    const watcher = new MutationObserver(() => loadStyle(currentTheme(), abort.signal).then((s) => map.setStyle(s)).catch(() => {}));
    watcher.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    return () => {
      watcher.disconnect();
      abort.abort();
    };
  }, [map]);

  // --- route lines
  useEffect(() => {
    if (!map || !styled) return;
    const shape: GeoJSON.FeatureCollection = {
      type: "FeatureCollection",
      features: data.paths.map((p) => ({ type: "Feature", properties: { dashed: p.dashed }, geometry: { type: "LineString", coordinates: p.points } })),
    };
    const source = map.getSource<GeoJSONSource>("routes");
    if (source) {
      source.setData(shape);
      return;
    }
    const ink = getComputedStyle(document.documentElement).getPropertyValue("--ink").trim();
    map.addSource("routes", { type: "geojson", data: shape });
    for (const dashed of [false, true])
      map.addLayer({
        id: `routes-${dashed ? "dashed" : "solid"}`, type: "line", source: "routes", filter: ["==", ["get", "dashed"], dashed],
        layout: { "line-cap": dashed ? "butt" : "round", "line-join": "round" },
        paint: { "line-color": ink, "line-width": 1.5, "line-opacity": 0.85, ...(dashed ? { "line-dasharray": [3, 3] } : {}) },
      });
  }, [map, styled, data.paths]);

  // --- fit to what is visible, whenever that changes
  const visible = [...data.home.map((h) => h.code), ...data.places.map((p) => p.code)].join();
  const latest = useRef(data);
  useEffect(() => {
    latest.current = data;
  });
  useEffect(() => {
    if (!map) return;
    const bounds = latest.current.places.length ? boundsOf([...latest.current.home, ...latest.current.places].map((x) => x.at)) : null;
    map.fitBounds(bounds ?? DEFAULT_BOUNDS, { padding: bounds ? { top: 36, bottom: 40, left: 44, right: 60 } : 0, maxZoom: 6.5, duration: calm() ? 0 : 500 });
  }, [map, visible]);

  const clusters = useMemo(() => clusterPlaces(data.places, zoom, data.selected), [data.places, data.selected, zoom]);
  const hubs = useMemo(() => [...new Map(data.paths.flatMap((p) => p.hubs).map((h) => [h.code, h])).values()].filter((h) => !data.places.some((p) => p.code === h.code)), [data.paths, data.places]);

  const open = useCallback(
    (codes: LonLat[]) => {
      const bounds = boundsOf(codes);
      if (map && bounds) map.fitBounds(bounds, { padding: 80, maxZoom: CLUSTER_MAX_ZOOM + 0.5, duration: calm() ? 0 : 500 });
    },
    [map],
  );

  return (
    <>
      <div className="absolute inset-0"><div ref={box} className="size-full" /></div>
      {map && (
        <>
          {hubs.map((h) => (
            <Pin key={`hub-${h.code}`} map={map} at={h.at} z={1}>
              <span className="text-[0.6875rem] text-muted">{h.code}</span>
            </Pin>
          ))}
          {data.home.map((h) => (
            <Pin key={`home-${h.code}`} map={map} at={h.at} z={900}>
              <span className="home-marker" role="img" aria-label={`Origin ${h.code}`} title={h.code}><House /></span>
            </Pin>
          ))}
          {clusters.map((c, i) => (
            <Pin key={c.id} map={map} at={c.at} z={c.id === data.selected ? 1000 : 500 - i}>
              <PricePill
                cluster={c}
                selected={c.id === data.selected}
                dim={data.selected !== null && c.id !== data.selected}
                onClick={() => (c.places.length > 1 ? open(c.places.map((p) => p.at)) : onSelect(c.id))}
              />
            </Pin>
          ))}
        </>
      )}
    </>
  );
}
