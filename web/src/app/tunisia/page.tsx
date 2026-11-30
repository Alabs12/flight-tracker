import Link from "next/link";
import { FilterForm, PriceLimit } from "@/components/filter-form";
import { Chips, NumberField, WatchPicker } from "@/components/filter-parts";
import { Heatmap } from "@/components/heatmap";
import { Empty, Section } from "@/components/hero";
import { MapPanel } from "@/components/map-panel";
import { Narrowed, TripHero } from "@/components/results";
import { TripList } from "@/components/trip-list";
import { monthGrids, todayBerlin } from "@/lib/dates";
import { filterSummary, withParams, type Search } from "@/lib/filters";
import { loadMode, tripId } from "@/lib/load-mode";
import { getHeatmap } from "@/lib/queries";

export const metadata = { title: "Tunisia" };

export default async function TunisiaPage({ searchParams }: { searchParams: Promise<Search> }) {
  const search = await searchParams;
  const { filters: f, watches, watch, trips, total, best, fares, points, airports, lastRun, more, map } = await loadMode("tunisia", search);
  if (!watch)
    return (
      <Empty title="No active Tunisia watch">
        Create one on the <Link className="underline" href="/watches/new?mode=tunisia">watches page</Link>.
      </Empty>
    );
  const cells = await getHeatmap(watch.id, f);
  const hrefs = Object.fromEntries(cells.map((c) => [c.date, withParams(search, { date: c.date === f.date ? null : c.date, more: null })]));
  const keep = { ...(f.date && { date: f.date }), ...(f.place && { place: f.place }), ...(f.view === "map" && { view: "map" }) };
  return (
    <>
      <h1 className="sr-only">Tunisia</h1>
      <TripHero trip={best} points={best ? (points[tripId(best)] ?? []) : []} total={total} lastRun={lastRun?.finished_at ?? null} airports={airports} />

      <FilterForm key={watch.id} action="/tunisia" keep={keep} summary={filterSummary(f, watch)}>
        <PriceLimit name="max" value={f.maxPrice} max={400} fallback={watch.max_price_eur} />
        <Chips legend="From and back to" name="origin" options={watch.origins.map((o) => ({ value: o, label: `${o} ${airports[o]?.city ?? ""}` }))} selected={f.origins} />
        <Chips legend="Tunisian airport" name="dest" options={(watch.dests ?? []).map((d) => ({ value: d, label: `${d} ${airports[d]?.city ?? ""}` }))} selected={f.dests} />
        <NumberField label="Nights from" name="nmin" value={f.nightsMin} placeholder={String(watch.nights_min)} />
        <NumberField label="Nights to" name="nmax" value={f.nightsMax} placeholder={String(watch.nights_max)} />
        <NumberField label="Max vacation days" name="vac" value={f.maxVacation} placeholder="any" step={0.5} />
        <WatchPicker watches={watches} current={watch.id} />
      </FilterForm>

      <MapPanel
        data={map}
        toggleHref={withParams(search, { view: map ? null : "map", ...(map ? { place: null } : {}) })}
        clearHref={withParams(search, { place: null, more: null })}
        placeHref={withParams(search, { place: "__", more: null })}
      />

      <Heatmap months={monthGrids(todayBerlin(), 14)} cells={cells} selected={f.date} hrefs={hrefs} />

      <Section title="Trips" action={<Narrowed search={search} date={f.date} place={f.place} airports={airports} />}>
        {trips.length ? (
          <TripList trips={trips} fares={fares} points={points} airports={airports} now={nowMs()} />
        ) : (
          <Empty title="No trips under your limit">
            {best ? "Raise the max price in the filters, or tap a day in the calendar." : cells.length ? "Loosen the filters." : "No prices stored yet. They appear after the first fetch runs (see Health)."}
          </Empty>
        )}
        {trips.length < total && more < 10 && <Link className="btn mt-4 w-full" scroll={false} href={withParams(search, { more: String(more + 1) })}>Show more</Link>}
      </Section>
    </>
  );
}

const nowMs = () => new Date().getTime();
