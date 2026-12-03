import { describe, expect, it } from "vitest";
import { estimateMinutes, flightMinutes, toUtc } from "@/lib/duration";
import { CLEARED, filterQuery, parseFilters, sidebarCount, type Filters } from "@/lib/filters";
import { mapData } from "@/lib/map-data";
import { applyFilters, bestScore, buildJourney, buildRows, byWeekend, carrierCodes, datePrices, destinations, facets, sortRows, sortTops, timeOk, type SearchFare, type SearchTrip } from "@/lib/search";

let next = 1;
const fares: Record<number, SearchFare> = {};
const fare = (over: Partial<SearchFare>): number => {
  const id = next++;
  fares[id] = {
    id, origin: "BSL", dest: "BCN", dep_date: "2027-02-05", dep_time: "19:00:00", dep_not_before: null, arr_date: "2027-02-05", arr_time: "20:40:00", arr_estimated: false,
    carrier: "VY", flight_no: "", stops: 0, via: [], separate_tickets: false, price: 30, bag_label: "", bundle: false, duration_min: null, source: "kiwi", sources: [], booking_url: "", last_seen: 0, minutes: 100, minutes_estimated: false, ...over,
  };
  return id;
};
const trip = (key: string, out: number[], ret: number[], over: Partial<SearchTrip>): SearchTrip => ({
  trip_key: key, vacation_days: 0, vacation_estimated: false, origin: "BSL", dest_in: "BCN", dest_out: "BCN", return_to: "BSL", out_date: "2027-02-05", ret_date: "2027-02-07", nights: 2,
  pattern: "Fri→Sun", total: 60, max_allowed: 120, open_jaw: false, self_transfer: false, stops: 0, out_ids: out, ret_ids: ret, warnings: [], kind: "legs", band: "", offer: null, expected: null, deal_pct: null, deal_score: null, deal_label: "", bridge: "", ...over,
});

const back = (over: Partial<SearchFare> = {}) => fare({ origin: "BCN", dest: "BSL", dep_date: "2027-02-07", dep_time: "20:00:00", arr_date: "2027-02-07", arr_time: "21:40:00", ...over });
const A = trip("A", [fare({})], [back()], { total: 60 });
const B = trip("B", [fare({ origin: "FKB", dest: "STN", carrier: "RK", minutes: 95 })], [back({ origin: "STN", dest: "BSL", carrier: "U2", dep_time: "07:10:00", minutes: 85 })], {
  total: 48, vacation_days: 1, origin: "FKB", dest_in: "STN", dest_out: "STN", open_jaw: true, pattern: "Fri→Mon", nights: 3,
});
const C = trip("C", [fare({ dest: "STN", carrier: "FR", minutes: 95, arr_time: "20:35:00" }), fare({ origin: "STN", dest: "EDI", dep_date: "2027-02-06", dep_time: "10:35:00", carrier: "FR", minutes: 80 })], [back({ origin: "EDI", minutes: 130 })], {
  total: 40, dest_in: "EDI", dest_out: "EDI", self_transfer: true, stops: 1,
});
const D = trip("D", [fare({ dest: "TNG", carrier: "LH+LX", via: ["FRA", "MAD"], stops: 2, minutes: 600 })], [back({ origin: "TNG", minutes: 300 })], {
  total: 150, dest_in: "TNG", dest_out: "TNG", stops: 2, out_date: "2027-02-12", ret_date: "2027-02-14",
});
const E = trip("E", [fare({ dep_time: null, dep_not_before: "18:00:00", minutes: null, carrier: "" })], [back({ dep_time: null, minutes: null })], { total: 70, out_date: "2027-02-11", vacation_days: 0.5 });
const ROWS = buildRows([A, B, C, D, E], fares);
const COUNTRY: Record<string, string> = { BCN: "ES", STN: "GB", EDI: "GB", TNG: "MA" };
const countryOf = (code: string) => COUNTRY[code];
const NONE = parseFilters({});
const keys = (over: Partial<Filters>, skip?: Parameters<typeof applyFilters>[3]) => applyFilters(ROWS, { ...NONE, ...over }, countryOf, skip).map((r) => r.trip.trip_key).join("");
const ALL: Partial<Filters> = { maxPrice: 1000 };

describe("sort modes", () => {
  it("cheapest: price, then vacation days, then date", () => {
    expect(sortRows(ROWS, "cheapest").map((r) => r.trip.trip_key).join("")).toBe("CBAED");
    const same = buildRows([trip("late", A.out_ids, A.ret_ids, { out_date: "2027-03-05" }), trip("off", A.out_ids, A.ret_ids, { vacation_days: 1 }), trip("early", A.out_ids, A.ret_ids, {})], fares);
    expect(sortRows(same, "cheapest").map((r) => r.trip.trip_key)).toEqual(["early", "late", "off"]);
  });
  it("fastest: travel time both ways, unknown ones last", () => {
    expect(sortRows(ROWS, "fastest").map((r) => r.trip.trip_key).join("")).toBe("BADCE");
    const unknown = buildRows([trip("dear", E.out_ids, E.ret_ids, { total: 90 }), E], fares);
    expect(sortRows(unknown, "fastest").map((r) => r.trip.trip_key)).toEqual(["E", "dear"]);
  });
  it("best: weighs price, travel time and vacation days", () => {
    expect(bestScore(60, 200, 0)).toBe(80);
    expect(bestScore(48, 180, 1)).toBe(91); // 12 € cheaper, but a day off
    expect(sortRows(ROWS, "best").map((r) => r.trip.trip_key).join("")).toBe("ABCED");
    expect(bestScore(50, null, 0)).toBeGreaterThan(bestScore(50, 600, 0));
  });
  it("gives every tab the first row of its order, and nothing for no rows", () => {
    const tops = sortTops(ROWS);
    for (const s of ["cheapest", "best", "fastest"] as const) expect(tops[s]).toBe(sortRows(ROWS, s)[0]);
    expect(sortTops([])).toEqual({ cheapest: null, best: null, fastest: null, deal: null });
  });
  it("does not change the list it is given", () => {
    const before = [...ROWS];
    sortRows(ROWS, "fastest");
    expect(ROWS).toEqual(before);
  });
  it("groups by weekend in calendar order and keeps the sort inside", () => {
    expect(byWeekend(sortRows(ROWS, "cheapest")).map(([w, r]) => [w, r.map((x) => x.trip.trip_key).join("")])).toEqual([["2027-02-05", "CBA"], ["2027-02-12", "ED"]]);
  });
});

describe("filters", () => {
  it("price: the watch limit by default, an own limit, or any price for a chosen date or place", () => {
    expect(keys({})).toBe("ABCE");
    expect(keys({ maxPrice: 50 })).toBe("BC");
    expect(keys({ maxPrice: 150 })).toBe("ABCDE");
    expect(keys({ place: "TNG" })).toBe("D");
    expect(keys({ date: "2027-02-12" })).toBe("D");
    expect(keys({ week: "2027-02-12" })).toBe("DE"); // Thursday belongs to the weekend
    expect(keys({ place: "TNG", maxPrice: 100 })).toBe("");
  });
  it("stops: direct, one, two and more, in any combination", () => {
    expect(keys({ ...ALL, stops: [0] })).toBe("ABE");
    expect(keys({ ...ALL, stops: [1] })).toBe("C");
    expect(keys({ ...ALL, stops: [2] })).toBe("D");
    expect(keys({ ...ALL, stops: [0, 2] })).toBe("ABDE");
  });
  it("airlines: trips with one of them, sister companies together", () => {
    expect(keys({ ...ALL, airlines: ["FR"] })).toBe("BC"); // RK is Ryanair UK
    expect(keys({ ...ALL, airlines: ["U2"] })).toBe("B");
    expect(keys({ ...ALL, airlines: ["LX"] })).toBe("D");
    expect(carrierCodes("LH+LX")).toEqual(["LH", "LX"]);
    expect(carrierCodes("")).toEqual([]);
  });
  it("times: inside the range; unknown ones only when the known bound is enough", () => {
    expect(keys({ ...ALL, departure: [0, 18 * 60] })).toBe("");
    expect(keys({ ...ALL, departure: [18 * 60, 1440] })).toBe("ABCDE");
    expect(keys({ ...ALL, departure: [18 * 60 + 30, 1440] })).toBe("ABCD");
    expect(keys({ ...ALL, return: [0, 720] })).toBe("B");
    expect(keys({ ...ALL, return: [19 * 60, 1440] })).toBe("ACD");
    expect(timeOk(null, [0, 600])).toBe(false);
    expect(timeOk(null, null)).toBe(true);
  });
  it("vacation days, nights, pattern, airports, country, self-transfer", () => {
    expect(keys({ ...ALL, maxVacation: 0 })).toBe("ACD");
    expect(keys({ ...ALL, maxVacation: 0.5 })).toBe("ACDE");
    expect(keys({ ...ALL, nightsMin: 3 })).toBe("B");
    expect(keys({ ...ALL, nightsMax: 2 })).toBe("ACDE");
    expect(keys({ ...ALL, patterns: ["Fri→Mon"] })).toBe("B");
    expect(keys({ ...ALL, origins: ["BSL"] })).toBe("ACDE"); // B starts at FKB
    expect(keys({ ...ALL, origins: ["BSL", "FKB"] })).toBe("ABCDE");
    expect(keys({ ...ALL, dests: ["STN", "TNG"] })).toBe("BD");
    expect(keys({ ...ALL, countries: ["GB"] })).toBe("BC");
    expect(keys({ ...ALL, selfTransfer: false })).toBe("ABDE");
  });
  it("counts uncooperative airlines of one booking as self-transfer", () => {
    const [row] = buildRows([trip("S", [fare({ via: ["OTP"], separate_tickets: true })], [back()], { stops: 1 })], fares);
    expect([row.separate, row.trip.self_transfer]).toEqual([true, false]);
    expect(applyFilters([row], { ...NONE, selfTransfer: false }, countryOf)).toEqual([]);
  });
  it("combines all of them", () => {
    expect(keys({ ...ALL, countries: ["GB"], stops: [0], airlines: ["FR"], maxVacation: 1 })).toBe("B");
  });
});

describe("what the filters offer", () => {
  it("keeps the other options of a group visible, with their cheapest price", () => {
    const x = facets(ROWS, { ...NONE, ...ALL, stops: [1], airlines: [] }, countryOf);
    expect(x.stops.map((o) => [o.key, o.price, o.n])).toEqual([[1, 40, 1], [0, 48, 3], [2, 150, 1]]);
    expect(x.airlines.map((o) => o.key).sort()).toEqual(["FR", "VY"]); // only of the one-stop trips
    expect(facets(ROWS, { ...NONE, ...ALL }, countryOf).airlines.find((o) => o.key === "FR")).toEqual({ key: "FR", price: 40, n: 2 });
  });
  it("lists countries, vacation days and the separate tickets", () => {
    const x = facets(ROWS, { ...NONE, ...ALL, selfTransfer: false }, countryOf);
    expect(x.countries.map((o) => [o.key, o.price])).toEqual([["GB", 48], ["ES", 60], ["MA", 150]]);
    expect(x.vacation.map((o) => o.key)).toEqual([0, 0.5, 1]);
    expect([x.separate, x.priceMax]).toEqual([1, 150]);
  });
  it("shows prices per day and weekend whatever the limit and the chosen date", () => {
    const f = { ...NONE, date: "2027-02-05" };
    expect(datePrices(ROWS, f, countryOf, "day")).toEqual([{ date: "2027-02-05", price: 40, n: 3 }, { date: "2027-02-11", price: 70, n: 1 }, { date: "2027-02-12", price: 150, n: 1 }]);
    expect(datePrices(ROWS, f, countryOf, "week")).toEqual([{ date: "2027-02-05", price: 40, n: 3 }, { date: "2027-02-12", price: 70, n: 2 }]);
    expect(datePrices(ROWS, { ...NONE, maxPrice: 100 }, countryOf, "day")).toHaveLength(2);
  });
  it("makes one card per destination, dear ones marked, hidden by an own limit", () => {
    const all = destinations(ROWS, NONE, countryOf);
    expect(all.map((d) => [d.code, d.best.trip.total, d.n, d.under, d.direct])).toEqual([["EDI", 40, 1, true, null], ["STN", 48, 1, true, 48], ["BCN", 60, 2, true, 60], ["TNG", 150, 1, false, null]]);
    expect(destinations(ROWS, { ...NONE, maxPrice: 50 }, countryOf).map((d) => d.code)).toEqual(["EDI", "STN"]);
    expect(destinations(ROWS, { ...NONE, place: "BCN" }, countryOf)).toHaveLength(4); // the others stay on the map
  });
  it("turns them into map places", () => {
    const airports = { BSL: { city: "Basel", country: "Switzerland", cc: "CH", lat: 47.6, lon: 7.5, flat: [1, 2] as [number, number], metro: "ch:basel" }, BCN: { city: "Barcelona", country: "Spain", cc: "ES", lat: 41.3, lon: 2.1, flat: [3, 4] as [number, number], metro: "es:barcelona" } };
    const m = mapData(["BSL", "XXX"], destinations(ROWS, NONE, countryOf), ROWS, fares, airports, "BCN");
    expect([m.home.length, m.places.map((p) => [p.code, p.price]), m.paths.length]).toEqual([1, [["BCN", 60]], 1]);
  });
});

describe("journeys", () => {
  it("adds up flights and waiting, with the stops on the way", () => {
    const c = ROWS[2];
    expect(c.out!.stops).toEqual([{ code: "STN", wait: 840, transfer: true }]);
    expect(c.out!.minutes).toBe(95 + 840 + 80);
    expect(c.minutes).toBe(95 + 840 + 80 + 130);
    expect(ROWS[3].out!.stops.map((s) => [s.code, s.transfer])).toEqual([["FRA", false], ["MAD", false]]);
  });
  it("marks the next day and survives missing flights", () => {
    expect(buildJourney([fares[fare({ dep_time: "22:10:00", arr_date: "2027-02-06", arr_time: "00:15:00" })]])!.arr.plusDays).toBe(1);
    expect(buildJourney([])).toBeNull();
    const [row] = buildRows([trip("gone", [99999], A.ret_ids, {})], fares);
    expect([row.out, row.minutes, row.ret !== null]).toEqual([null, null, true]);
  });
  it("is estimated when a connection time is unknown", () => {
    const j = buildJourney([fares[fare({ arr_time: null, arr_date: null })], fares[fare({})]])!;
    expect([j.estimated, j.stops[0].wait, j.minutes]).toEqual([true, null, 380]);
  });
});

describe("durations", () => {
  const airports = { BSL: { lat: 47.59, lon: 7.53, tz: "Europe/Zurich" }, TUN: { lat: 36.85, lon: 10.23, tz: "Africa/Tunis" }, STN: { lat: 51.89, lon: 0.24, tz: "Europe/London" } };
  const flight = { origin: "BSL", dest: "STN", dep_date: "2027-02-05", dep_time: "19:00:00", arr_date: "2027-02-05", arr_time: "19:35:00", arr_estimated: false, via: [] as string[] };
  it("respects time zones and clock changes", () => {
    expect(flightMinutes(flight, airports)).toEqual({ minutes: 95, estimated: false });
    const summer = { ...flight, dest: "TUN", dep_date: "2027-07-05", arr_date: "2027-07-05", dep_time: "12:00:00", arr_time: "13:00:00" };
    expect(flightMinutes(summer, airports).minutes).toBe(120); // Tunisia stays on winter time
    expect(new Date(toUtc("2027-03-28", "03:30", "Europe/Zurich")).toISOString()).toBe("2027-03-28T01:30:00.000Z");
    expect(new Date(toUtc("2027-03-28", "01:30", "Europe/Zurich")).toISOString()).toBe("2027-03-28T00:30:00.000Z");
  });
  it("estimates what is not known", () => {
    const guess = flightMinutes({ ...flight, arr_time: null, arr_date: null }, airports);
    expect(guess.estimated).toBe(true);
    expect(guess.minutes).toBeGreaterThan(80);
    expect(estimateMinutes([airports.BSL, airports.STN, airports.TUN])).toBeGreaterThan(estimateMinutes([airports.BSL, airports.TUN]) + 120);
    expect(flightMinutes({ ...flight, arr_time: null, dest: "XXX" }, airports)).toEqual({ minutes: null, estimated: true });
  });
});

describe("the address", () => {
  it("round-trips every filter", () => {
    const f: Filters = {
      trip: "weekend", watch: 2, origins: ["BSL", "SXB"], dests: ["TUN"], countries: ["ES"], patterns: ["Fri→Sun", "Thu→Sun"], nightsMin: 2, nightsMax: 4, maxVacation: 0.5, maxPrice: 80, date: "2027-02-05", week: "2027-02-05",
      stops: [0, 1], airlines: ["FR", "U2"], departure: [1080, 1440], return: [0, 720], selfTransfer: false, showVisited: true, group: true, view: "trips", map: false, calendar: true, place: "BCN", sort: "best",
    };
    const search: Record<string, string[]> = {};
    for (const [k, v] of new URLSearchParams(filterQuery(f))) (search[k] ??= []).push(v);
    expect(parseFilters(search)).toEqual(f);
    expect(filterQuery(NONE)).toBe("");
  });
  it("ignores nonsense and understands old addresses", () => {
    const f = parseFilters({ sort: "dear", dep: "900-100", ret: "0-1440", stops: ["7", "1"], air: "FR,xx;DROP", week: "soon" });
    expect([f.sort, f.departure, f.return, f.stops, f.airlines, f.week]).toEqual(["cheapest", null, null, [1], ["FR"], null]);
    expect(parseFilters({ stops: "direct" }).stops).toEqual([0]);
    expect([parseFilters({ view: "map" }).view, parseFilters({ view: "map" }).map]).toEqual(["trips", true]);
  });
  it("clears what narrows, keeps how it looks", () => {
    const f = parseFilters({ stops: "0", air: "FR", max: "50", place: "BCN", sort: "best", view: "trips", cal: "1" });
    expect(sidebarCount(f)).toBe(3);
    expect(filterQuery({ ...f, ...CLEARED })).toBe("?view=trips&cal=1&sort=best");
  });
});

describe("world", () => {
  const W = [
    trip("far", A.out_ids, A.ret_ids, { total: 500, dest_in: "TNG", dest_out: "TNG", max_allowed: 10_000, deal_score: 48, deal_pct: 50, deal_label: "deal", kind: "bundle" }),
    trip("near", A.out_ids, A.ret_ids, { total: 60, max_allowed: 10_000, deal_score: 10, deal_pct: 30, kind: "offer", stops: -1 }),
    trip("near2", A.out_ids, A.ret_ids, { total: 90, out_date: "2027-03-05", max_allowed: 10_000, deal_score: 45, deal_pct: 41, deal_label: "deal" }),
    trip("old", A.out_ids, A.ret_ids, { total: 10, dest_in: "EDI", max_allowed: 10_000 }),
  ];
  const rows = buildRows(W, fares);
  const world = parseFilters({ trip: "world" });
  it("sorts by deal score, unrated trips last", () => {
    expect(sortRows(rows, "deal").map((r) => r.trip.trip_key)).toEqual(["far", "near2", "near", "old"]);
    expect(sortTops(rows).deal!.trip.trip_key).toBe("far");
  });
  it("shows everything: there is no price limit", () => {
    expect(applyFilters(rows, world, countryOf)).toHaveLength(4);
    expect(applyFilters(rows, { ...world, maxPrice: 80 }, countryOf).map((r) => r.trip.trip_key)).toEqual(["near", "old"]);
  });
  it("shows the best deal per destination, green when it is one", () => {
    expect(destinations(rows, world, countryOf).map((d) => [d.code, d.best.trip.trip_key, d.under])).toEqual([["TNG", "far", true], ["BCN", "near2", true], ["EDI", "old", false]]);
    expect(destinations(rows, { ...world, sort: "cheapest" }, countryOf).map((d) => [d.code, d.best.trip.trip_key, d.under])).toEqual([["EDI", "old", false], ["BCN", "near", false], ["TNG", "far", true]]);
  });
  it("does not count unknown stops as direct", () => {
    expect(applyFilters(rows, { ...world, stops: [0] }, countryOf).map((r) => r.trip.trip_key)).not.toContain("near");
    expect(destinations(rows.filter((r) => r.trip.kind === "offer"), world, countryOf)[0].direct).toBeNull();
  });
  it("has its own default sort and keeps it out of the address", () => {
    expect([world.sort, parseFilters({}).sort]).toEqual(["deal", "cheapest"]);
    expect(filterQuery(world)).toBe("?trip=world");
    expect(filterQuery({ ...world, sort: "cheapest" })).toBe("?trip=world&sort=cheapest");
    expect(parseFilters({ trip: "world", sort: "cheapest" }).sort).toBe("cheapest");
    expect(filterQuery({ ...NONE, sort: "deal" })).toBe("?sort=deal");
    expect(filterQuery({ ...world, maxPrice: 5, ...CLEARED })).toBe("?trip=world");
  });
  it("uses the known length of a ticket", () => {
    expect(flightMinutes({ origin: "X", dest: "Y", dep_date: "2027-01-01", dep_time: null, arr_date: null, arr_time: null, arr_estimated: false, via: [], duration_min: 905 }, {})).toEqual({ minutes: 905, estimated: false });
  });
});
