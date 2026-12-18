import { describe, expect, it } from "vitest";
import { parseFilters } from "@/lib/filters";
import { bridgeText, BW_HOLIDAYS, cellHolidays, holidayOn } from "@/lib/holidays";
import { hideVisited, type Row } from "@/lib/search";
import { parseSetting, SETTINGS } from "@/lib/settings";
import { clusterPlaces, type Place as MapPlace } from "@/lib/trip-map";
import type { Place } from "@/lib/types";
import { byCountry, countryAction, fold, placePoints, searchPlaces, visitedList } from "@/lib/visited";

const P: Place[] = [
  { metro: "ro:bucharest", city: "Bucharest", country: "Romania", cc: "RO", lat: 44.5, lon: 26.1, airports: ["BBU", "OTP"] },
  { metro: "hu:budapest", city: "Budapest", country: "Hungary", cc: "HU", lat: 47.4, lon: 19.3, airports: ["BUD"] },
  { metro: "it:milan", city: "Milan", country: "Italy", cc: "IT", lat: 45.6, lon: 9.2, airports: ["BGY", "LIN", "MXP"] },
  { metro: "it:rome", city: "Rome", country: "Italy", cc: "IT", lat: 41.8, lon: 12.4, airports: ["CIA", "FCO"] },
  { metro: "de:düsseldorf", city: "Düsseldorf", country: "Germany", cc: "DE", lat: 51.3, lon: 6.8, airports: ["DUS", "NRN"] },
];

describe("visited places", () => {
  it("finds cities by name, part of it, accents or any airport of the metro area", () => {
    const cities = (q: string) => searchPlaces(P, q).places.map((p) => p.city);
    expect(cities("bu")).toEqual(["Bucharest", "Budapest"]);
    expect(cities("BGY")).toEqual(["Milan"]);
    expect(cities("otp")).toEqual(["Bucharest"]);
    expect(cities("dussel")).toEqual(["Düsseldorf"]);
    expect(cities("ome")).toEqual(["Rome"]);
    expect(cities("x")).toEqual([]);
    expect(fold("Düsseldorf Île")).toBe("dusseldorf ile");
  });
  it("finds countries, to mark all of them", () => {
    expect(searchPlaces(P, "ital").countries.map((c) => [c.country, c.places.length])).toEqual([["Italy", 2]]);
    expect(searchPlaces(P, "IT").countries.map((c) => c.cc)).toEqual(["IT"]);
    expect(byCountry(P).map((c) => c.cc)).toEqual(["DE", "HU", "IT", "RO"]);
  });
  it("asks before a whole country, and removes it when all of it is marked", () => {
    expect(countryAction(P, "IT", new Set())).toEqual({ metros: ["it:milan", "it:rome"], on: true, question: "Mark all 2 places in Italy as visited?" });
    expect(countryAction(P, "IT", new Set(["it:milan"]))?.on).toBe(true);
    expect(countryAction(P, "IT", new Set(["it:milan", "it:rome"]))).toMatchObject({ on: false, question: "Remove all 2 places in Italy from visited?" });
    expect(countryAction(P, "HU", new Set())?.question).toBe("Mark the 1 place in Hungary as visited?");
    expect(countryAction(P, "FR", new Set())).toBeNull();
  });
  it("lists and paints what is visited", () => {
    const seen = new Set(["it:milan", "ro:bucharest", "xx:gone"]);
    expect(visitedList(P, seen).map((p) => p.city)).toEqual(["Milan", "Bucharest"]);
    expect(placePoints(P, seen).features.filter((f) => f.properties?.visited).map((f) => f.properties?.metro)).toEqual(["ro:bucharest", "it:milan"]);
  });
});

describe("hiding visited places", () => {
  const row = (dest: string) => ({ trip: { dest_in: dest, dest_out: dest } }) as Row;
  const rows = [row("OTP"), row("BBU"), row("BCN")];
  const seen = (code: string) => ["OTP", "BBU"].includes(code); // both Bucharest airports
  const dests = (r: Row[]) => r.map((x) => x.trip.dest_in);
  it("leaves out every airport of a visited city", () => expect(dests(hideVisited(rows, parseFilters({}), seen))).toEqual(["BCN"]));
  it("keeps all when asked", () => expect(dests(hideVisited(rows, parseFilters({ visited: "show" }), seen))).toHaveLength(3));
  it("keeps one that is chosen by name", () => {
    expect(dests(hideVisited(rows, parseFilters({ place: "OTP" }), seen))).toEqual(["OTP", "BCN"]);
    expect(dests(hideVisited(rows, parseFilters({ dest: "BBU" }), seen))).toEqual(["BBU", "BCN"]);
  });
  it("dims a cluster only when all of it is visited", () => {
    const at: [number, number] = [26, 44.5];
    const place = (code: string, visited: boolean): MapPlace => ({ code, city: code, at, price: 50, under: true, n: 1, visited });
    expect(clusterPlaces([place("OTP", true), place("BBU", true)], 2).map((c) => c.visited)).toEqual([true]);
    expect(clusterPlaces([place("OTP", true), place("CLJ", false)], 2).map((c) => c.visited)).toEqual([false]);
  });
});

describe("holidays and bridges", () => {
  it("knows the Baden-Württemberg holidays of 2026 to 2028", () => {
    expect(Object.keys(BW_HOLIDAYS).map((d) => d.slice(0, 4))).toEqual([...Array(12).fill("2026"), ...Array(12).fill("2027"), ...Array(12).fill("2028")]);
    expect([holidayOn("2027-05-06"), holidayOn("2028-04-14"), holidayOn("2027-05-07")]).toEqual(["Ascension Day", "Good Friday", undefined]);
  });
  it("marks a day, or a weekend from Thursday to Monday", () => {
    expect(cellHolidays("2027-05-06", "day")).toEqual(["Ascension Day"]);
    expect(cellHolidays("2027-05-07", "week")).toEqual(["Ascension Day"]); // the Friday after it
    expect(cellHolidays("2027-03-26", "week")).toEqual(["Good Friday", "Easter Monday"]);
    expect(cellHolidays("2027-05-14", "week")).toEqual(["Pentecost Monday"]);
    expect(cellHolidays("2027-05-21", "week")).toEqual([]);
  });
  it("says what a bridge costs, like the Telegram message", () => {
    expect([bridgeText("Ascension Day", 1), bridgeText("Ascension Day", 0.5), bridgeText("Ascension Day", 1.5)]).toEqual([
      "Bridge: Ascension Day + 1 vacation day", "Bridge: Ascension Day + 0.5 vacation day", "Bridge: Ascension Day + 1.5 vacation days",
    ]);
  });
});

describe("settings of what matters", () => {
  const def = (key: string) => SETTINGS.find((d) => d.key === key)!;
  it("accepts known regions and airport codes only", () => {
    expect(parseSetting(def("unusual_regions"), "Asia, africa eastern_europe")).toEqual(["asia", "africa", "eastern_europe"]);
    expect(() => parseSetting(def("unusual_regions"), "asia, western_europe")).toThrow();
    expect(parseSetting(def("priority_dests"), "jed, MED")).toEqual(["JED", "MED"]);
    expect(() => parseSetting(def("priority_dests"), "Jeddah")).toThrow();
    expect(parseSetting(def("tip_feeds"), "Travel-Dealz")).toEqual(["travel-dealz"]);
    expect(parseSetting(def("tip_feeds"), "")).toEqual([]);
    expect(() => parseSetting(def("tip_feeds"), "secretflying")).toThrow();
  });
  it("has the deal formula with the fetcher's defaults", () => {
    const keys = ["cheap_base_eur", "cheap_eur_per_km", "tunisia_weight", "priority_weight", "tunisia_free_days", "priority_free_days", "km_per_free_day", "vacation_penalty_pct", "mistake_factor", "bridge_search"];
    expect(keys.map((k) => def(k).fallback)).toEqual([20, 0.03, 1.7, 1.3, 3.5, 7, 1000, 15, 0.5, true]);
  });
});
