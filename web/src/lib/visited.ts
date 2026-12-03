/** The Visited page's logic: pure functions, tested in src/test/visited.test.ts. */
import type { Place } from "./types";

/** Lower case without accents: "Düsseldorf" is found as "dusseldorf". */
export const fold = (text: string) => text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();

export type Country = { cc: string; country: string; places: Place[] };
export type Found = { places: Place[]; countries: Country[] };

/** Cities by name or airport code (BBU finds Bucharest), countries by name or code. Best matches first. */
export function searchPlaces(places: Place[], query: string, limit = 8): Found {
  const q = fold(query.trim());
  if (q.length < 2) return { places: [], countries: [] };
  const code = query.trim().toUpperCase();
  const rank = (p: Place) => (p.airports.includes(code) ? 0 : fold(p.city).startsWith(q) ? 1 : fold(p.city).includes(q) ? 2 : -1);
  const hits = places
    .map((p) => [rank(p), p] as const)
    .filter(([r]) => r >= 0)
    .sort((a, b) => a[0] - b[0] || a[1].city.localeCompare(b[1].city))
    .slice(0, limit)
    .map(([, p]) => p);
  const countries = byCountry(places).filter((c) => fold(c.country).startsWith(q) || c.cc === code);
  return { places: hits, countries };
}

/** Countries with their cities, by name. */
export function byCountry(places: Place[]): Country[] {
  const groups = Map.groupBy(places, (p) => p.cc);
  return [...groups].map(([cc, inside]) => ({ cc, country: inside[0].country, places: inside })).sort((a, b) => a.country.localeCompare(b.country));
}

/** What a click on a country does: mark all its cities, or, when all are marked already, remove them. */
export function countryAction(places: Place[], cc: string, visited: ReadonlySet<string>): { metros: string[]; on: boolean; question: string } | null {
  const inside = places.filter((p) => p.cc === cc);
  if (!inside.length) return null;
  const on = !inside.every((p) => visited.has(p.metro));
  const n = inside.length === 1 ? "the 1 place" : `all ${inside.length} places`;
  return { metros: inside.map((p) => p.metro), on, question: on ? `Mark ${n} in ${inside[0].country} as visited?` : `Remove ${n} in ${inside[0].country} from visited?` };
}

/** Visited places, by country and city; keys no airport has any more are left out. */
export const visitedList = (places: Place[], visited: ReadonlySet<string>): Place[] =>
  places.filter((p) => visited.has(p.metro)).sort((a, b) => a.country.localeCompare(b.country) || a.city.localeCompare(b.city));

/** GeoJSON points for the map. */
export const placePoints = (places: Place[], visited: ReadonlySet<string>): GeoJSON.FeatureCollection => ({
  type: "FeatureCollection",
  features: places.map((p) => ({ type: "Feature", properties: { metro: p.metro, city: p.city, country: p.country, visited: visited.has(p.metro) }, geometry: { type: "Point", coordinates: [p.lon, p.lat] } })),
});
