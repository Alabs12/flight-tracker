import "server-only";
import { geoContains } from "d3-geo";
import { feature } from "topojson-client";
import type { GeometryCollection, Topology } from "topojson-specification";
import world from "world-atlas/countries-110m.json";
import type { Place } from "./types";

const ANTARCTICA = "010";

/** Country outlines (Natural Earth 1:110m) as GeoJSON; `i` numbers them for countryCodes. */
export function countryFeatures(): GeoJSON.FeatureCollection {
  const topology = world as unknown as Topology<{ countries: GeometryCollection }>;
  const all = feature(topology, topology.objects.countries).features;
  return {
    type: "FeatureCollection",
    features: all.flatMap((f, i) => (String(f.id) === ANTARCTICA ? [] : [{ type: "Feature" as const, properties: { i }, geometry: f.geometry }])),
  };
}

let known: { key: string; codes: Record<number, string> } | null = null;

/** Which outline is which country code: the code most of our cities inside it have. Outlines without a city have none. */
export function countryCodes(places: Pick<Place, "cc" | "lat" | "lon">[]): Record<number, string> {
  const key = `${places.length}:${places.reduce((sum, p) => sum + p.lat + p.lon, 0).toFixed(3)}`;
  if (known?.key === key) return known.codes;
  const codes: Record<number, string> = {};
  for (const f of countryFeatures().features) {
    const counts = new Map<string, number>();
    for (const p of places) if (geoContains(f, [p.lon, p.lat])) counts.set(p.cc, (counts.get(p.cc) ?? 0) + 1);
    const best = [...counts].sort((a, b) => b[1] - a[1])[0];
    if (best) codes[(f.properties as { i: number }).i] = best[0];
  }
  known = { key, codes };
  return codes;
}
