/**
 * Compact rows from the database (docs/DECISIONS.md 79). A query sends one text value: records split by U+001E, fields by
 * U+001F, list items by U+001D (control characters no name or text contains). Nothing travels twice: a trip's airports and
 * dates are read from its key, a sweep price's links from the trip, and a link that follows its source's pattern is sent
 * as "~". Decoded here, on the server, into exactly the objects the pages used before. Pure functions, tested in
 * src/test/wire.test.ts.
 */
import type { Fare, OfferLeg, Trip } from "./types";

export const RS = "\u001e";
export const FS = "\u001f";
export const LS = "\u001d";

const DAY_MS = 86_400_000;
const nightsBetween = (from: string, to: string) => Math.round((Date.parse(to) - Date.parse(from)) / DAY_MS);
const records = (text: string | null) => (text ? text.split(RS) : []);
const num = (field: string) => (field === "" ? null : Number(field));
const ids = (field: string) => (field === "" ? [] : field.split(",").map(Number));
const list = (field: string) => (field === "" ? [] : field.split(LS));

/** Kiwi's deep link, as fetcher/src/flight_tracker/sources/kiwi.py `booking_url` builds it. */
export const kiwiDeepLink = (origin: string, dest: string, out: string, back?: string) =>
  `https://www.kiwi.com/deep?from=${origin}&to=${dest}&departure=${out}${back ? `&return=${back}` : ""}&lang=en`;

/** The link each source builds from route and day (fetcher/src/flight_tracker/sources); the query sends "~" for these. */
export const STANDARD_LINKS: Record<string, (origin: string, dest: string, day: string) => string> = {
  ryanair: (o, d, day) =>
    `https://www.ryanair.com/gb/en/trip/flights/select?adults=1&teens=0&children=0&infants=0&dateOut=${day}&isConnectedFlight=false&isReturn=false&discount=0&originIata=${o}&destinationIata=${d}`,
  wizz: (o, d, day) => `https://www.wizzair.com/en-gb/booking/select-flight/${o}/${d}/${day}/null/1/0/0/null`,
  kiwi: (o, d, day) => kiwiDeepLink(o, d, day),
  tunisair: (o, d) => `https://flights.tunisair.com/en/${o}-${d}/R`,
  volotea: () => "https://www.volotea.com/en/",
};

/** 'BSL-STN:2027-01-08,STN-DUB:2027-01-09|DUB-BSL:2027-01-10' (trips.py Trip.key): airports and dates of both directions. */
export function keyParts(key: string) {
  const [out, back] = key.split("|").map((journey) =>
    journey.split(",").map((leg) => {
      const [route, date] = leg.split(":");
      const [origin, dest] = route.split("-");
      return { origin, dest, date };
    }),
  );
  return { origin: out[0].origin, dest_in: out.at(-1)!.dest, out_date: out[0].date, dest_out: back[0].origin, return_to: back.at(-1)!.dest, ret_date: back.at(-1)!.date };
}

/** Fields: queries.ts `TRIP_TEXT`. */
export function decodeTrips(text: string | null): Omit<Trip, "watch_id">[] {
  return records(text).map((record) => {
    const [trip_key, vacation, estimated, pattern, total, max, selfTransfer, stops, out, ret, warnings, kind, band, offer, expected, pct, score, label, bridge] = record.split(FS);
    const { origin, dest_in, out_date, dest_out, return_to, ret_date } = keyParts(trip_key);
    let legs: [OfferLeg, OfferLeg] | null = null;
    if (offer !== "") {
      const o = offer.split(LS).map((x) => (x === "" ? null : x));
      const link = kiwiDeepLink(origin, dest_in, out_date, ret_date);
      legs = [
        { origin, dest: dest_in, dep_date: out_date, dep_time: o[0], arr_date: o[1], arr_time: o[2], price: Number(o[3]), booking_url: link },
        { origin: dest_out, dest: return_to, dep_date: ret_date, dep_time: o[4], arr_date: o[5], arr_time: o[6], price: Number(o[7]), booking_url: link },
      ];
    }
    return {
      trip_key, vacation_days: Number(vacation), vacation_estimated: estimated === "1", origin, dest_in, dest_out, return_to, out_date, ret_date,
      nights: nightsBetween(out_date, ret_date), pattern, total: Number(total), max_allowed: Number(max), open_jaw: origin !== return_to || dest_in !== dest_out,
      self_transfer: selfTransfer === "1", stops: Number(stops), out_ids: ids(out), ret_ids: ids(ret), warnings: list(warnings), kind: kind as Trip["kind"], band,
      offer: legs, expected: num(expected), deal_pct: num(pct), deal_score: num(score), deal_label: label as Trip["deal_label"], bridge,
    };
  });
}

/** Fields: queries.ts `FARE_TEXT`. */
export function decodeFares(text: string | null): Fare[] {
  return records(text).map((record) => {
    const [id, origin, dest, dep_date, dep_time, not_before, arr_date, arr_time, estimated, carrier, flight_no, stops, via, separate, price, bag_label, source,
      link, last_seen, bundle, duration, sources] = record.split(FS);
    return {
      id: Number(id), origin, dest, dep_date, dep_time: dep_time || null, dep_not_before: not_before || null, arr_date: arr_date || null, arr_time: arr_time || null,
      arr_estimated: estimated === "1", carrier, flight_no, stops: Number(stops), via: via === "" ? [] : via.split(","), separate_tickets: separate === "1",
      price: Number(price), bag_label, source, booking_url: link === "~" ? STANDARD_LINKS[source](origin, dest, dep_date) : link, last_seen: new Date(Number(last_seen)),
      bundle: bundle === "1", duration_min: num(duration),
      sources: list(sources).map((s) => {
        const [name, p] = s.split(":");
        return { source: name, price: Number(p) };
      }),
    };
  });
}

type Json = null | boolean | number | string | Json[] | { [key: string]: Json };

/** Bytes a result took on the wire, roughly: the text of every value plus the protocol's framing per row and field. */
export function estimateBytes(rows: unknown): number {
  if (!Array.isArray(rows)) return 30 + size(rows as Json);
  let bytes = 30;
  for (const row of rows as Record<string, unknown>[]) {
    bytes += 7;
    for (const value of Object.values(row ?? {})) bytes += 4 + size(value as Json | Date);
  }
  return bytes;
}

function size(value: Json | Date | undefined): number {
  if (value === null || value === undefined) return 0;
  if (value instanceof Date) return 29; // "2026-12-01 09:17:00.123456+00"
  if (typeof value === "string") return Buffer.byteLength(value);
  if (typeof value === "object") return Buffer.byteLength(JSON.stringify(value));
  return typeof value === "boolean" ? 1 : String(value).length;
}
