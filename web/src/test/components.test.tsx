// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({ usePathname: () => "/explore", useRouter: () => ({ replace: () => {} }) }));
vi.mock("@/lib/actions", () => ({ logout: () => {}, refreshNow: async () => ({ ok: true, message: "Started." }) }));

import { Heatmap } from "@/components/heatmap";
import { Hero } from "@/components/hero";
import { Nav } from "@/components/nav";
import { PriceChart } from "@/components/price-chart";
import { PricePill } from "@/components/price-pill";
import { PricesAsOf } from "@/components/refresh-button";
import { ThemeToggle } from "@/components/theme-toggle";
import { TripRow } from "@/components/trip-row";
import { monthGrids } from "@/lib/dates";
import type { Cluster } from "@/lib/trip-map";
import type { Fare, Trip } from "@/lib/types";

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

const fare = (over: Partial<Fare>): Fare => ({
  id: 1, origin: "FKB", dest: "STN", dep_date: "2027-02-05", dep_time: "19:00:00", dep_not_before: null, arr_date: "2027-02-05", arr_time: "19:35:00", arr_estimated: false,
  carrier: "FR", flight_no: "FR8093", stops: 0, via: [], separate_tickets: false, price: 21.99, bag_label: "personal item only", source: "ryanair",
  sources: [{ source: "ryanair", price: 21.99 }], booking_url: "https://example.org/out", last_seen: new Date(), ...over,
});
const trip = (over: Partial<Trip> = {}): Trip => ({
  watch_id: 2, trip_key: "k", vacation_days: 0, vacation_estimated: false, origin: "FKB", dest_in: "STN", dest_out: "STN", return_to: "FKB", out_date: "2027-02-05", ret_date: "2027-02-07",
  nights: 2, pattern: "Fri→Sun", total: 1041.98, max_allowed: 120, open_jaw: false, self_transfer: false, stops: 0, out_ids: [1], ret_ids: [2], warnings: [], ...over,
});
const back = fare({ id: 2, origin: "STN", dest: "FKB", dep_date: "2027-02-07", price: 19.99, booking_url: "https://example.org/back" });
const row = (t: Trip, points: { t: number; price: number }[] = [], out = [fare({})]) =>
  render(<TripRow trip={t} out={out} ret={[back]} points={points} cities={{ STN: { city: "London", country: "United Kingdom" } }} now={1e12} />);

describe("trip row", () => {
  it("shows route, details and the German price", () => {
    const { container } = row(trip());
    const text = flat(container.querySelector("summary")!.textContent);
    expect(text).toContain("FKB → London");
    expect(text).toContain("1.041,98 €");
    expect(text).toContain("Ryanair ·");
    expect(text).toContain("personal item only");
    expect(text).not.toContain("under max");
  });
  it("is green when cheaper, red when dearer, quiet without a change", () => {
    const tone = (total: number, before: number) => {
      const { container, unmount } = row(trip({ total }), [{ t: 1, price: before }, { t: 2, price: total }]);
      const el = [...container.querySelectorAll("summary span")].find((x) => /^[−+]/.test(x.textContent ?? ""));
      const out = el ? [flat(el.textContent), el.className.includes("text-good"), el.className.includes("text-bad")] : null;
      unmount();
      return out;
    };
    expect(tone(74, 86)).toEqual(["−12 € · −14 %", true, false]);
    expect(tone(90, 80)).toEqual(["+10 € · +13 %", false, true]);
    const { container } = row(trip({ total: 80 }), [{ t: 1, price: 80 }]);
    expect(container.querySelector("summary .text-good")!.textContent).toBe("under max");
  });
  it("has booking links for both directions and a link to the history", () => {
    row(trip());
    const hrefs = [...document.querySelectorAll("a")].map((a) => a.getAttribute("href"));
    expect(hrefs).toEqual(["https://example.org/out", "https://example.org/back", "/trip?watch=2&key=k"]);
  });
  it("marks self-transfer as a pill and warns with a thin note", () => {
    const { container } = row(trip({ self_transfer: true, stops: 1, warnings: ["Separate tickets."] }), [], [fare({}), fare({ id: 3, origin: "STN", dest: "DUB" })]);
    expect([...container.querySelectorAll(".tag")].map((t) => t.textContent)).toContain("self-transfer");
    expect([...container.querySelectorAll(".note")].map((n) => n.textContent)).toEqual(["Separate tickets.", "Change here: new ticket, collect bags, check in again."]);
  });
  it("loads the chart only when opened", () => {
    const { container } = row(trip(), [{ t: 1, price: 90 }]);
    expect(container.querySelector("figure")).toBeNull();
    const details = container.querySelector("details")!;
    details.open = true;
    fireEvent(details, new Event("toggle"));
    expect(container.querySelector("figure")).not.toBeNull();
  });
});

describe("chart, calendar, hero, navigation", () => {
  it("colours the line by direction and has no axes", () => {
    const stroke = (a: number, b: number) => {
      const { container, unmount } = render(<PriceChart title="x" points={[{ t: 1, price: a }, { t: 2, price: b }]} now={10} />);
      const value = container.querySelector("path[stroke]")!.getAttribute("stroke");
      expect(container.querySelectorAll("svg text, svg line")).toHaveLength(0);
      unmount();
      return value;
    };
    expect([stroke(90, 80), stroke(80, 90), stroke(80, 80)]).toEqual(["var(--good)", "var(--bad)", "var(--ink)"]);
  });
  it("survives an empty or single history", () => {
    render(<PriceChart title="x" points={[]} now={10} />);
    expect(screen.getByText("No price history yet.")).toBeTruthy();
    render(<PriceChart title="x" points={[{ t: 5, price: 50 }]} now={4} />);
    expect(screen.getByRole("img").querySelector("path")!.getAttribute("d")).not.toContain("NaN");
  });
  it("paints the cheapest days green and the rest grey", () => {
    const cells = [40, 50, 60, 70, 80, 90].map((price, i) => ({ date: `2027-02-0${i + 1}`, price, n: 1 }));
    render(<Heatmap months={monthGrids("2027-02-01", 1)} cells={cells} selected="2027-02-02" hrefs={Object.fromEntries(cells.map((c) => [c.date, `?date=${c.date}`]))} />);
    const links = screen.getAllByRole("link");
    expect(links.map((l) => l.className.includes("text-good"))).toEqual([true, false, false, false, false, false]);
    expect(links[1].getAttribute("aria-current")).toBe("date");
    expect(flat(links[0].getAttribute("aria-label"))).toContain("from 40 €");
  });
  it("puts the number first", () => {
    const { container } = render(<Hero label="Cheapest trip" value="41,98 €" change={{ text: "−2 €", tone: "good" }} stats={[{ label: "Trips", value: "93" }, { label: "Max price", value: "120 €", tone: "good" }]} />);
    expect(container.textContent).toBe("Cheapest trip41,98 €−2 €Trips93Max price120 €");
  });
  it("has four tabs, the active one marked, settings only for the owner", () => {
    const { rerender } = render(<Nav isOwner theme="dark" />);
    const tabs = screen.getByRole("navigation", { name: "Pages" }).querySelectorAll("a");
    expect([...tabs].map((t) => t.textContent)).toEqual(["Tunisia", "Explore", "Watches", "Health"]);
    expect([...tabs].map((t) => t.getAttribute("aria-current"))).toEqual([null, "page", null, null]);
    expect(screen.getByRole("link", { name: "Settings" })).toBeTruthy();
    rerender(<Nav isOwner={false} theme="dark" />);
    expect(screen.queryByRole("link", { name: "Settings" })).toBeNull();
    expect(screen.getByRole("button", { name: "Log out" })).toBeTruthy();
  });
  it("switches the theme and remembers it", () => {
    render(<ThemeToggle initial="dark" />);
    fireEvent.click(screen.getByRole("button", { name: "Switch to light mode" }));
    expect(document.documentElement.dataset.theme).toBe("light");
    expect(document.cookie).toContain("theme=light");
    fireEvent.click(screen.getByRole("button", { name: "Switch to dark mode" }));
    expect(document.cookie).toContain("theme=dark");
  });
  it("refreshes from the small icon", async () => {
    render(<PricesAsOf text="15:08" />);
    const button = screen.getByRole("button", { name: "Prices as of 15:08. Refresh now" });
    expect(button.textContent).toBe("Prices as of 15:08");
    fireEvent.click(button);
    expect((await screen.findByRole("status")).textContent).toBe("Started.");
  });
});
