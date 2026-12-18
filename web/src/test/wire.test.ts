import { describe, expect, it } from "vitest";
import { bytes } from "@/lib/format";
import { decodeFares, decodeTrips, estimateBytes, FS, keyParts, kiwiDeepLink, LS, RS, STANDARD_LINKS } from "@/lib/wire";

const row = (...fields: (string | number)[]) => fields.join(FS);

describe("compact trips", () => {
  it("decode into the trip the page used before: airports and dates from the key, nights and open jaw computed", () => {
    const text = row("BSL-NBE:2027-01-14|TUN-SXB:2027-01-17", "1.5", 1, "", "99.98", "120.00", 0, 0, "11", "12", `Self-transfer${LS}Kiwi`, "legs", "", "", "150.00", "33.3", "25.1", "", "");
    expect(decodeTrips(text)).toEqual([
      {
        trip_key: "BSL-NBE:2027-01-14|TUN-SXB:2027-01-17", vacation_days: 1.5, vacation_estimated: true, origin: "BSL", dest_in: "NBE", dest_out: "TUN",
        return_to: "SXB", out_date: "2027-01-14", ret_date: "2027-01-17", nights: 3, pattern: "", total: 99.98, max_allowed: 120, open_jaw: true,
        self_transfer: false, stops: 0, out_ids: [11], ret_ids: [12], warnings: ["Self-transfer", "Kiwi"], kind: "legs", band: "", offer: null,
        expected: 150, deal_pct: 33.3, deal_score: 25.1, deal_label: "", bridge: "",
      },
    ]);
    expect(decodeTrips(null)).toEqual([]);
  });

  it("read the ends of a self-transfer from its key", () => {
    expect(keyParts("FKB-STN:2027-01-08,STN-DUB:2027-01-09|DUB-STN:2027-01-10,STN-FKB:2027-01-10")).toEqual({
      origin: "FKB", dest_in: "DUB", out_date: "2027-01-08", dest_out: "DUB", return_to: "FKB", ret_date: "2027-01-10",
    });
  });

  it("rebuild a sweep price's two directions and its Kiwi link", () => {
    const offer = ["18:30:00", "2026-12-04", "20:45:00", "60.0", "20:00:00", "", "", "60.0"].join(LS);
    const text = row("BSL-TIA:2026-12-04|TIA-BSL:2026-12-07", "0.0", 0, "near", "120.00", "10000.00", 0, 0, "", "", "", "offer", "near", offer, "210.00", "42.9", "40.0", "deal", "");
    const second = row("BSL-TIA:2026-12-11|TIA-BSL:2026-12-14", "0.0", 0, "near", "130.00", "10000.00", 0, 0, "", "", "", "offer", "near", offer, "", "", "", "", "");
    const [trip, other] = decodeTrips(`${text}${RS}${second}`);
    const link = "https://www.kiwi.com/deep?from=BSL&to=TIA&departure=2026-12-04&return=2026-12-07&lang=en"; // kiwi.py booking_url
    expect(kiwiDeepLink("BSL", "TIA", "2026-12-04", "2026-12-07")).toBe(link);
    expect(trip.offer).toEqual([
      { origin: "BSL", dest: "TIA", dep_date: "2026-12-04", dep_time: "18:30:00", arr_date: "2026-12-04", arr_time: "20:45:00", price: 60, booking_url: link },
      { origin: "TIA", dest: "BSL", dep_date: "2026-12-07", dep_time: "20:00:00", arr_date: null, arr_time: null, price: 60, booking_url: link },
    ]);
    expect([trip.out_ids, trip.vacation_days, other.expected, other.deal_pct, other.deal_score]).toEqual([[], 0, null, null, null]);
  });
});

describe("compact fares", () => {
  it("decode a fare with its sources", () => {
    const text = row(7, "BSL", "NBE", "2027-01-14", "19:05:00", "", "2027-01-14", "21:10:00", 1, "U2", "U21234", 0, "", 0, "47.99", "personal item only", "google",
      "https://www.google.com/travel/flights?tfs=x", 1764581820123, 0, 125, `google:47.99${LS}kiwi:52.00`);
    expect(decodeFares(text)).toEqual([
      {
        id: 7, origin: "BSL", dest: "NBE", dep_date: "2027-01-14", dep_time: "19:05:00", dep_not_before: null, arr_date: "2027-01-14", arr_time: "21:10:00",
        arr_estimated: true, carrier: "U2", flight_no: "U21234", stops: 0, via: [], separate_tickets: false, price: 47.99, bag_label: "personal item only",
        source: "google", booking_url: "https://www.google.com/travel/flights?tfs=x", last_seen: new Date(1764581820123), bundle: false, duration_min: 125,
        sources: [{ source: "google", price: 47.99 }, { source: "kiwi", price: 52 }],
      },
    ]);
  });

  it("rebuild a source's standard link exactly as the fetcher writes it", () => {
    // Printed by fetcher/src/flight_tracker/sources/*.py booking_url for these routes on 2027-01-08.
    expect(STANDARD_LINKS.ryanair("FKB", "STN", "2027-01-08")).toBe(
      "https://www.ryanair.com/gb/en/trip/flights/select?adults=1&teens=0&children=0&infants=0&dateOut=2027-01-08&isConnectedFlight=false&isReturn=false&discount=0&originIata=FKB&destinationIata=STN",
    );
    expect(STANDARD_LINKS.wizz("BSL", "BUD", "2027-01-08")).toBe("https://www.wizzair.com/en-gb/booking/select-flight/BSL/BUD/2027-01-08/null/1/0/0/null");
    expect(STANDARD_LINKS.kiwi("BSL", "NBE", "2027-01-08")).toBe("https://www.kiwi.com/deep?from=BSL&to=NBE&departure=2027-01-08&lang=en");
    expect(STANDARD_LINKS.tunisair("SXB", "TUN", "2027-01-08")).toBe("https://flights.tunisair.com/en/SXB-TUN/R");
    expect(STANDARD_LINKS.volotea("SXB", "OPO", "2027-01-08")).toBe("https://www.volotea.com/en/");
    const [fare] = decodeFares(row(9, "FKB", "STN", "2027-01-08", "18:30:00", "", "", "", 0, "FR", "FR1", 1, "BGY,CIA", 1, "20.00", "", "ryanair", "~", 0, 1, "", ""));
    expect([fare.booking_url, fare.via, fare.separate_tickets, fare.bundle, fare.duration_min, fare.sources]).toEqual([STANDARD_LINKS.ryanair("FKB", "STN", "2027-01-08"), ["BGY", "CIA"], true, true, null, []]);
  });
});

describe("transfer", () => {
  it("estimates a result's bytes on the wire", () => {
    expect(estimateBytes([{ a: "abc", b: 12, c: null }])).toBe(30 + 7 + (4 + 3) + (4 + 2) + 4);
    expect(estimateBytes([{ rows: "x".repeat(100) }])).toBe(30 + 7 + 4 + 100);
    expect(estimateBytes([])).toBe(30);
  });

  it("writes bytes as Neon counts them", () => {
    expect([bytes(512), bytes(640_000), bytes(1_234_567), bytes(3_400_000_000)]).toEqual(["512 B", "640 kB", "1.2 MB", "3.40 GB"]);
  });
});
