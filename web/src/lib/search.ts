/** The search page's logic: all pure functions over the stored trips, used in the browser. Tested in src/test/search.test.ts. */
import { weekendOf } from "./dates";
import type { Filters, Sort, TimeRange } from "./filters";
import type { Fare, Trip } from "./types";

export type SearchFare = Omit<Fare, "last_seen"> & { last_seen: number; minutes: number | null; minutes_estimated: boolean; /** of a sweep: flights and stops not known */ offer?: boolean };
export type SearchTrip = Omit<Trip, "watch_id">;

export type Stop = { code: string; /** minutes on the ground, when known */ wait: number | null; /** new ticket, bags and check-in again */ transfer: boolean };
export type Journey = {
  legs: SearchFare[];
  carriers: string[];
  dep: { date: string; time: string | null; notBefore: string | null; code: string };
  arr: { date: string | null; time: string | null; estimated: boolean; code: string; plusDays: number };
  minutes: number | null;
  estimated: boolean;
  stops: Stop[];
  /** Only date and departure are known. */
  unknown: boolean;
};

/** One result. */
export type Row = {
  id: string;
  trip: SearchTrip;
  out: Journey | null;
  ret: Journey | null;
  minutes: number | null;
  estimated: boolean;
  airlines: string[];
  /** Self-transfer, or one booking of airlines that do not cooperate. */
  separate: boolean;
  score: number;
};

// --- building -----------------------------------------------------------------------------------------

/** Sister companies count as one airline, as in the database (carrier_group). */
const SISTERS: Record<string, string> = { RK: "FR", RR: "FR", W4: "W6", W9: "W6", "5W": "W6", EC: "U2", DS: "U2" };
export const carrierGroup = (code: string) => SISTERS[code] ?? code;
/** Combined fares carry codes such as "LH+LX". */
export const carrierCodes = (carrier: string) => carrier.toUpperCase().split(/[^A-Z0-9]+/).filter((c) => /^[A-Z0-9]{2}$/.test(c)).map(carrierGroup);

const days = (from: string, to: string) => Math.round((Date.parse(to) - Date.parse(from)) / 86_400_000);
const at = (date: string, time: string) => Date.parse(`${date}T${time.slice(0, 5)}:00Z`);

export function buildJourney(legs: SearchFare[]): Journey | null {
  if (!legs.length) return null;
  const first = legs[0];
  const last = legs[legs.length - 1];
  const stops: Stop[] = [];
  let minutes: number | null = 0;
  let estimated = false;
  legs.forEach((leg, i) => {
    minutes = minutes === null || leg.minutes === null ? null : minutes + leg.minutes;
    estimated ||= leg.minutes_estimated;
    for (const code of leg.via) stops.push({ code, wait: null, transfer: leg.separate_tickets });
    const next = legs[i + 1];
    if (!next) return;
    // Both clocks are local to the same airport.
    const wait = leg.arr_date && leg.arr_time && next.dep_time ? (at(next.dep_date, next.dep_time) - at(leg.arr_date, leg.arr_time)) / 60_000 : null;
    stops.push({ code: leg.dest, wait, transfer: true });
    if (wait === null) estimated = true;
    minutes = minutes === null ? null : minutes + (wait ?? 180);
  });
  return {
    legs,
    carriers: [...new Set(legs.flatMap((l) => carrierCodes(l.carrier)))],
    dep: { date: first.dep_date, time: first.dep_time, notBefore: first.dep_not_before, code: first.origin },
    arr: { date: last.arr_date, time: last.arr_time, estimated: last.arr_estimated, code: last.dest, plusDays: last.arr_date ? Math.max(0, days(first.dep_date, last.arr_date)) : 0 },
    minutes,
    estimated,
    stops,
    unknown: legs.some((l) => l.offer),
  };
}

/** What an hour on the way and a vacation day are worth, for "Best". */
export const HOUR_EUR = 6;
export const VACATION_DAY_EUR = 25;
const UNKNOWN_MINUTES = 12 * 60;
export const bestScore = (total: number, minutes: number | null, vacationDays: number) => total + ((minutes ?? UNKNOWN_MINUTES) / 60) * HOUR_EUR + vacationDays * VACATION_DAY_EUR;

export function buildRows(trips: SearchTrip[], fares: Record<number, SearchFare>): Row[] {
  const legs = (ids: number[]) => {
    const found = ids.map((id) => fares[id]);
    return found.every(Boolean) ? found : [];
  };
  return trips.map((trip) => {
    const out = buildJourney(legs(trip.out_ids));
    const ret = buildJourney(legs(trip.ret_ids));
    const minutes = out && ret && out.minutes !== null && ret.minutes !== null ? out.minutes + ret.minutes : null;
    return {
      id: `${trip.trip_key}/${trip.vacation_days}`,
      trip,
      out,
      ret,
      minutes,
      estimated: Boolean(out?.estimated || ret?.estimated),
      airlines: [...new Set([...(out?.carriers ?? []), ...(ret?.carriers ?? [])])],
      separate: trip.self_transfer || [...(out?.legs ?? []), ...(ret?.legs ?? [])].some((l) => l.separate_tickets),
      score: bestScore(trip.total, minutes, trip.vacation_days),
    };
  });
}

// --- filters ------------------------------------------------------------------------------------------

export type FilterKey = "price" | "date" | "place" | "stops" | "airlines" | "departure" | "return" | "vacation" | "selfTransfer" | "countries";
export type CountryOf = (iata: string) => string | undefined;

const clockMinutes = (time: string) => Number(time.slice(0, 2)) * 60 + Number(time.slice(3, 5));

/** Unknown times pass only when the known lower bound already satisfies the range. */
export function timeOk(journey: Journey | null, range: TimeRange | null): boolean {
  if (!range) return true;
  if (!journey) return false;
  if (journey.dep.time) return clockMinutes(journey.dep.time) >= range[0] && clockMinutes(journey.dep.time) <= range[1];
  return journey.dep.notBefore !== null && range[1] >= 1440 && clockMinutes(journey.dep.notBefore) >= range[0];
}

/** Without an explicit max price the watch's own limits apply, except for a chosen day, weekend or place: picking a dear one must show its trips. */
export const priceOk = (t: SearchTrip, f: Filters) => (f.maxPrice !== null ? t.total <= f.maxPrice : f.date || f.week || f.place ? true : t.total <= t.max_allowed);

export function matches(row: Row, f: Filters, countryOf: CountryOf, skip: readonly FilterKey[] = []): boolean {
  const t = row.trip;
  const on = (key: FilterKey) => !skip.includes(key);
  if (f.origins.length && !(f.origins.includes(t.origin) && f.origins.includes(t.return_to))) return false;
  if (f.dests.length && !(f.dests.includes(t.dest_in) || f.dests.includes(t.dest_out))) return false;
  if (f.patterns.length && !f.patterns.includes(t.pattern)) return false;
  if (f.nightsMin !== null && t.nights < f.nightsMin) return false;
  if (f.nightsMax !== null && t.nights > f.nightsMax) return false;
  if (on("vacation") && f.maxVacation !== null && t.vacation_days > f.maxVacation) return false;
  if (on("place") && f.place && t.dest_in !== f.place && t.dest_out !== f.place) return false;
  if (on("price") && !priceOk(t, f)) return false;
  if (on("date") && ((f.date && t.out_date !== f.date) || (f.week && weekendOf(t.out_date) !== f.week))) return false;
  if (on("stops") && f.stops.length && !f.stops.includes(Math.min(2, t.stops))) return false;
  if (on("airlines") && f.airlines.length && !row.airlines.some((a) => f.airlines.includes(a))) return false;
  if (on("departure") && !timeOk(row.out, f.departure)) return false;
  if (on("return") && !timeOk(row.ret, f.return)) return false;
  if (on("selfTransfer") && !f.selfTransfer && row.separate) return false;
  if (on("countries") && f.countries.length && !f.countries.includes(countryOf(t.dest_in) ?? "")) return false;
  return true;
}

export const applyFilters = (rows: Row[], f: Filters, countryOf: CountryOf, skip: readonly FilterKey[] = []) => rows.filter((r) => matches(r, f, countryOf, skip));

/** Places already visited are left out, unless they are asked for: "Show visited", or chosen as destination or place. */
export function hideVisited(rows: Row[], f: Filters, seen: (iata: string) => boolean): Row[] {
  if (f.showVisited) return rows;
  const asked = new Set([...f.dests, ...(f.place ? [f.place] : [])]);
  return rows.filter((r) => asked.has(r.trip.dest_in) || asked.has(r.trip.dest_out) || !seen(r.trip.dest_in));
}

// --- sorting ------------------------------------------------------------------------------------------

const byPrice = (a: Row, b: Row) => a.trip.total - b.trip.total || a.trip.vacation_days - b.trip.vacation_days || a.trip.out_date.localeCompare(b.trip.out_date) || a.id.localeCompare(b.id);
const dealScore = (r: Row) => r.trip.deal_score ?? -Infinity;
const ORDER: Record<Sort, (a: Row, b: Row) => number> = {
  cheapest: byPrice,
  deal: (a, b) => (dealScore(a) === dealScore(b) ? 0 : dealScore(b) - dealScore(a)) || byPrice(a, b),
  best: (a, b) => a.score - b.score || byPrice(a, b),
  fastest: (a, b) => (a.minutes ?? Infinity) - (b.minutes ?? Infinity) || byPrice(a, b),
};

// Infinity - Infinity is NaN, which `||` treats as "equal": unknown durations stay last, cheapest first.
export const sortRows = (rows: Row[], sort: Sort) => rows.toSorted(ORDER[sort]);

/** First row of every sort order, for the tabs. */
export function sortTops(rows: Row[]): Record<Sort, Row | null> {
  const top = (sort: Sort) => rows.reduce<Row | null>((best, r) => (best === null || ORDER[sort](r, best) < 0 ? r : best), null);
  return { cheapest: top("cheapest"), best: top("best"), fastest: top("fastest"), deal: top("deal") };
}

/** Weekends in calendar order; inside each one the chosen order stays. */
export function byWeekend(rows: Row[]): [string, Row[]][] {
  const groups = Map.groupBy(rows, (r) => weekendOf(r.trip.out_date));
  return [...groups].sort(([a], [b]) => a.localeCompare(b));
}

// --- what the filters offer -----------------------------------------------------------------------------

export type Option<K> = { key: K; price: number; n: number };

/** Cheapest price and number of trips per option, cheapest first. */
function options<K>(rows: Row[], keys: (r: Row) => K[]): Option<K>[] {
  const found = new Map<K, Option<K>>();
  for (const r of rows)
    for (const key of keys(r)) {
      const o = found.get(key);
      if (!o) found.set(key, { key, price: r.trip.total, n: 1 });
      else {
        o.n++;
        o.price = Math.min(o.price, r.trip.total);
      }
    }
  return [...found.values()].sort((a, b) => a.price - b.price);
}

export type Facets = {
  stops: Option<number>[];
  airlines: Option<string>[];
  countries: Option<string>[];
  vacation: Option<number>[];
  priceMax: number;
  separate: number;
};

/** Every group ignores its own choice, so that its other options stay visible. */
export function facets(rows: Row[], f: Filters, countryOf: CountryOf): Facets {
  const without = (key: FilterKey) => applyFilters(rows, f, countryOf, [key]);
  return {
    stops: options(without("stops"), (r) => [Math.min(2, r.trip.stops)]),
    airlines: options(without("airlines"), (r) => r.airlines),
    countries: options(without("countries"), (r) => [countryOf(r.trip.dest_in) ?? ""].filter(Boolean)),
    vacation: options(without("vacation"), (r) => [r.trip.vacation_days]).sort((a, b) => a.key - b.key),
    priceMax: rows.reduce((max, r) => Math.max(max, r.trip.total), 0),
    separate: without("selfTransfer").filter((r) => r.separate).length,
  };
}

export type DayPrice = { date: string; price: number; n: number };

/** Cheapest price per departure day or weekend, whatever the limit. */
export function datePrices(rows: Row[], f: Filters, countryOf: CountryOf, by: "day" | "week"): DayPrice[] {
  return options(applyFilters(rows, f, countryOf, f.maxPrice === null ? ["date", "price"] : ["date"]), (r) => [by === "day" ? r.trip.out_date : weekendOf(r.trip.out_date)])
    .map((o) => ({ date: o.key, price: o.price, n: o.n }))
    .sort((a, b) => a.date.localeCompare(b.date));
}

/** `under`: under the watch's limit; in a World watch, which has none, a deal. */
export type Destination = { code: string; best: Row; n: number; under: boolean; direct: number | null };

/** Best trip per destination (cheapest, or best deal): also those above the limit, unless a max price is set. */
export function destinations(rows: Row[], f: Filters, countryOf: CountryOf): Destination[] {
  const order = f.sort === "deal" ? ORDER.deal : byPrice;
  const found = new Map<string, Destination>();
  for (const r of applyFilters(rows, f, countryOf, f.maxPrice === null ? ["place", "price"] : ["place"])) {
    const d = found.get(r.trip.dest_in);
    const direct = r.trip.stops === 0 ? r.trip.total : Infinity;
    const best = d && order(d.best, r) <= 0 ? d.best : r;
    const cheapestDirect = Math.min(d?.direct ?? Infinity, direct);
    found.set(r.trip.dest_in, { code: r.trip.dest_in, best, n: (d?.n ?? 0) + 1, under: f.trip === "world" ? best.trip.deal_label !== "" : best.trip.total <= best.trip.max_allowed, direct: Number.isFinite(cheapestDirect) ? cheapestDirect : null });
  }
  return [...found.values()].sort((a, b) => order(a.best, b.best));
}
