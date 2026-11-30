import Link from "next/link";
import { DestinationMap } from "@/components/destination-map";
import { FilterForm, PriceLimit } from "@/components/filter-form";
import { Chips, Empty, NumberField, WatchPicker } from "@/components/filter-parts";
import { TripList } from "@/components/trip-list";
import { addDays, weekendOf } from "@/lib/dates";
import { withParams, type Search } from "@/lib/filters";
import { ago, day } from "@/lib/format";
import { loadMode } from "@/lib/load-mode";
import { mapShapes, project } from "@/lib/map";
import { getDestinations, getTripOptions } from "@/lib/queries";
import type { Trip } from "@/lib/types";

export const metadata = { title: "Explore" };

export default async function ExplorePage({ searchParams }: { searchParams: Promise<Search> }) {
  const search = await searchParams;
  const { filters: f, watches, watch, trips, total, fares, airports, lastRun, more } = await loadMode("explore", search);
  if (!watch)
    return (
      <Empty title="No active Explore watch">
        Create one on the <Link className="underline" href="/watches/new?mode=explore">watches page</Link>.
      </Empty>
    );
  const [options, places] = await Promise.all([getTripOptions(watch.id), f.view === "map" ? getDestinations(watch.id, f) : []]);
  const keep: Record<string, string> = {};
  if (f.view === "map") keep.view = "map";
  return (
    <div className="space-y-4">
      <h1 className="sr-only">Explore</h1>
      <FilterForm key={watch.id} action="/explore" keep={keep}>
        <div className="grid gap-4 md:grid-cols-2">
          <Chips legend="From / back to" name="origin" options={watch.origins.map((o) => ({ value: o, label: `${o} ${airports[o]?.city ?? ""}` }))} selected={f.origins} />
          <Chips legend="Pattern" name="pattern" options={options.patterns.map((p) => ({ value: p, label: p }))} selected={f.patterns} />
        </div>
        <div className="grid grid-cols-2 gap-4 md:grid-cols-5">
          <div className="col-span-2">
            <span className="label">Max price per trip</span>
            <PriceLimit name="max" value={f.maxPrice} max={300} fallback={watch.max_price_eur} />
          </div>
          <NumberField label="Max vacation days" name="vac" value={f.maxVacation} placeholder={watch.max_vacation_days === null ? "any" : String(watch.max_vacation_days)} step={0.5} />
          <div>
            <label className="label" htmlFor="f-country">Country</label>
            <select id="f-country" name="country" className="field" defaultValue={f.countries[0] ?? ""}>
              <option value="">Anywhere</option>
              {options.countries.map((c) => <option key={c.code} value={c.code}>{c.name}</option>)}
            </select>
          </div>
          <div>
            <label className="label" htmlFor="f-stops">Flights</label>
            <select id="f-stops" name="stops" className="field" defaultValue={f.stops}>
              <option value="any">With stops</option>
              <option value="direct">Direct only</option>
            </select>
          </div>
          <WatchPicker watches={watches} current={watch.id} />
        </div>
        <label className="chip"><input type="checkbox" name="group" value="1" defaultChecked={f.group} />Group by weekend</label>
      </FilterForm>

      <div className="flex flex-wrap items-center justify-between gap-2 text-sm text-muted">
        <span>
          {total} trip{total === 1 ? "" : "s"}, cheapest first
          {f.dests.length > 0 && <> · to {f.dests.map((d) => airports[d]?.city ?? d).join(", ")} <Link className="underline" scroll={false} href={withParams(search, { dest: null })}>show all</Link></>}
        </span>
        <span className="flex items-center gap-3">
          {lastRun?.finished_at ? `Prices checked ${ago(lastRun.finished_at)}` : "No run yet"}
          <Link className="btn !min-h-9" scroll={false} href={withParams(search, { view: f.view === "map" ? null : "map" })}>{f.view === "map" ? "Hide map" : "Map"}</Link>
        </span>
      </div>

      {f.view === "map" && places.length > 0 && (
        <DestinationMap
          shapes={mapShapes()}
          home={watch.origins.flatMap((o) => (airports[o] ? [{ code: o, at: project(airports[o].lon, airports[o].lat) }] : []))}
          places={places.flatMap((p) => {
            const a = airports[p.dest];
            return a ? [{ code: p.dest, city: a.city, price: p.price, n: p.n, at: project(a.lon, a.lat), href: withParams(search, { dest: p.dest, view: null, more: null }) }] : [];
          })}
        />
      )}

      {trips.length === 0 ? (
        <Empty title="No trips match">{options.patterns.length ? "Loosen the filters, for example a higher max price." : "No prices stored yet. They appear after the first fetch runs (see Health)."}</Empty>
      ) : f.group ? (
        byWeekend(trips).map(([friday, rows]) => (
          <section key={friday}>
            <h2 className="mb-2 mt-4 font-semibold">Weekend {day(friday)} – {day(addDays(friday, 2))}</h2>
            <TripList trips={rows} fares={fares} airports={airports} />
          </section>
        ))
      ) : (
        <TripList trips={trips} fares={fares} airports={airports} />
      )}
      {trips.length < total && more < 10 && <Link className="btn w-full" scroll={false} href={withParams(search, { more: String(more + 1) })}>Show more</Link>}
    </div>
  );
}

/** Weekends in calendar order; inside each one still cheapest first. */
function byWeekend(trips: Trip[]): [string, Trip[]][] {
  const groups = new Map<string, Trip[]>();
  for (const t of trips) {
    const key = weekendOf(t.out_date);
    groups.set(key, [...(groups.get(key) ?? []), t]);
  }
  return [...groups].sort(([a], [b]) => a.localeCompare(b));
}
