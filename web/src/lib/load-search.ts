import "server-only";
import { requireUser } from "./auth";
import { todayBerlin } from "./dates";
import { flightMinutes } from "./duration";
import { parseFilters, type Search } from "./filters";
import { project, projectWorld } from "./map";
import { getAirports, getFares, getLastRun, getTrips, getVisited, getWatches } from "./queries";
import type { SearchFare, SearchTrip } from "./search";
import type { OfferLeg, Watch } from "./types";

export type SearchAirport = { city: string; country: string; cc: string; lat: number; lon: number; /** position on the simple map */ flat: [number, number]; metro: string };

export type SearchData = {
  mode: Watch["mode"];
  watch: Pick<Watch, "id" | "name" | "origins" | "dests" | "nights_min" | "nights_max" | "max_price_eur" | "max_vacation_days">;
  watches: { id: number; name: string }[];
  trips: SearchTrip[];
  fares: Record<number, SearchFare>;
  airports: Record<string, SearchAirport>;
  /** Metro keys of the places this person has visited (Settings → Visited). */
  visited: string[];
  lastRun: number | null;
  today: string;
  now: number;
};

/** How the bands of a World watch are called on the page. */
export const BAND_NAMES: Record<string, string> = { near: "Short", mid: "Medium", far: "Holiday" };

/** A sweep knows date and departure; the rest is on Kiwi's page. */
const offerFare = (id: number, l: OfferLeg): SearchFare => ({
  id, origin: l.origin, dest: l.dest, dep_date: l.dep_date, dep_time: l.dep_time, dep_not_before: null, arr_date: null, arr_time: null, arr_estimated: true, carrier: "", flight_no: "",
  stops: 0, via: [], separate_tickets: false, price: l.price, bag_label: "check bag rules", bundle: true, duration_min: null, source: "kiwi", sources: [], booking_url: l.booking_url,
  last_seen: 0, minutes: null, minutes_estimated: true, offer: true,
});

/** Everything a result page shows; filters and sorting happen in the browser. null = no active watch. */
export async function loadSearch(mode: Watch["mode"], search: Search): Promise<SearchData | null> {
  const user = await requireUser();
  const wanted = parseFilters(search).watch;
  const [watches, lastRun, visited] = await Promise.all([getWatches(user.id, mode), getLastRun(), getVisited(user.id)]);
  const watch = watches.find((w) => w.id === wanted) ?? watches[0];
  if (!watch) return null;
  const trips = (await getTrips(watch.id)).map((t) => (t.kind === "offer" ? { ...t, stops: -1 } : t)); // stops not known
  const stored = await getFares(trips.flatMap((t) => [...t.out_ids, ...t.ret_ids]));
  const codes = new Set([...watch.origins, ...(watch.dests ?? [])]);
  for (const f of Object.values(stored)) for (const code of [f.origin, ...f.via, f.dest]) codes.add(code);
  for (const t of trips) for (const code of [t.origin, t.dest_in, t.dest_out, t.return_to]) codes.add(code);
  const all = await getAirports(codes); // only those on the page
  const fares: Record<number, SearchFare> = {};
  for (const f of Object.values(stored)) {
    const length = flightMinutes(f, all);
    fares[f.id] = { ...f, last_seen: new Date(f.last_seen).getTime(), minutes: length.minutes, minutes_estimated: length.estimated };
  }
  let next = -1;
  for (const t of trips) {
    t.pattern = mode === "world" ? (BAND_NAMES[t.band] ?? t.band) : t.pattern;
    if (!t.offer) continue;
    const [out, back] = t.offer.map((leg) => {
      const id = next--;
      fares[id] = offerFare(id, leg);
      return id;
    });
    t.out_ids = [out];
    t.ret_ids = [back];
  }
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
        return a ? [[code, { city: a.city, country: a.country, cc: a.country_code, lat: a.lat, lon: a.lon, flat: (mode === "world" ? projectWorld : project)(a.lon, a.lat), metro: a.metro }]] : [];
      }),
    ),
    visited,
    lastRun: lastRun?.finished_at ? lastRun.finished_at.getTime() : null,
    today: todayBerlin(),
    now: Date.now(),
  };
}
