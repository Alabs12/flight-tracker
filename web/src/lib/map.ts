import "server-only";
import { geoConicConformal, geoPath } from "d3-geo";
import { feature } from "topojson-client";
import type { GeometryCollection, Topology } from "topojson-specification";
import world from "world-atlas/countries-110m.json";

export const MAP_WIDTH = 900;
export const MAP_HEIGHT = 620;

// Europe plus North Africa.
const projection = geoConicConformal()
  .rotate([-12, 0])
  .parallels([35, 60])
  .center([0, 45.5])
  .scale(1000)
  .translate([MAP_WIDTH / 2, MAP_HEIGHT / 2])
  .clipExtent([[0, 0], [MAP_WIDTH, MAP_HEIGHT]]);

let cached: string[] | null = null;

export function mapShapes(): string[] {
  if (!cached) {
    const topology = world as unknown as Topology<{ countries: GeometryCollection }>;
    const path = geoPath(projection).digits(1);
    cached = feature(topology, topology.objects.countries).features.map((f) => path(f)).filter((p): p is string => Boolean(p));
  }
  return cached;
}

export function project(lon: number, lat: number): [number, number] {
  const p = projection([lon, lat]) ?? [-99, -99];
  return [Math.round(p[0]), Math.round(p[1])];
}
