import type { SearchAirport } from "./load-search";
import type { Destination, Row, SearchFare } from "./search";
import { routePaths, type LonLat, type Place, type RoutePath } from "./trip-map";

type Spot = { code: string; at: LonLat; flat: [number, number] };
export type MapData = { home: Spot[]; places: (Place & { flat: [number, number] })[]; paths: RoutePath[]; selected: string | null; world: boolean };

export function mapData(
  origins: string[], places: Destination[], rows: Row[], fares: Record<number, SearchFare>, airports: Record<string, SearchAirport>, selected: string | null, world = false,
  seen: (code: string) => boolean = () => false,
): MapData {
  const at = (a: SearchAirport): LonLat => [a.lon, a.lat];
  return {
    home: origins.flatMap((code) => (airports[code] ? [{ code, at: at(airports[code]), flat: airports[code].flat }] : [])),
    places: places.flatMap((p) => {
      const a = airports[p.code];
      return a ? [{ code: p.code, city: a.city, at: at(a), flat: a.flat, price: p.best.trip.total, under: p.under, n: p.n, pct: p.best.trip.deal_pct, visited: seen(p.code) }] : [];
    }),
    paths: selected ? routePaths(rows.map((r) => r.trip), fares, airports, selected) : [],
    selected,
    world,
  };
}
