// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

const address = vi.hoisted(() => ({ params: new URLSearchParams() }));
vi.mock("next/navigation", () => ({ usePathname: () => "/explore", useSearchParams: () => address.params, useRouter: () => ({ replace: () => {}, push: () => {} }) }));
vi.mock("@/lib/actions", () => ({ logout: () => {}, refreshNow: async () => ({ ok: true, message: "Started." }) }));

import { Nav } from "@/components/nav";
import { PriceChart } from "@/components/price-chart";
import { PricesAsOf } from "@/components/refresh-button";
import { DealButton, TripCard } from "@/components/search/trip-card";
import { Heatmap } from "@/components/search/heatmap";
import { PricePill } from "@/components/search/price-pill";
import { PriceStrip } from "@/components/search/price-strip";
import { SearchView } from "@/components/search/search-view";
import { RangeSlider, Sheet } from "@/components/ui";
import type { SearchData } from "@/lib/load-search";
import { buildRows, type SearchFare, type SearchTrip } from "@/lib/search";
import type { Cluster } from "@/lib/trip-map";

afterEach(cleanup);
const flat = (text: string | null) => (text ?? "").replaceAll(" ", " ");

describe("price pill", () => {
  const cluster = (under: boolean, n = 1): Cluster => ({
    id: "STN", at: [0, 51], price: 64.4, under,
    places: Array.from({ length: n }, (_, i) => ({ code: `P${i}`, city: `City ${i}`, at: [0, 51], price: 64.4 + i, under, n: 3 })),
  });
  it("shows whole euros, green under the limit, grey otherwise", () => {
    const { rerender } = render(<PricePill cluster={cluster(true)} selected={false} onClick={() => {}} />);
    const pill = () => screen.getByRole("button");
    expect(flat(pill().textContent)).toBe("64 €");
    expect(pill().dataset.tone).toBe("good");
    expect(flat(pill().getAttribute("aria-label"))).toBe("City 0, from 64 €, 3 trips");
    rerender(<PricePill cluster={cluster(false)} selected={false} onClick={() => {}} />);
    expect(pill().dataset.tone).toBeUndefined();
  });
  it("counts the destinations behind a cluster", () => {
    render(<PricePill cluster={cluster(true, 4)} selected={false} onClick={() => {}} />);
    const pill = screen.getByRole("button");
    expect(flat(pill.textContent)).toBe("64 €+3");
    expect(flat(pill.getAttribute("aria-label"))).toBe("4 destinations from 64 €: City 0, City 1, City 2, City 3");
  });
  it("names the selected place, dims the others and reports taps", () => {
    const tap = vi.fn();
    const { rerender } = render(<PricePill cluster={cluster(true)} selected onClick={tap} />);
    expect(flat(screen.getByRole("button").textContent)).toBe("City 064 €");
    expect(screen.getByRole("button").getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(screen.getByRole("button"));
    expect(tap).toHaveBeenCalledOnce();
    rerender(<PricePill cluster={cluster(true)} selected={false} dim onClick={tap} />);
    expect(screen.getByRole("button").hasAttribute("data-dim")).toBe(true);
  });
});

const fare = (over: Partial<SearchFare>): SearchFare => ({
  id: 1, origin: "FKB", dest: "STN", dep_date: "2027-02-05", dep_time: "19:00:00", dep_not_before: null, arr_date: "2027-02-05", arr_time: "19:35:00", arr_estimated: false,
  carrier: "FR", flight_no: "FR8093", stops: 0, via: [], separate_tickets: false, price: 21.99, bag_label: "personal item only", source: "ryanair",
  sources: [{ source: "ryanair", price: 21.99 }], booking_url: "https://example.org/out", last_seen: 0, minutes: 95, minutes_estimated: false, ...over,
});
const trip = (over: Partial<SearchTrip> = {}): SearchTrip => ({
  trip_key: "k", vacation_days: 0.5, vacation_estimated: false, origin: "FKB", dest_in: "STN", dest_out: "STN", return_to: "FKB", out_date: "2027-02-05", ret_date: "2027-02-07",
  nights: 2, pattern: "Fri→Sun", total: 1234.4, max_allowed: 120, open_jaw: false, self_transfer: false, stops: 0, out_ids: [1], ret_ids: [2], warnings: [], ...over,
});
const back = fare({ id: 2, origin: "STN", dest: "FKB", dep_date: "2027-02-07", dep_time: "22:40:00", arr_date: "2027-02-08", arr_time: "01:15:00", price: 19.99, booking_url: "https://example.org/back" });
const AIRPORTS: SearchData["airports"] = {
  FKB: { city: "Karlsruhe", country: "Germany", cc: "DE", lat: 48.8, lon: 8.1, flat: [1, 1] }, STN: { city: "London", country: "United Kingdom", cc: "GB", lat: 51.9, lon: 0.2, flat: [2, 2] },
  BCN: { city: "Barcelona", country: "Spain", cc: "ES", lat: 41.3, lon: 2.1, flat: [3, 3] },
};
const card = (t: SearchTrip, history: Record<number, { t: number; price: number }[]> = {}, legs: SearchFare[] = [fare({}), back]) => {
  const [row] = buildRows([t], Object.fromEntries(legs.map((l) => [l.id, l])));
  return render(<TripCard row={row} watchId={2} airports={AIRPORTS} now={1e12} historyOf={(id) => history[id]} />);
};

describe("result card", () => {
  it("shows both directions, times, next day, price and what is included", () => {
    const { container } = card(trip());
    const text = flat(container.textContent);
    for (const part of ["London, United Kingdom", "Out Fri 5 Feb", "Back Sun 7 Feb", "19:00", "19:35", "01:15", "+1", "1 h 35 min", "Direct", "1.234 €", "1 adult · personal item only", "0.5 day off", "Fri→Sun"]) expect(text).toContain(part);
    expect([...container.querySelectorAll(".badge")].map((b) => b.textContent)).toEqual(["FR", "FR"]);
    expect(container.querySelector("img")).toBeNull(); // no copied logos
    expect(text).not.toContain("under max");
  });
  it("is green when cheaper, red when dearer, and says under max without a change", () => {
    const tone = (total: number, before: number) => {
      const { container, unmount } = card(trip({ total }), { 1: [{ t: 1, price: before - 20 }, { t: 2, price: total - 20 }], 2: [{ t: 1, price: 20 }] });
      const el = [...container.querySelectorAll("p")].find((x) => /^[−+]/.test(x.textContent ?? ""));
      const out = el ? [flat(el.textContent), el.className.includes("text-good"), el.className.includes("text-bad")] : null;
      unmount();
      return out;
    };
    expect(tone(74, 86)).toEqual(["−12 € · −14 %", true, false]);
    expect(tone(90, 80)).toEqual(["+10 € · +13 %", false, true]);
    card(trip({ total: 80 }));
    expect(screen.getByText("under max").className).toContain("text-good");
  });
  it("marks stops with their airport and warns about separate tickets", () => {
    const { container } = card(trip({ self_transfer: true, open_jaw: true, stops: 1, dest_in: "DUB", out_ids: [1, 3] }), {}, [fare({}), fare({ id: 3, origin: "STN", dest: "DUB", dep_time: "23:00:00" }), back]);
    expect([...container.querySelectorAll("[data-stop]")].map((x) => x.getAttribute("data-stop"))).toEqual(["STN"]);
    expect(container.textContent).toContain("1 stop STN");
    expect([...container.querySelectorAll(".tag")].map((x) => x.textContent)).toEqual(["Fri→Sun", "2 nights", "open jaw", "self-transfer"]);
    expect(container.querySelector(".note")!.textContent).toContain("no protection");
  });
  it("opens the prices per flight, the sources and the chart", () => {
    const { container } = card(trip(), { 1: [{ t: 1, price: 30 }], 2: [{ t: 1, price: 20 }] });
    expect(container.querySelector("figure")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Details and price history" }));
    expect(container.querySelector("figure")).not.toBeNull();
    const text = flat(container.textContent);
    for (const part of ["21,99 €", "19,99 €", "1.234,40 €", "Found on Ryanair", "Ryanair FR8093"]) expect(text).toContain(part);
    expect(screen.getByRole("link", { name: "All details and alerts" }).getAttribute("href")).toBe("/trip?watch=2&key=k");
  });
  it("waits for the history with a skeleton", () => {
    card(trip());
    fireEvent.click(screen.getByRole("button", { name: "Details and price history" }));
    expect(screen.getByRole("status", { name: "Loading price history" })).toBeTruthy();
  });
  it("survives flights that are gone", () => {
    const { container } = card(trip({ out_ids: [99] }));
    expect(container.textContent).toContain("Out: this flight is no longer stored.");
  });
});

describe("view deal", () => {
  it("is one link when one page books everything", () => {
    render(<DealButton legs={[fare({}), fare({ id: 2 })]} />);
    expect(screen.getByRole("link", { name: "View deal" }).getAttribute("href")).toBe("https://example.org/out");
  });
  it("offers every ticket otherwise, and closes again", () => {
    render(<DealButton legs={[fare({}), back]} />);
    fireEvent.click(screen.getByRole("button", { name: "View deal" }));
    expect(screen.getAllByRole("link").map((a) => a.getAttribute("href"))).toEqual(["https://example.org/out", "https://example.org/back"]);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryAllByRole("link")).toHaveLength(0);
  });
  it("is off without any link", () => {
    render(<DealButton legs={[fare({ booking_url: "" })]} />);
    expect((screen.getByRole("button") as HTMLButtonElement).disabled).toBe(true);
  });
});

describe("chart, strip, calendar, navigation", () => {
  it("colours the line by direction and has no axes", () => {
    const stroke = (a: number, b: number) => {
      const { container, unmount } = render(<PriceChart title="x" points={[{ t: 1, price: a }, { t: 2, price: b }]} now={10} />);
      const value = container.querySelector("path[stroke]")!.getAttribute("stroke");
      expect(container.querySelectorAll("svg text, svg line")).toHaveLength(0);
      unmount();
      return value;
    };
    expect([stroke(90, 80), stroke(80, 90), stroke(80, 80)]).toEqual(["var(--good)", "var(--bad)", "var(--accent)"]);
  });
  it("survives an empty or single history", () => {
    render(<PriceChart title="x" points={[]} now={10} />);
    expect(screen.getByText("No price history yet.")).toBeTruthy();
    render(<PriceChart title="x" points={[{ t: 5, price: 50 }]} now={4} />);
    expect(screen.getByRole("img").querySelector("path")!.getAttribute("d")).not.toContain("NaN");
  });
  const prices = [40, 50, 60, 70, 80, 90].map((price, i) => ({ date: `2027-02-0${i + 1}`, price, n: 1 }));
  it("paints the cheapest days of the strip green and filters by them", () => {
    const pick = vi.fn();
    const { container } = render(<PriceStrip prices={prices} by="day" selected="2027-02-02" onSelect={pick} />);
    expect([...container.querySelectorAll("[data-cheap]")].map((x) => flat(x.textContent))).toEqual(["Mon 1 Feb40 €"]);
    const cells = [...container.querySelectorAll(".strip-cell")];
    expect(cells.map((c) => c.getAttribute("aria-pressed"))).toEqual(["false", "false", "true", "false", "false", "false", "false"]);
    cells.slice(0, 3).forEach((c) => fireEvent.click(c));
    expect(pick.mock.calls).toEqual([[null], ["2027-02-01"], [null]]);
  });
  it("shows weekends in Explore", () => {
    render(<PriceStrip prices={[{ date: "2027-02-05", price: 42, n: 2 }]} by="week" selected={null} onSelect={() => {}} />);
    expect(flat(screen.getAllByRole("button", { pressed: false })[0].getAttribute("aria-label"))).toBe("5–7 Feb, from 42 €, 2 trips");
  });
  it("paints the cheapest days of the calendar green", () => {
    const pick = vi.fn();
    render(<Heatmap from="2027-02-01" prices={prices} selected="2027-02-02" onSelect={pick} />);
    const days = screen.getAllByRole("button", { name: /from/ });
    expect(days.map((d) => d.className.includes("text-good"))).toEqual([true, false, false, false, false, false]);
    expect(days[1].getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(days[0]);
    expect(pick).toHaveBeenCalledWith("2027-02-01");
  });
  it("has two tabs, icons for the rest, settings only for the owner", () => {
    const { rerender } = render(<Nav isOwner />);
    const tabs = screen.getByRole("navigation", { name: "Search" }).querySelectorAll("a");
    expect([...tabs].map((t) => [t.textContent, t.getAttribute("aria-current")])).toEqual([["Tunisia", null], ["Explore", "page"]]);
    for (const name of ["Watches", "Health", "Settings"]) expect(screen.getByRole("link", { name })).toBeTruthy();
    rerender(<Nav isOwner={false} />);
    expect(screen.queryByRole("link", { name: "Settings" })).toBeNull();
  });
  it("keeps the two thumbs of a range in order", () => {
    const move = vi.fn();
    render(<RangeSlider label="Time" value={[600, 1200]} max={1440} step={30} format={String} onChange={move} />);
    fireEvent.change(screen.getByRole("slider", { name: "Time, from" }), { target: { value: "1300" } });
    fireEvent.change(screen.getByRole("slider", { name: "Time, to" }), { target: { value: "300" } });
    expect(move.mock.calls).toEqual([[[1200, 1200]], [[600, 600]]]);
  });
  it("closes a sheet with its button", () => {
    const close = vi.fn();
    render(<Sheet title="Filters" open onClose={close}>x</Sheet>);
    fireEvent.click(screen.getByLabelText("Close"));
    expect(close).toHaveBeenCalledOnce();
  });
  it("refreshes from the small icon", async () => {
    render(<PricesAsOf text="15:08" />);
    const button = screen.getByRole("button", { name: "Prices as of 15:08. Refresh now" });
    expect(button.textContent).toBe("Prices as of 15:08");
    fireEvent.click(button);
    expect((await screen.findByRole("status")).textContent).toBe("Started.");
  });
});

describe("search page", () => {
  const data = (mode: "tunisia" | "explore"): SearchData => ({
    mode, watches: [{ id: 2, name: "W" }], lastRun: null, today: "2027-01-01", now: 1e12, airports: AIRPORTS,
    watch: { id: 2, name: "W", origins: ["FKB"], dests: mode === "tunisia" ? ["STN", "BCN"] : null, nights_min: 1, nights_max: 4, max_price_eur: 120, max_vacation_days: null },
    fares: { 1: fare({}), 2: back, 3: fare({ id: 3, dest: "BCN", carrier: "VY", minutes: 40 }), 4: fare({ id: 4, origin: "BCN", dest: "FKB", carrier: "VY", dep_date: "2027-02-14", minutes: 40 }) },
    trips: [trip({ total: 42 }), trip({ trip_key: "b", total: 60, dest_in: "BCN", dest_out: "BCN", out_date: "2027-02-12", ret_date: "2027-02-14", out_ids: [3], ret_ids: [4] }), trip({ trip_key: "dear", total: 300 })],
  });
  const open = (mode: "tunisia" | "explore", search: Record<string, string> = {}) => {
    address.params = new URLSearchParams(search);
    window.history.replaceState(null, "", `/${mode}`);
    vi.stubGlobal("matchMedia", () => ({ matches: false, addEventListener: () => {}, removeEventListener: () => {} }));
    vi.stubGlobal("fetch", async () => ({ ok: false }));
    Element.prototype.scrollIntoView = () => {};
    return render(<SearchView data={data(mode)} search={search} />);
  };
  const cards = () => screen.queryAllByRole("article").map((c) => flat(c.getAttribute("aria-label")));

  it("sorts with the tabs, each showing its top price", () => {
    open("tunisia");
    expect(cards()).toEqual(["FKB to London, 42 €", "FKB to Barcelona, 60 €"]);
    const tabs = screen.getByRole("group", { name: "Sort by" }).querySelectorAll("button");
    expect([...tabs].map((t) => flat(t.textContent))).toEqual(["Cheapest42 €3 h 10 min", "Best42 €3 h 10 min", "Fastest60 €1 h 20 min"]);
    fireEvent.click(tabs[2]);
    expect(cards()[0]).toBe("FKB to Barcelona, 60 €");
  });
  it("filters at once: airline, price, then clear", () => {
    open("tunisia");
    fireEvent.click(screen.getByRole("checkbox", { name: /Vueling/ }));
    expect(cards()).toEqual(["FKB to Barcelona, 60 €"]);
    fireEvent.click(screen.getByRole("button", { name: "Clear all" }));
    expect(cards()).toHaveLength(2);
    fireEvent.change(screen.getByRole("slider", { name: "Max price" }), { target: { value: "50" } });
    expect(cards()).toEqual(["FKB to London, 42 €"]);
  });
  it("shows Everywhere first in Explore; a card opens its trips", () => {
    open("explore");
    expect(cards()).toEqual([]);
    fireEvent.click(screen.getByRole("button", { name: /^Barcelona/ }));
    expect(cards()).toEqual(["FKB to Barcelona, 60 €"]);
    fireEvent.click(screen.getByRole("button", { name: "Everywhere" }));
    expect(cards()).toEqual([]);
  });
  it("follows the address when a tab or Back changes it", () => {
    const { rerender } = open("explore", { view: "trips" });
    expect(cards()).toHaveLength(2);
    address.params = new URLSearchParams();
    rerender(<SearchView data={data("explore")} search={{}} />);
    expect(cards()).toEqual([]);
    expect(screen.getByRole("button", { name: /^Barcelona/ })).toBeTruthy();
  });
  it("has a way out of no results", () => {
    open("tunisia", { max: "10" });
    expect(screen.getByText("No trips match")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Show any price" }));
    expect(cards()).toHaveLength(3);
  });
});
