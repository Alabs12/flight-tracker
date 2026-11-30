import Link from "next/link";
import { Heatmap } from "@/components/heatmap";
import { FilterForm, PriceLimit } from "@/components/filter-form";
import { Chips, Empty, NumberField, WatchPicker } from "@/components/filter-parts";
import { TripList } from "@/components/trip-list";
import { monthGrids, todayBerlin } from "@/lib/dates";
import { withParams, type Search } from "@/lib/filters";
import { ago, day } from "@/lib/format";
import { loadMode } from "@/lib/load-mode";
import { getHeatmap } from "@/lib/queries";

export const metadata = { title: "Tunisia" };

export default async function TunisiaPage({ searchParams }: { searchParams: Promise<Search> }) {
  const search = await searchParams;
  const { filters: f, watches, watch, trips, total, fares, airports, lastRun, more } = await loadMode("tunisia", search);
  if (!watch)
    return (
      <Empty title="No active Tunisia watch">
        Create one on the <Link className="underline" href="/watches/new?mode=tunisia">watches page</Link>.
      </Empty>
    );
  const cells = await getHeatmap(watch.id, f);
  const hrefs = Object.fromEntries(cells.map((c) => [c.date, withParams(search, { date: c.date === f.date ? null : c.date, more: null })]));
  return (
    <div className="space-y-4">
      <h1 className="sr-only">Tunisia</h1>
      <FilterForm key={watch.id} action="/tunisia" keep={f.date ? { date: f.date } : {}}>
        <div className="grid gap-4 md:grid-cols-2">
          <Chips legend="From / back to" name="origin" options={watch.origins.map((o) => ({ value: o, label: `${o} ${airports[o]?.city ?? ""}` }))} selected={f.origins} />
          <Chips legend="Tunisian airport" name="dest" options={(watch.dests ?? []).map((d) => ({ value: d, label: `${d} ${airports[d]?.city ?? ""}` }))} selected={f.dests} />
        </div>
        <div className="grid grid-cols-2 gap-4 md:grid-cols-5">
          <NumberField label="Nights from" name="nmin" value={f.nightsMin} placeholder={String(watch.nights_min)} />
          <NumberField label="Nights to" name="nmax" value={f.nightsMax} placeholder={String(watch.nights_max)} />
          <NumberField label="Max vacation days" name="vac" value={f.maxVacation} placeholder="any" step={0.5} />
          <div className="col-span-2">
            <span className="label">Max price</span>
            <PriceLimit name="max" value={f.maxPrice} max={400} fallback={watch.max_price_eur} />
          </div>
          <WatchPicker watches={watches} current={watch.id} />
        </div>
      </FilterForm>

      <Heatmap months={monthGrids(todayBerlin(), 14)} cells={cells} selected={f.date} hrefs={hrefs} />

      <ResultHeader total={total} date={f.date} clear={withParams(search, { date: null })} lastRun={lastRun?.finished_at ?? null} />
      {trips.length ? (
        <TripList trips={trips} fares={fares} airports={airports} />
      ) : (
        <Empty title="No trips match">
          {cells.length ? "Loosen the filters, for example a higher max price." : "No prices stored yet. They appear after the first fetch runs (see Health)."}
        </Empty>
      )}
      {trips.length < total && more < 10 && <Link className="btn w-full" scroll={false} href={withParams(search, { more: String(more + 1) })}>Show more</Link>}
    </div>
  );
}

function ResultHeader({ total, date, clear, lastRun }: { total: number; date: string | null; clear: string; lastRun: Date | null }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 text-sm text-muted">
      <span>
        {total} trip{total === 1 ? "" : "s"}, cheapest first
        {date && <> · leaving {day(date)} <Link className="underline" scroll={false} href={clear}>show all days</Link></>}
      </span>
      <span>{lastRun ? `Prices checked ${ago(lastRun)}` : "No run yet"}</span>
    </div>
  );
}
