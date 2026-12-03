/** Geometry behind the map. Pure functions, no MapLibre: tested in src/test. */

export type LonLat = [number, number];
export type Place = { code: string; city: string; at: LonLat; price: number; under: boolean; n: number; /** % below usually */ pct?: number | null; visited?: boolean };
/** `visited`: every place in it was visited already. */
export type Cluster = { id: string; at: LonLat; price: number; under: boolean; pct: number | null; visited: boolean; places: Place[] };
export type RoutePath = { points: LonLat[]; dashed: boolean; hubs: { code: string; at: LonLat }[] };
export type Bounds = [LonLat, LonLat]; // south-west, north-east

/** Europe and North Africa. */
export const DEFAULT_BOUNDS: Bounds = [[-11, 30], [31, 60]];
export const WORLD_BOUNDS: Bounds = [[-130, -45], [160, 65]];
/** Above this zoom every destination stands alone. */
export const CLUSTER_MAX_ZOOM = 8;

/** Web Mercator pixels at a zoom level (512 px world, as MapLibre counts). */
export function pixels([lon, lat]: LonLat, zoom: number): [number, number] {
  const size = 512 * 2 ** zoom;
  const sin = Math.sin((lat * Math.PI) / 180);
  return [((lon + 180) / 360) * size, (0.5 - Math.log((1 + sin) / (1 - sin)) / (4 * Math.PI)) * size];
}

/** Destinations whose pills would overlap become one, standing at and showing the cheapest of them. */
export function clusterPlaces(places: Place[], zoom: number, selected: string | null = null, width = 112, height = 36): Cluster[] {
  const out: (Cluster & { px: [number, number] })[] = [];
  for (const p of [...places].sort((a, b) => a.price - b.price || a.code.localeCompare(b.code))) {
    const px = pixels(p.at, zoom);
    const near =
      zoom < CLUSTER_MAX_ZOOM && p.code !== selected
        ? out.find((c) => c.id !== selected && Math.abs(c.px[0] - px[0]) < width && Math.abs(c.px[1] - px[1]) < height)
        : undefined;
    if (near) near.places.push(p);
    else out.push({ id: p.code, at: p.at, price: p.price, under: p.under, pct: p.pct ?? null, visited: false, places: [p], px });
  }
  return out.map(({ id, at, price, under, pct, places: inside }) => ({ id, at, price, under, pct, visited: inside.every((p) => p.visited), places: inside }));
}

export function boundsOf(points: LonLat[]): Bounds | null {
  if (!points.length) return null;
  const lons = points.map((p) => p[0]);
  const lats = points.map((p) => p[1]);
  return [[Math.min(...lons), Math.min(...lats)], [Math.max(...lons), Math.max(...lats)]];
}

/** A gently curved line between two airports (always bent to the same side of the pair, so both directions coincide). */
export function arc(a: LonLat, b: LonLat, steps = 32): LonLat[] {
  const [from, to] = a[0] < b[0] || (a[0] === b[0] && a[1] < b[1]) ? [a, b] : [b, a];
  const [dx, dy] = [to[0] - from[0], to[1] - from[1]];
  const control: LonLat = [(from[0] + to[0]) / 2 - dy * 0.14, (from[1] + to[1]) / 2 + dx * 0.14];
  const line = Array.from({ length: steps + 1 }, (_, i): LonLat => {
    const t = i / steps;
    const at = (k: 0 | 1) => (1 - t) ** 2 * from[k] + 2 * (1 - t) * t * control[k] + t ** 2 * to[k];
    return [at(0), at(1)];
  });
  return from === a ? line : line.reverse();
}

type TripLike = { dest_in: string; dest_out: string; out_ids: number[]; ret_ids: number[] };
type FareLike = { origin: string; dest: string; via: string[]; separate_tickets: boolean };
type Coordinates = Record<string, { lat: number; lon: number } | undefined>;

/** Ways between the origins and one destination, as flown by the given trips. Dashed: separate tickets, via the hub. */
export function routePaths(trips: TripLike[], fares: Record<number, FareLike>, airports: Coordinates, place: string, limit = 8): RoutePath[] {
  const found = new Map<string, RoutePath>();
  const add = (ids: number[], backwards: boolean) => {
    const legs = ids.map((id) => fares[id]);
    if (!legs.length || legs.some((l) => !l)) return;
    const codes = [legs[0].origin, ...legs.flatMap((l) => [...l.via, l.dest])];
    if (backwards) codes.reverse();
    const dashed = legs.length > 1 || legs.some((l) => l.separate_tickets);
    const key = `${codes.join("-")}${dashed ? "!" : ""}`;
    const stops = codes.map((c) => airports[c]);
    if (found.has(key) || found.size >= limit || stops.some((s) => !s)) return;
    const at = stops.map((s): LonLat => [s!.lon, s!.lat]);
    found.set(key, {
      points: at.slice(1).flatMap((to, i) => arc(at[i], to).slice(i ? 1 : 0)),
      dashed,
      hubs: codes.slice(1, -1).map((code, i) => ({ code, at: at[i + 1] })),
    });
  };
  for (const t of trips) {
    if (t.dest_in === place) add(t.out_ids, false);
    if (t.dest_out === place) add(t.ret_ids, true);
  }
  return [...found.values()];
}

type Layer = { id: string; type: string; layout?: Record<string, unknown>; paint?: Record<string, unknown> };
type Style = { sources: Record<string, unknown>; layers: Layer[] };

const COLORS = { land: "#1b2230", water: "#0b0f17", border: "#3a475e", label: "#8b95a7" };

/** English names only (one font file instead of twenty) and no dots. */
function plainName(layout: Record<string, unknown> = {}): Record<string, unknown> {
  const rest = Object.fromEntries(Object.entries(layout).filter(([k]) => !k.startsWith("icon-")));
  return { ...rest, "text-size": 11, "text-transform": "none", "text-letter-spacing": 0, "text-font": ["Noto Sans Regular"], "text-field": ["coalesce", ["get", "name:en"], ["get", "name_en"], ["get", "name:latin"], ""] };
}

/** Reduces an OpenFreeMap style to land, water, borders and a few names in the app's colours. */
export function restyle<T extends Style>(style: T): T {
  const c = COLORS;
  const layers = style.layers.flatMap((l): Layer[] => {
    if (l.type === "background") return [{ ...l, paint: { "background-color": c.land } }];
    if (l.id === "water") return [{ ...l, paint: { ...l.paint, "fill-color": c.water } }];
    if (/^boundary_(2|country)/.test(l.id)) return [{ ...l, paint: { ...l.paint, "line-color": c.border, "line-opacity": 0.8 } }];
    if (/^(place_country|place_city|label_country|label_city)/.test(l.id))
      return [{ ...l, layout: plainName(l.layout), paint: { ...l.paint, "text-color": c.label, "text-halo-color": c.land, "text-halo-width": 1 } }];
    return [];
  });
  return { ...style, layers, sources: Object.fromEntries(Object.entries(style.sources).filter(([, s]) => (s as { type?: string }).type === "vector")) };
}
