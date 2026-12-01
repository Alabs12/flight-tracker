import { beforeAll, describe, expect, it } from "vitest";
import { cleanUrl } from "@/lib/db";
import { addDays, monthGrids, todayBerlin, weekday, weekendOf } from "@/lib/dates";
import { parseFilters } from "@/lib/filters";
import { asOf, count, dayRange, dealText, daysOff, duration, euro, euroShort, minuteClock, priceChange, sourceList, tripDates, usually, vacation } from "@/lib/format";
import { combine, heatStep, mergeSeries } from "@/lib/history";
import { billedMinutes, monthEstimate } from "@/lib/minutes";
import { createToken, hashPassword, readToken, safeEqual, verifyPassword } from "@/lib/session";
import { parseSetting, settingOn, SETTINGS, SOURCES } from "@/lib/settings";
import { bandNights, DEFAULT_BANDS, newWatch, watchPath, watchSchema } from "@/lib/watch-schema";

beforeAll(() => {
  process.env.AUTH_SECRET = "x".repeat(40);
});

describe("session", () => {
  it("round-trips and expires", () => {
    const token = createToken(7, 1000);
    expect(readToken(token, 2000)?.userId).toBe(7);
    expect(readToken(token, 1000 + 61 * 86_400_000)).toBeNull();
  });
  it("rejects anything tampered with", () => {
    const token = createToken(1);
    const [body, mac] = token.split(".");
    const forged = Buffer.from(JSON.stringify({ u: 2, e: Date.now() + 1e9 })).toString("base64url");
    for (const bad of [`${forged}.${mac}`, body, `${body}.`, `${token}.x`, `${body}.${mac.slice(1)}`, "", undefined]) expect(readToken(bad)).toBeNull();
    process.env.AUTH_SECRET = "y".repeat(40);
    expect(readToken(token)).toBeNull();
    process.env.AUTH_SECRET = "x".repeat(40);
  });
  it("refuses a weak secret", () => {
    process.env.AUTH_SECRET = "short";
    expect(() => createToken(1)).toThrow(/32/);
    process.env.AUTH_SECRET = "x".repeat(40);
  });
  it("hashes passwords with a salt", () => {
    const a = hashPassword("correct horse");
    expect(a).not.toBe(hashPassword("correct horse"));
    expect(verifyPassword("correct horse", a)).toBe(true);
    expect(verifyPassword("wrong", a)).toBe(false);
    expect(verifyPassword("x", "garbage")).toBe(false);
    expect(safeEqual("a", "a") && !safeEqual("a", "ab")).toBe(true);
  });
});

describe("database url", () => {
  it("drops what postgres.js cannot handle", () => {
    const url = cleanUrl("postgresql://u:p%40ss@ep-x-pooler.eu.neon.tech/db?sslmode=require&channel_binding=require");
    expect(url).not.toContain("channel_binding");
    expect(url).toContain("sslmode=require");
    expect(url).toContain("p%40ss");
  });
});

describe("price history", () => {
  it("adds up step functions from the moment all legs exist", () => {
    const a = [{ t: 1, price: 50 }, { t: 5, price: 30 }];
    const b = [{ t: 3, price: 60 }, { t: 5, price: 80 }, { t: 9, price: 10 }];
    expect(combine([a, b])).toEqual([{ t: 3, price: 110 }, { t: 9, price: 40 }]);
    expect(combine([a, []])).toEqual([]);
  });
  it("merges the sources of one flight into the cheapest price", () => {
    const kiwi = { points: [{ t: 1, price: 47 }, { t: 3, price: 30 }], end: null };
    const google = { points: [{ t: 2, price: 32 }, { t: 4, price: 28 }], end: 6 };
    expect(mergeSeries([kiwi, google])).toEqual([{ t: 1, price: 47 }, { t: 2, price: 32 }, { t: 3, price: 30 }, { t: 4, price: 28 }, { t: 6, price: 30 }]);
    expect(mergeSeries([kiwi])).toBe(kiwi.points);
    expect(mergeSeries([{ points: [{ t: 5, price: 9 }], end: 5 }, { points: [{ t: 4, price: 8 }], end: 4 }])).toEqual([{ t: 4, price: 8 }, { t: 5, price: 9 }]);
    expect(sourceList([{ source: "google", price: 32 }, { source: "kiwi", price: 47 }])).toBe("Google Flights 32,00\u00a0€, Kiwi.com 47,00\u00a0€");
    expect(sourceList([{ source: "wizz", price: 32 }])).toBe("Wizz Air");
  });
  it("ranks heat steps by price, cheapest strongest", () => {
    const sorted = [10, 20, 30, 40, 50];
    expect(sorted.map((p) => heatStep(p, sorted))).toEqual([4, 3, 2, 1, 0]);
    expect(heatStep(10, [10])).toBe(4);
    expect(heatStep(10, [10, 10])).toBe(4);
  });
});

describe("dates", () => {
  it("knows weekdays and weekends", () => {
    expect(weekday("2027-02-07")).toBe(7);
    for (const d of ["2027-02-04", "2027-02-05", "2027-02-06", "2027-02-07"]) expect(weekendOf(d)).toBe("2027-02-05");
    expect(addDays("2027-02-28", 1)).toBe("2027-03-01");
  });
  it("uses Berlin time for today", () => {
    expect(todayBerlin(new Date("2026-12-31T23:30:00Z"))).toBe("2027-01-01");
  });
  it("builds Monday-first months", () => {
    const [feb, mar] = monthGrids("2027-02-15", 2);
    expect(feb.cells.slice(0, 2)).toEqual(["2027-02-01", "2027-02-02"]);
    expect(mar.cells).toHaveLength(31);
    expect(monthGrids("2027-05-01", 1)[0].cells.indexOf("2027-05-01")).toBe(5);
  });
});

describe("filters", () => {
  it("parses and ignores nonsense", () => {
    const f = parseFilters({ origin: ["BSL", "x'; DROP"], nmin: "2", vac: "0,5", max: "abc", date: "2027-02-30x", stops: "direct" });
    expect(f.origins).toEqual(["BSL"]);
    expect([f.nightsMin, f.maxVacation, f.maxPrice, f.date, f.stops]).toEqual([2, 0.5, null, null, [0]]);
    expect(parseFilters({ date: "2027-13-45" }).date).toBeNull();
  });
});

describe("actions minutes", () => {
  const run = (start: string, secs: number) => ({ startedAt: new Date(start), finishedAt: new Date(Date.parse(start) + secs * 1000) });
  it("rounds every job up", () => {
    expect(billedMinutes(run("2026-12-01T05:17:00Z", 540), 75)).toBe(11);
    expect(billedMinutes({ startedAt: new Date(), finishedAt: null }, 75)).toBe(2);
  });
  it("projects the month", () => {
    const runs = Array.from({ length: 40 }, (_, i) => run(new Date(Date.UTC(2026, 11, 1) + i * 6 * 3_600_000).toISOString(), 540));
    const e = monthEstimate(runs, 75, new Date("2026-12-11T00:00:00Z"));
    expect(e.used).toBe(440);
    expect(e.projected).toBeCloseTo(440 + 44 * 21, -1);
    expect(monthEstimate([], 75, new Date())).toEqual({ used: 0, projected: 0 });
  });
});

describe("settings", () => {
  const def = (key: string) => SETTINGS.find((s) => s.key === key)!;
  it("accepts good values", () => {
    expect(parseSetting(def("alert_redrop_eur"), "7,5")).toBe(7.5);
    expect(parseSetting(def("hubs"), "stn, bgy")).toEqual(["STN", "BGY"]);
    expect(parseSetting(def("disabled_sources"), "")).toEqual([]);
    expect(parseSetting(def("disabled_sources"), "kiwi, volotea")).toEqual(["kiwi", "volotea"]);
    expect(parseSetting(def("actions_minutes_limit"), "0")).toBe(0);
    expect(parseSetting(def("neon_guard"), "false")).toBe(false);
    expect([settingOn({}, "neon_guard"), settingOn({ neon_guard: false }, "neon_guard")]).toEqual([true, false]);
    expect(parseSetting(def("pacing_seconds"), '{"google":[5,9]}')).toEqual({ google: [5, 9] });
  });
  it("lists every source in the per-source settings", () => {
    for (const key of ["source_shares", "max_requests", "pacing_seconds"]) expect(Object.keys(def(key).fallback as object)).toEqual(SOURCES);
    const shares = Object.values(def("source_shares").fallback as Record<string, number>);
    expect(shares.reduce((a, b) => a + b, 0)).toBeCloseTo(1);
  });
  it("rejects bad ones", () => {
    for (const [key, value] of [["run_budget_seconds", "5000"], ["alert_group_eur", ""], ["deal_prior", '{"base":[1,2]}'], ["deal_prior", '{"borders_km":[6000,2500]}'], ["deal_penalties", '{"vacation_day":-1}'], ["deal_penalties", '{"rain":5}'], ["half_day_return_arrival", "25:00"], ["hubs", "LONDON"], ["disabled_sources", "easyjet"], ["neon_guard", "maybe"], ["neon_compute_cu", "0"],
      ["pacing_seconds", '{"google":[0,0]}'], ["max_requests", '{"easyjet":1}'], ["max_requests", "[]"], ["max_requests", "{"]] as const)
      expect(() => parseSetting(def(key), value), `${key}=${value}`).toThrow();
  });
  it("every default is valid", () => {
    for (const s of SETTINGS) {
      const text = s.type === "list" ? (s.fallback as string[]).join(",") : s.type === "json" ? JSON.stringify(s.fallback) : String(s.fallback);
      expect(parseSetting(s, text)).toEqual(s.fallback);
    }
  });
});

describe("watch validation", () => {
  it("accepts the defaults", () => {
    expect(watchSchema.safeParse(newWatch("tunisia")).success).toBe(true);
    expect(watchSchema.safeParse(newWatch("explore")).success).toBe(true);
  });
  it("keeps the fixed decisions", () => {
    const t = newWatch("tunisia");
    for (const bad of [{ dests: ["DJE"] }, { max_stops: 1 }, { dests: [] }, { nights_min: 6 }, { max_vacation_days: 0.3 }, { origins: [] }, { max_price_eur: 0 }])
      expect(watchSchema.safeParse({ ...t, ...bad }).success, JSON.stringify(bad)).toBe(false);
  });
});

describe("format", () => {
  it("formats money and days", () => {
    expect([vacation(0), vacation(0.5), vacation(1), vacation(1, true)]).toEqual(["0 days", "0.5 days", "1 day", "≤ 1 day"]);
  });
});

describe("search texts", () => {
  it("formats durations, days off and dates", () => {
    const plain = (text: string) => text.replaceAll("\u00a0", " ");
    expect([275, 60, 45, 0].map((m) => plain(duration(m)))).toEqual(["4 h 35 min", "1 h", "45 min", "0 min"]);
    expect([plain(duration(95, true)), duration(null)]).toEqual(["~1 h 35 min", ""]);
    expect([daysOff(0), daysOff(0.5), daysOff(1), daysOff(1.5, true)]).toEqual(["No day off", "0.5 day off", "1 day off", "≤ 1.5 days off"]);
    expect([dayRange("2027-02-05", "2027-02-07"), dayRange("2027-01-29", "2027-02-01")]).toEqual(["5–7 Feb", "29 Jan – 1 Feb"]);
    expect([tripDates("2027-02-05", "2027-02-07"), tripDates("2027-01-29", "2027-02-01")]).toEqual(["Fri 5 – Sun 7 Feb", "Fri 29 Jan – Mon 1 Feb"]);
    expect([minuteClock(0), minuteClock(1110), minuteClock(1440)]).toEqual(["00:00", "18:30", "24:00"]);
  });
});

describe("German prices", () => {
  const plain = (text: string) => text.replaceAll("\u00a0", " ");
  it("formats money", () => {
    expect([1234.56, 41.98, 120, 0.5, 1_000_000].map((v) => plain(euro(v)))).toEqual(["1.234,56 €", "41,98 €", "120,00 €", "0,50 €", "1.000.000,00 €"]);
    expect([64.4, 64.5, 1234.56].map((v) => plain(euroShort(v)))).toEqual(["64 €", "65 €", "1.235 €"]);
    expect(euro(5)).toContain("\u00a0€"); // never breaks before the sign
    expect(count(3641)).toBe("3.641");
  });
  it("describes a change", () => {
    const change = (now: number, before: number) => {
      const c = priceChange(now, before);
      return c && [plain(c.text), c.tone];
    };
    expect(change(74, 86)).toEqual(["−12 € · −14 %", "good"]);
    expect(change(86, 74)).toEqual(["+12 € · +16 %", "bad"]);
    expect(change(99.6, 100)).toEqual(["−0,40 € · <1 %", "good"]);
    expect(change(1300, 100)).toEqual(["+1.200 € · +1.200 %", "bad"]);
    expect([change(50, 50), change(50.001, 50), change(50, 0)]).toEqual([null, null, null]);
  });
  it("tells when prices were checked", () => {
    const now = new Date("2026-11-30T16:00:00Z");
    expect(asOf("2026-11-30T14:08:00Z", now)).toBe("15:08");
    expect(asOf("2026-11-29T14:08:00Z", now)).toBe("29 Nov, 15:08");
    expect(asOf("2026-11-29T23:30:00Z", now)).toBe("00:30"); // already today in Berlin
  });
});

describe("map filter", () => {
  it("reads the chosen place and nothing else", () => {
    expect(parseFilters({ place: "BCN" }).place).toBe("BCN");
    expect([parseFilters({ place: "bcn' OR 1" }).place, parseFilters({}).place]).toEqual([null, null]);
  });
});

describe("world watches", () => {
  const world = newWatch("world");
  const valid = (over: object) => watchSchema.safeParse({ ...world, ...over }).success;
  it("come with three bands and no price limit", () => {
    expect(watchSchema.safeParse(world).success).toBe(true);
    expect(world.bands.map((b) => [b.to_km, b.max_stops, b.penalise])).toEqual([[2500, 1, true], [6000, 1, true], [null, 2, false]]);
    expect([world.max_price_eur, world.far_origins, world.date_from]).toEqual([10_000, [], null]);
    expect([watchPath("world", 3), watchPath("explore", 2), watchPath("tunisia", 1)]).toEqual(["/explore?trip=world&watch=3", "/explore?watch=2", "/tunisia?watch=1"]);
  });
  it("derive the nights of the far band from its vacation days (same numbers as the fetcher)", () => {
    expect(DEFAULT_BANDS.map(bandNights)).toEqual([[2, 4], [4, 9], [7, 14]]);
    expect(bandNights({ nights_min: null, nights_max: null, vac_min: 10, vac_max: 10 })).toEqual([12, 18]);
    expect(bandNights({ nights_min: 10, nights_max: 12, vac_min: 5, vac_max: 8 })).toEqual([10, 12]);
  });
  it("are checked", () => {
    const bands = (change: (b: typeof DEFAULT_BANDS) => void) => {
      const copy = structuredClone(DEFAULT_BANDS);
      change(copy);
      return valid({ bands: copy });
    };
    expect(valid({ bands: [] })).toBe(false);
    expect(valid({ date_from: "2027-01-01" })).toBe(false); // always the full look-ahead
    expect(bands((b) => void (b[2].vac_min = 9))).toBe(false); // 9 to 8 days
    expect(bands((b) => void (b[1].to_km = 2000))).toBe(false); // below the first border
    expect(bands((b) => void (b[2].to_km = 9000))).toBe(false); // the last band has no end
    expect(bands((b) => void (b[2].vac_max = 8.3))).toBe(false);
    expect(bands((b) => void Object.assign(b[2], { vac_min: 6, vac_max: 10.5, nights_min: 9, nights_max: 16 }))).toBe(true);
  });
  it("write deals like the app does", () => {
    const plain = (x: string) => x.replaceAll("\u00a0", " ");
    expect([62.3, 299, 304, 1034.9].map((v) => plain(usually(v)))).toEqual(["~60 €", "~300 €", "~300 €", "~1.030 €"]);
    expect([45.3, 0.4, -10, null].map((v) => plain(dealText(v)))).toEqual(["−45 %", "", "", ""]);
  });
});
