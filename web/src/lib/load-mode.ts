import "server-only";
import { requireUser } from "./auth";
import { parseFilters, type Search } from "./filters";
import { combine, type Point } from "./history";
import { project } from "./map";
import { getAirports, getCheapest, getDestinations, getFares, getHistory, getLastRun, getTrips, getWatches } from "./queries";
import { routePaths, type LonLat, type Place, type RoutePath } from "./trip-map";
import type { Trip } from "./types";

const PAGE = 100;
const WITH_HISTORY = 200; // rows that get a price change and chart; more would be a lot of data

export type MapData = {
  home: { code: string; at: LonLat; flat: [number, number] }[];
  places: (Place & { flat: [number, number] })[];
  paths: RoutePath[];
  selected: string | null;
};

/** Everything both result pages share. */
export async function loadMode(mode: "tunisia" | "explore", search: Search) {
  const user = await requireUser();
  const filters = parseFilters(search);
  const watches = await getWatches(user.id, mode);
  const watch = watches.find((w) => w.id === filters.watch) ?? watches[0] ?? null;
  const more = Math.min(Math.max(1, Number([search.more ?? "1"].flat()[0]) || 1), 10);
  const [airports, lastRun] = await Promise.all([getAirports(), getLastRun()]);
  const nothing = { trips: [] as Trip[], total: 0, best: null, fares: {}, points: {} as Record<string, Point[]>, map: null };
  if (!watch) return { filters, watches, watch: null, airports, lastRun, more, ...nothing };

  const [{ trips, total }, best, destinations] = await Promise.all([
    getTrips(watch.id, filters, PAGE * more),
    getCheapest(watch.id, filters),
    filters.view === "map" ? getDestinations(watch.id, filters) : [],
  ]);
  const ids = (t: Trip) => [...t.out_ids, ...t.ret_ids];
  const charted = [...new Set([...trips.slice(0, WITH_HISTORY), ...(best ? [best] : [])])];
  const [fares, history] = await Promise.all([getFares([...trips, ...(best ? [best] : [])].flatMap(ids)), getHistory([...new Set(charted.flatMap(ids))])]);
  const points = Object.fromEntries(charted.map((t) => [tripId(t), combine(ids(t).map((id) => history[id] ?? [])).slice(-60)]));

  const map: MapData | null =
    filters.view !== "map"
      ? null
      : {
          home: watch.origins.flatMap((o) => (airports[o] ? [{ code: o, at: [airports[o].lon, airports[o].lat] as LonLat, flat: project(airports[o].lon, airports[o].lat) }] : [])),
          places: destinations.flatMap((d) => {
            const a = airports[d.dest];
            return a ? [{ code: d.dest, city: a.city, at: [a.lon, a.lat] as LonLat, flat: project(a.lon, a.lat), price: d.price, under: d.price <= d.max, n: d.n }] : [];
          }),
          paths: filters.place ? routePaths(trips, fares, airports, filters.place) : [],
          selected: filters.place,
        };
  return { filters, watches, watch, trips, total, best, fares, points, airports, lastRun, more, map };
}

export const tripId = (t: Trip) => `${t.trip_key}/${t.vacation_days}`;
