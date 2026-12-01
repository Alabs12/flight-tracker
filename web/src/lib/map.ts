import "server-only";
import { geoConicConformal, geoNaturalEarth1, geoPath, type GeoProjection } from "d3-geo";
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

// The whole world, for World watches.
const worldProjection = geoNaturalEarth1().fitExtent([[4, 4], [MAP_WIDTH - 4, MAP_HEIGHT - 4]], { type: "Sphere" });

const cachedShapes = new Map<GeoProjection, string[]>();

function shapes(of: GeoProjection): string[] {
  let found = cachedShapes.get(of);
  if (!found) {
    const topology = world as unknown as Topology<{ countries: GeometryCollection }>;
    const path = geoPath(of).digits(1);
    found = feature(topology, topology.objects.countries).features.map((f) => path(f)).filter((p): p is string => Boolean(p));
    cachedShapes.set(of, found);
  }
  return found;
}

export const mapShapes = () => shapes(projection);
export const worldShapes = () => shapes(worldProjection);

function at(of: GeoProjection, lon: number, lat: number): [number, number] {
  const p = of([lon, lat]) ?? [-99, -99];
  return [Math.round(p[0]), Math.round(p[1])];
}

export const project = (lon: number, lat: number) => at(projection, lon, lat);
export const projectWorld = (lon: number, lat: number) => at(worldProjection, lon, lat);
