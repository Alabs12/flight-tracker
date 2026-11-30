import "server-only";
import { requireUser } from "./auth";
import { todayBerlin } from "./dates";
import { flightMinutes } from "./duration";
import { parseFilters, type Search } from "./filters";
import { project } from "./map";
import { getAirports, getFares, getLastRun, getTrips, getWatches } from "./queries";
import type { SearchFare, SearchTrip } from "./search";
import type { Watch } from "./types";

export type SearchAirport = { city: string; country: string; cc: string; lat: number; lon: number; /** position on the simple map */ flat: [number, number] };

export type SearchData = {
  mode: Watch["mode"];
  watch: Pick<Watch, "id" | "name" | "origins" | "dests" | "nights_min" | "nights_max" | "max_price_eur" | "max_vacation_days">;
  watches: { id: number; name: string }[];
  trips: SearchTrip[];
  fares: Record<number, SearchFare>;
  airports: Record<string, SearchAirport>;
  lastRun: number | null;
  today: string;
  now: number;
};

/** Everything a result page shows; filters and sorting happen in the browser. null = no active watch. */
export async function loadSearch(mode: Watch["mode"], search: Search): Promise<SearchData | null> {
  const user = await requireUser();
  const wanted = parseFilters(search).watch;
  const [watches, all, lastRun] = await Promise.all([getWatches(user.id, mode), getAirports(), getLastRun()]);
  const watch = watches.find((w) => w.id === wanted) ?? watches[0];
  if (!watch) return null;
  const trips = await getTrips(watch.id);
  const stored = await getFares(trips.flatMap((t) => [...t.out_ids, ...t.ret_ids]));
  const fares: Record<number, SearchFare> = {};
  const codes = new Set([...watch.origins, ...(watch.dests ?? [])]);
  for (const f of Object.values(stored)) {
    const length = flightMinutes(f, all);
    fares[f.id] = { ...f, last_seen: new Date(f.last_seen).getTime(), minutes: length.minutes, minutes_estimated: length.estimated };
    for (const code of [f.origin, ...f.via, f.dest]) codes.add(code);
  }
  for (const t of trips) for (const code of [t.origin, t.dest_in, t.dest_out, t.return_to]) codes.add(code);
  return {
    mode,
    watch: {
      id: watch.id, name: watch.name, origins: watch.origins, dests: watch.dests, nights_min: watch.nights_min, nights_max: watch.nights_max,
      max_price_eur: watch.max_price_eur, max_vacation_days: watch.max_vacation_days,
    },
    watches: watches.map((w) => ({ id: w.id, name: w.name })),
    trips,
    fares,
    airports: Object.fromEntries(
      [...codes].flatMap((code) => {
        const a = all[code];
        return a ? [[code, { city: a.city, country: a.country, cc: a.country_code, lat: a.lat, lon: a.lon, flat: project(a.lon, a.lat) }]] : [];
      }),
    ),
    lastRun: lastRun?.finished_at ? lastRun.finished_at.getTime() : null,
    today: todayBerlin(),
    now: Date.now(),
  };
}
