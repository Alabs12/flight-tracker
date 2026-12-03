"use client";

import "maplibre-gl/dist/maplibre-gl.css";
import type { GeoJSONSource, Map as MapLibre, MapMouseEvent } from "maplibre-gl";
import { useEffect, useRef, useState } from "react";
import { calm, GIVE_UP_MS, loadStyle, maplibregl } from "@/lib/map-style";
import { WORLD_BOUNDS } from "@/lib/trip-map";

const color = (name: string) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

/** Every city as a dot: accent = not yet, grey = visited. A click on a dot toggles it, a click on a country asks about all of it. */
export default function VisitedMap({ points, codes, onPlace, onCountry, onFail }: {
  points: GeoJSON.FeatureCollection;
  /** country outline number -> country code */
  codes: Record<number, string>;
  onPlace: (metro: string) => void;
  onCountry: (cc: string) => void;
  onFail: () => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const [map, setMap] = useState<MapLibre | null>(null);
  const latest = useRef({ points, codes, onPlace, onCountry, onFail });
  useEffect(() => {
    latest.current = { points, codes, onPlace, onCountry, onFail };
  });

  useEffect(() => {
    const abort = new AbortController();
    let made: MapLibre | null = null;
    let tiles = false;
    const giveUp = setTimeout(() => !tiles && latest.current.onFail(), GIVE_UP_MS);
    Promise.all([loadStyle(abort.signal), fetch("/map-shapes/countries", { signal: abort.signal }).then((r) => r.json() as Promise<GeoJSON.FeatureCollection>)])
      .then(([style, countries]) => {
        if (abort.signal.aborted || !box.current) return;
        const m = new maplibregl.Map({
          container: box.current, style, bounds: WORLD_BOUNDS, minZoom: 0, maxZoom: 9, renderWorldCopies: false, dragRotate: false, pitchWithRotate: false, touchPitch: false,
          attributionControl: { compact: false }, fadeDuration: calm() ? 0 : 200,
        });
        made = m;
        m.touchZoomRotate.disableRotation();
        m.keyboard.disableRotation();
        m.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
        m.scrollZoom.disable();
        m.on("mousedown", () => m.scrollZoom.enable());
        box.current.addEventListener("mouseleave", () => m.scrollZoom.disable());
        m.on("sourcedata", (e) => {
          if (e.sourceId === "openmaptiles" && "tile" in e && e.tile) tiles = true;
        });
        m.on("error", (e) => {
          const source = (e as unknown as { sourceId?: string }).sourceId;
          if (!tiles && (source === undefined || source === "openmaptiles")) latest.current.onFail();
        });
        m.on("load", () => {
          const accent = color("--accent") || "#5b8cff";
          m.addSource("countries", { type: "geojson", data: countries, promoteId: "i" });
          m.addLayer({ id: "countries", type: "fill", source: "countries", paint: { "fill-color": accent, "fill-opacity": ["case", ["boolean", ["feature-state", "hover"], false], 0.12, 0.01] } });
          m.addSource("places", { type: "geojson", data: latest.current.points });
          m.addLayer({
            id: "places", type: "circle", source: "places",
            paint: {
              "circle-radius": ["interpolate", ["linear"], ["zoom"], 1, ["case", ["get", "visited"], 3, 2.5], 6, ["case", ["get", "visited"], 7, 6]],
              "circle-color": ["case", ["get", "visited"], "#7d8799", accent],
              "circle-opacity": ["case", ["get", "visited"], 0.9, 0.85],
              "circle-stroke-width": ["case", ["get", "visited"], 1.5, 0],
              "circle-stroke-color": "#1b2230",
            },
          });
          setMap(m);
        });

        const popup = new maplibregl.Popup({ closeButton: false, closeOnClick: false, offset: 10, className: "visited-popup" });
        let hovered: number | string | undefined;
        const hit = (e: MapMouseEvent) =>
          m.getLayer("places") ? m.queryRenderedFeatures([[e.point.x - 7, e.point.y - 7], [e.point.x + 7, e.point.y + 7]], { layers: ["places"] })[0] : undefined;
        m.on("mousemove", (e) => {
          const place = hit(e);
          m.getCanvas().style.cursor = place ? "pointer" : "";
          if (place) {
            const p = place.properties as { city: string; country: string; visited: boolean };
            popup.setLngLat(e.lngLat).setText(`${p.city}, ${p.country}${p.visited ? " · visited" : ""}`).addTo(m);
          } else popup.remove();
          const country = !place && m.getLayer("countries") ? m.queryRenderedFeatures(e.point, { layers: ["countries"] })[0] : undefined;
          const i = country ? (country.properties as { i: number }).i : undefined;
          const id = i !== undefined && latest.current.codes[i] !== undefined ? i : undefined;
          if (id !== hovered) {
            if (hovered !== undefined) m.setFeatureState({ source: "countries", id: hovered }, { hover: false });
            if (id !== undefined) m.setFeatureState({ source: "countries", id }, { hover: true });
            hovered = id;
          }
        });
        m.on("click", (e) => {
          const place = hit(e);
          if (place) return latest.current.onPlace((place.properties as { metro: string }).metro);
          const country = m.getLayer("countries") ? m.queryRenderedFeatures(e.point, { layers: ["countries"] })[0] : undefined;
          const cc = country && latest.current.codes[(country.properties as { i: number }).i];
          if (cc) latest.current.onCountry(cc);
        });
      })
      .catch(() => !abort.signal.aborted && latest.current.onFail());
    return () => {
      abort.abort();
      clearTimeout(giveUp);
      made?.remove();
    };
  }, []);

  // A toggle repaints the dots, nothing else.
  useEffect(() => {
    map?.getSource<GeoJSONSource>("places")?.setData(points);
  }, [map, points]);

  // MapLibre makes its container `position: relative`: it needs a box of its own.
  return <div className="absolute inset-0"><div ref={box} className="size-full" /></div>;
}
