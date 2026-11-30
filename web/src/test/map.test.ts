import { describe, expect, it } from "vitest";
import { arc, boundsOf, CLUSTER_MAX_ZOOM, clusterPlaces, pixels, restyle, routePaths, type Place } from "@/lib/trip-map";

const place = (code: string, lon: number, lat: number, price: number, under = true): Place => ({ code, city: code, at: [lon, lat], price, under, n: 1 });
const STN = place("STN", 0.24, 51.89, 42);
const LGW = place("LGW", -0.19, 51.15, 60);
const DUB = place("DUB", -6.27, 53.42, 70);
const AGA = place("AGA", -9.41, 30.32, 154, false);
const ALL = [AGA, DUB, LGW, STN];

describe("clustering", () => {
  it("joins nearby destinations when zoomed out and shows the cheapest price", () => {
    const clusters = clusterPlaces(ALL, 2);
    const london = clusters.find((c) => c.id === "STN")!;
    expect(london.places.map((p) => p.code)).toEqual(["STN", "LGW", "DUB"]);
    expect([london.price, london.under, london.at]).toEqual([42, true, STN.at]);
    expect(clusters.map((c) => c.id)).toEqual(["STN", "AGA"]);
  });
  it("takes them apart when zoomed in", () => {
    expect(clusterPlaces(ALL, 4).map((c) => c.places.length)).toEqual([2, 1, 1]);
    expect(clusterPlaces(ALL, CLUSTER_MAX_ZOOM)).toHaveLength(4);
  });
  it("never hides the selected destination", () => {
    const clusters = clusterPlaces(ALL, 2, "LGW");
    expect(clusters.find((c) => c.id === "LGW")!.places).toHaveLength(1);
    expect(clusters.find((c) => c.id === "STN")!.places.map((p) => p.code)).toEqual(["STN", "DUB"]);
  });
  it("is grey only when even the cheapest of the cluster is above the limit", () => {
    const [c] = clusterPlaces([place("A", 1, 45, 150, false), place("B", 1.1, 45, 180, false)], 3);
    expect([c.under, c.places.length]).toEqual([false, 2]);
  });
  it("loses nobody and does not depend on the order", () => {
    for (const zoom of [1, 2, 4, 6, 9]) {
      const a = clusterPlaces(ALL, zoom);
      expect(a.flatMap((c) => c.places).length).toBe(4);
      expect(clusterPlaces([...ALL].reverse(), zoom)).toEqual(a);
    }
    expect(clusterPlaces([], 3)).toEqual([]);
  });
  it("leaves no two pills overlapping", () => {
    const many = Array.from({ length: 60 }, (_, i) => place(`P${i}`, -10 + ((i * 7) % 40), 32 + ((i * 11) % 26), 40 + i));
    const clusters = clusterPlaces(many, 3.2);
    for (const a of clusters)
      for (const b of clusters)
        if (a !== b) {
          const [p, q] = [pixels(a.at, 3.2), pixels(b.at, 3.2)];
          expect(Math.abs(p[0] - q[0]) >= 62 || Math.abs(p[1] - q[1]) >= 34).toBe(true);
        }
  });
});

describe("map geometry", () => {
  it("projects like web mercator", () => {
    expect(pixels([0, 0], 0)).toEqual([256, 256]);
    expect(pixels([180, 0], 1)[0]).toBe(1024);
    expect(pixels([0, 60], 2)[1]).toBeLessThan(pixels([0, 40], 2)[1]);
  });
  it("finds the bounds", () => {
    expect(boundsOf(ALL.map((p) => p.at))).toEqual([[-9.41, 30.32], [0.24, 53.42]]);
    expect(boundsOf([])).toBeNull();
  });
  it("draws the same curve in both directions, ending at the airports", () => {
    const there = arc(STN.at, AGA.at);
    const back = arc(AGA.at, STN.at);
    expect(there[0]).toEqual(STN.at);
    expect(there.at(-1)).toEqual(AGA.at);
    expect([...back].reverse()).toEqual(there);
    const middle = there[16];
    expect(Math.hypot(middle[0] - (STN.at[0] + AGA.at[0]) / 2, middle[1] - (STN.at[1] + AGA.at[1]) / 2)).toBeGreaterThan(1);
  });
});

describe("route lines", () => {
  const airports = { FKB: { lat: 48.8, lon: 8.1 }, BSL: { lat: 47.6, lon: 7.5 }, STN: { lat: 51.9, lon: 0.2 }, DUB: { lat: 53.4, lon: -6.3 }, BCN: { lat: 41.3, lon: 2.1 }, TNG: { lat: 35.7, lon: -5.9 } };
  const fare = (origin: string, dest: string, via: string[] = [], separate_tickets = false) => ({ origin, dest, via, separate_tickets });
  const fares = { 1: fare("FKB", "STN"), 2: fare("STN", "DUB"), 3: fare("DUB", "BSL"), 4: fare("BSL", "TNG", ["BCN"]), 5: fare("TNG", "BSL", ["BCN"], true) };

  it("is dashed and goes via the hub for self-transfer, solid for a direct flight", () => {
    const paths = routePaths([{ dest_in: "DUB", dest_out: "DUB", out_ids: [1, 2], ret_ids: [3] }], fares, airports, "DUB");
    expect(paths.map((p) => [p.dashed, p.hubs.map((h) => h.code)])).toEqual([[true, ["STN"]], [false, []]]);
    expect(paths[0].points[0]).toEqual([8.1, 48.8]);
    expect(paths[0].points.at(-1)).toEqual([-6.3, 53.4]);
    expect(paths[1].points[0]).toEqual([7.5, 47.6]); // the way back, drawn from home
  });
  it("draws a connecting fare solid, separately ticketed airlines dashed, and every way once", () => {
    const trip = { dest_in: "TNG", dest_out: "TNG", out_ids: [4], ret_ids: [5] };
    const paths = routePaths([trip, trip], fares, airports, "TNG");
    expect(paths.map((p) => [p.dashed, p.hubs[0].code])).toEqual([[false, "BCN"], [true, "BCN"]]);
  });
  it("ignores other destinations, unknown flights and unknown airports", () => {
    expect(routePaths([{ dest_in: "BCN", dest_out: "BCN", out_ids: [1], ret_ids: [2] }], fares, airports, "DUB")).toEqual([]);
    expect(routePaths([{ dest_in: "DUB", dest_out: "DUB", out_ids: [99], ret_ids: [] }], fares, airports, "DUB")).toEqual([]);
    expect(routePaths([{ dest_in: "DUB", dest_out: "DUB", out_ids: [1, 2], ret_ids: [3] }], fares, { FKB: airports.FKB }, "DUB")).toEqual([]);
  });
});

describe("map style", () => {
  const style = {
    sources: { openmaptiles: { type: "vector" }, shade: { type: "raster" } },
    layers: [
      { id: "background", type: "background", paint: { "background-color": "red" } }, { id: "water", type: "fill", paint: {} },
      { id: "highway_minor", type: "line" }, { id: "boundary_country_z5-", type: "line", paint: {} },
      { id: "place_city", type: "symbol", layout: { "icon-image": "circle-11", "text-field": "{name}" }, paint: {} },
    ],
  };
  it("keeps land, water, borders and names in the app's greys", () => {
    const dark = restyle(style, "dark");
    expect(dark.layers.map((l) => l.id)).toEqual(["background", "water", "boundary_country_z5-", "place_city"]);
    expect((dark.layers[1].paint as Record<string, string>)["fill-color"]).toBe("#000000");
    expect((restyle(style, "light").layers[1].paint as Record<string, string>)["fill-color"]).not.toBe("#000000");
    expect(Object.keys(dark.sources)).toEqual(["openmaptiles"]);
    expect(dark.layers[3].layout).not.toHaveProperty("icon-image");
  });
});
