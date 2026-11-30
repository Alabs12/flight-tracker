import Link from "next/link";
import { FilterForm, PriceLimit } from "@/components/filter-form";
import { Chips, NumberField, SelectField, SwitchField, WatchPicker } from "@/components/filter-parts";
import { Empty, Section } from "@/components/hero";
import { MapPanel } from "@/components/map-panel";
import { Narrowed, TripHero } from "@/components/results";
import { TripList } from "@/components/trip-list";
import { addDays, weekendOf } from "@/lib/dates";
import { filterSummary, withParams, type Search } from "@/lib/filters";
import { day } from "@/lib/format";
import { loadMode, tripId } from "@/lib/load-mode";
import { getTripOptions } from "@/lib/queries";
import type { Trip } from "@/lib/types";

export const metadata = { title: "Explore" };

export default async function ExplorePage({ searchParams }: { searchParams: Promise<Search> }) {
  const search = await searchParams;
  const { filters: f, watches, watch, trips, total, best, fares, points, airports, lastRun, more, map } = await loadMode("explore", search);
  if (!watch)
    return (
      <Empty title="No active Explore watch">
        Create one on the <Link className="underline" href="/watches/new?mode=explore">watches page</Link>.
      </Empty>
    );
  const options = await getTripOptions(watch.id);
  const keep = { ...(f.view === "map" && { view: "map" }), ...(f.place && { place: f.place }) };
  const list = (rows: Trip[]) => <TripList trips={rows} fares={fares} points={points} airports={airports} now={nowMs()} />;
  return (
    <>
      <h1 className="sr-only">Explore</h1>
      <TripHero trip={best} points={best ? (points[tripId(best)] ?? []) : []} total={total} lastRun={lastRun?.finished_at ?? null} airports={airports} />

      <FilterForm key={watch.id} action="/explore" keep={keep} summary={filterSummary(f, watch)}>
        <PriceLimit name="max" value={f.maxPrice} max={300} fallback={watch.max_price_eur} />
        <Chips legend="From and back to" name="origin" options={watch.origins.map((o) => ({ value: o, label: `${o} ${airports[o]?.city ?? ""}` }))} selected={f.origins} />
        <Chips legend="Pattern" name="pattern" options={options.patterns.map((p) => ({ value: p, label: p }))} selected={f.patterns} />
        <NumberField label="Max vacation days" name="vac" value={f.maxVacation} placeholder={watch.max_vacation_days === null ? "any" : String(watch.max_vacation_days)} step={0.5} />
        <SelectField label="Country" name="country" value={f.countries[0] ?? ""} options={[{ value: "", label: "Anywhere" }, ...options.countries.map((c) => ({ value: c.code, label: c.name }))]} />
        <SelectField label="Flights" name="stops" value={f.stops} options={[{ value: "any", label: "With stops" }, { value: "direct", label: "Direct only" }]} />
        <SwitchField label="Group by weekend" name="group" value="1" checked={f.group} />
        <WatchPicker watches={watches} current={watch.id} />
      </FilterForm>

      <MapPanel
        data={map}
        toggleHref={withParams(search, { view: map ? null : "map", ...(map ? { place: null } : {}) })}
        clearHref={withParams(search, { place: null, more: null })}
        placeHref={withParams(search, { place: "__", more: null })}
      />

      {trips.length > 0 && f.group ? (
        byWeekend(trips).map(([friday, rows]) => <Section key={friday} title={`${day(friday)} – ${day(addDays(friday, 2))}`}>{list(rows)}</Section>)
      ) : (
        <Section title="Trips" action={<Narrowed search={search} date={f.date} place={f.place} airports={airports} />}>
          {trips.length > 0 ? (
            list(trips)
          ) : (
            <Empty title="No trips match">{options.patterns.length ? "Loosen the filters, for example a higher max price." : "No prices stored yet. They appear after the first fetch runs (see Health)."}</Empty>
          )}
        </Section>
      )}
      {trips.length < total && more < 10 && <Link className="btn mt-4 w-full" scroll={false} href={withParams(search, { more: String(more + 1) })}>Show more</Link>}
    </>
  );
}

const nowMs = () => new Date().getTime();

/** Weekends in calendar order; inside each one still cheapest first. */
function byWeekend(trips: Trip[]): [string, Trip[]][] {
  const groups = new Map<string, Trip[]>();
  for (const t of trips) {
    const key = weekendOf(t.out_date);
    groups.set(key, [...(groups.get(key) ?? []), t]);
  }
  return [...groups].sort(([a], [b]) => a.localeCompare(b));
}
