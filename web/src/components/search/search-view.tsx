"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { useCallback, useDeferredValue, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { addDays } from "@/lib/dates";
import { CLEARED, filterQuery, parseFilters, sidebarCount, type Filters, type Search, type TripLength } from "@/lib/filters";
import { asOf, count, dayRange } from "@/lib/format";
import { mapData } from "@/lib/map-data";
import { applyFilters, buildRows, byWeekend, datePrices, destinations, facets, hideVisited, sortRows, sortTops, type Row } from "@/lib/search";
import { Calendar, FilterIcon, Grid, Left, ListIcon, MapIcon, SearchIcon } from "../icons";
import { Empty } from "../page-parts";
import { PricesAsOf } from "../refresh-button";
import { Sheet } from "../ui";
import { limitOf, type SearchData, type Set as SetFilters } from "./common";
import { DestinationGrid } from "./destination-grid";
import { FilterPanel } from "./filter-panel";
import { Heatmap } from "./heatmap";
import { MapPanel } from "./map-panel";
import { PriceStrip } from "./price-strip";
import { ActiveChips, SearchBar } from "./search-bar";
import { SortTabs } from "./sort-tabs";
import { TripCard } from "./trip-card";
import { useHistory } from "./use-history";

const PAGE = 20;
const PLACES = 24;
const WIDE = "(min-width: 1024px)";

const onWide = (change: () => void) => {
  const query = matchMedia(WIDE);
  query.addEventListener("change", change);
  return () => query.removeEventListener("change", change);
};
/** Decides only where nothing else can: whether the map is worth its download by default. */
const useWide = () => useSyncExternalStore(onWide, () => matchMedia(WIDE).matches, () => false);

const readSearch = (query: string): Search => {
  const found: Record<string, string[]> = {};
  for (const [key, value] of new URLSearchParams(query)) (found[key] ??= []).push(value);
  return found;
};

/** The search page. Every stored trip of the watch is here already: filters, sorting and prices per date need no request. */
export function SearchView({ data, search }: { data: SearchData; search: Search }) {
  const router = useRouter();
  const [f, setF] = useState<Filters>(() => parseFilters(search));
  const [shown, setShown] = useState(PAGE);
  const [placesShown, setPlacesShown] = useState(PLACES);
  const [sheet, setSheet] = useState(false);
  const results = useRef<HTMLDivElement>(null);
  const wide = useWide();
  const explore = data.mode !== "tunisia";
  const world = data.mode === "world";
  const path = explore ? "/explore" : "/tunisia";

  // --- the address follows the filters; a place or view is a step the Back button undoes
  const address = useSearchParams().toString();
  const step = useRef(false);
  const unwritten = useRef(false);
  const latest = useRef(f);
  const set: SetFilters = useCallback((changes) => {
    if ("place" in changes || "view" in changes) step.current = true;
    unwritten.current = true;
    setShown(PAGE);
    setF((old) => ({ ...old, ...changes }));
  }, []);
  useEffect(() => {
    latest.current = f;
    const write = () => {
      const query = filterQuery(f);
      unwritten.current = false;
      if (window.location.pathname !== path || query === window.location.search) return;
      if (step.current) window.history.pushState(null, "", path + query);
      else window.history.replaceState(null, "", path + query);
      step.current = false;
    };
    if (!unwritten.current) return;
    const timer = setTimeout(write, step.current ? 0 : 300);
    return () => clearTimeout(timer);
  }, [f, path]);
  // Back, forward and the tabs change the address without us.
  useEffect(() => {
    if (unwritten.current) return;
    const asked = parseFilters(readSearch(address));
    if (filterQuery(asked) !== filterQuery(latest.current)) {
      setF(asked);
      setShown(PAGE);
    }
  }, [address]);

  // --- results
  const visitedSet = useMemo(() => new Set(data.visited), [data.visited]);
  const seen = useCallback((code: string) => explore && visitedSet.has(data.airports[code]?.metro ?? ""), [explore, visitedSet, data.airports]);
  const now = useDeferredValue(f); // sliders stay smooth while the list catches up
  const stored = useMemo(() => buildRows(data.trips, data.fares), [data]);
  const rows = useMemo(() => hideVisited(stored, now, seen), [stored, now, seen]);
  const hiddenVisited = stored.length - rows.length;
  const countryOf = useCallback((code: string) => data.airports[code]?.cc, [data.airports]);
  const countries = useMemo(() => Object.fromEntries(Object.values(data.airports).map((a) => [a.cc, a.country])), [data.airports]);
  const patterns = useMemo(() => [...new Set(rows.map((r) => r.trip.pattern))].filter(Boolean).sort(), [rows]);
  const found = useMemo(() => applyFilters(rows, now, countryOf), [rows, now, countryOf]);
  const sorted = useMemo(() => sortRows(found, now.sort), [found, now.sort]);
  const tops = useMemo(() => sortTops(found), [found]);
  const choice = useMemo(() => facets(rows, now, countryOf), [rows, now, countryOf]);
  const by = explore ? "week" : "day";
  const strip = useMemo(() => datePrices(rows, now, countryOf, by), [rows, now, countryOf, by]);
  const days = useMemo(() => (now.calendar ? datePrices(rows, now, countryOf, "day") : []), [rows, now, countryOf]);
  const places = useMemo(() => destinations(rows, now, countryOf), [rows, now, countryOf]);
  // The "To" list offers visited places as well: choosing one shows it.
  const all = useMemo(() => destinations(stored, { ...parseFilters({}), trip: world ? "world" : "weekend", maxPrice: null }, countryOf), [stored, world, countryOf]);
  const everywhere = explore && f.view === "everywhere" && !f.place;
  const mapOn = f.map ?? (everywhere && wide);
  const map = useMemo(() => (mapOn ? mapData(data.watch.origins, places, sorted.slice(0, 100), data.fares, data.airports, now.place, world, seen) : null), [mapOn, data, places, sorted, now.place, world, seen]);
  const ceiling = Math.max(100, Math.ceil(choice.priceMax / 10) * 10);

  const visible = everywhere ? [] : sorted.slice(0, shown);
  const historyOf = useHistory(visible.flatMap((r) => [...r.trip.out_ids, ...r.trip.ret_ids]));
  const clear = () => set(CLEARED);
  const active = sidebarCount(f);
  const total = everywhere ? places.length : found.length;
  const unit = everywhere ? (total === 1 ? "destination" : "destinations") : total === 1 ? "trip" : "trips";
  const jump = () => results.current?.scrollIntoView({ behavior: "smooth", block: "start" });

  const panel = <FilterPanel f={f} facets={choice} mode={data.mode} limit={limitOf(data)} ceiling={ceiling} countryName={(cc) => countries[cc] ?? cc} set={set} />;
  const card = (r: Row) => <li key={r.id}><TripCard row={r} watchId={data.watch.id} airports={data.airports} now={data.now} historyOf={historyOf} visited={seen(r.trip.dest_in)} /></li>;

  return (
    <div className="pb-16 pt-4 min-[1024px]:pt-6">
      <h1 className="sr-only">{explore ? "Explore" : "Tunisia"} flights</h1>
      {explore && <TripLengthSwitch value={world ? "world" : "weekend"} onChange={(t) => router.push(t === "world" ? "/explore?trip=world" : "/explore")} />}
      <SearchBar f={f} data={data} patterns={patterns} places={all} ceiling={ceiling} set={set} onWatch={(id) => router.push(`${path}?${world ? "trip=world&" : ""}watch=${id}`)} onSearch={jump} />

      <div className="mt-3 space-y-3">
        <PriceStrip prices={strip} by={by} all={world ? "All dates" : undefined} selected={explore ? f.week : f.date} onSelect={(d) => set(explore ? { week: d, date: null } : { date: d, week: null })} />
        {f.calendar && <Heatmap from={data.today} prices={days} selected={f.date} onSelect={(date) => set({ date, week: null })} />}
      </div>

      <div className="mt-5 grid gap-6 min-[1024px]:grid-cols-[16.5rem_minmax(0,1fr)]">
        <aside className="hidden min-[1024px]:block" aria-label="Filters">
          <div className="sticky top-4 max-h-[calc(100dvh-2rem)] overflow-y-auto [scrollbar-width:thin] card px-5">
            {panel}
          </div>
        </aside>

        <div ref={results} className="min-w-0 scroll-mt-4 space-y-3">
          <div className="flex flex-wrap items-center gap-2">
            {explore && (f.place ? (
              <button type="button" className="btn btn-sm !pl-2 max-[559px]:w-full max-[559px]:!justify-start" onClick={() => set({ place: null })}><Left />{f.view === "everywhere" ? "Everywhere" : "All trips"}</button>
            ) : (
              <div role="group" aria-label="View" className="flex rounded-xl border border-line bg-surface p-0.5 max-[559px]:w-full">
                {([["everywhere", "Everywhere", Grid], ["trips", "Trips", ListIcon]] as const).map(([view, label, Icon]) => (
                  <button key={view} type="button" aria-pressed={f.view === view} className={`flex min-h-9 flex-1 items-center justify-center gap-1.5 rounded-[0.625rem] px-3 text-sm font-medium transition-colors ${f.view === view ? "bg-accent text-accent-ink" : "text-muted hover:text-ink"}`} onClick={() => set({ view })}><Icon />{label}</button>
                ))}
              </div>
            ))}
            <button type="button" className="btn btn-sm max-[559px]:flex-1 max-[559px]:!px-2 min-[1024px]:hidden" aria-haspopup="dialog" onClick={() => setSheet(true)}><FilterIcon />Filters{active > 0 && <span className="rounded-full bg-accent px-1.5 text-xs font-bold text-accent-ink">{active}</span>}</button>
            <button type="button" className="btn btn-sm max-[559px]:flex-1 max-[559px]:!px-2" aria-pressed={f.calendar} onClick={() => set({ calendar: !f.calendar })}><Calendar />Calendar</button>
            <button type="button" className="btn btn-sm max-[559px]:flex-1 max-[559px]:!px-2" aria-pressed={mapOn} onClick={() => set({ map: !mapOn })}><MapIcon />Map</button>
            {explore && (data.visited.length > 0 || f.showVisited) && (
              <label className="chip !min-h-10 max-[559px]:w-full max-[559px]:justify-center" title="Places marked under Settings → Visited">
                <input type="checkbox" checked={!f.showVisited} onChange={(e) => set({ showVisited: !e.target.checked })} />Hide visited{!f.showVisited && hiddenVisited > 0 && <span className="text-muted">({count(hiddenVisited)})</span>}
              </label>
            )}
            {explore && !world && !everywhere && (
              <label className="chip !min-h-10 max-[559px]:w-full max-[559px]:justify-center"><input type="checkbox" checked={f.group} onChange={(e) => set({ group: e.target.checked })} />Group by weekend</label>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <p className="text-sm" role="status"><span className="font-semibold">{count(total)}</span> {unit}</p>
            <ActiveChips f={f} data={data} set={set} />
            {filterQuery({ ...f, ...CLEARED }) !== filterQuery(f) && <button type="button" className="link !min-h-9" onClick={clear}>Clear all</button>}
            <span className="ml-auto"><PricesAsOf text={data.lastRun ? asOf(data.lastRun, new Date(data.now)) : null} /></span>
          </div>

          {map && <MapPanel data={map} onSelect={(place) => set({ place })} />}

          {total === 0 ? (
            <NoResults stored={stored.length} dear={applyFilters(rows, f, countryOf, ["price"]).length > 0} clear={clear} raise={() => set({ maxPrice: ceiling })} />
          ) : everywhere ? (
            <>
            <div role="group" aria-label="Sort by" className="flex gap-2">
              {([["deal", "Best deal"], ["cheapest", "Cheapest"]] as const).map(([sort, label]) => <button key={sort} type="button" className="chip !min-h-10" aria-pressed={sort === "deal" ? f.sort === "deal" : f.sort !== "deal"} onClick={() => set({ sort })}>{label}</button>)}
            </div>
            <DestinationGrid places={places} airports={data.airports} seen={seen} limit={placesShown} onSelect={(place) => { set({ place }); jump(); }} onMore={() => setPlacesShown(placesShown + PLACES)} />
            </>
          ) : (
            <>
              <SortTabs tops={tops} value={f.sort} onChange={(sort) => set({ sort })} />
              {f.group && explore && !world ? (
                byWeekend(visible).map(([friday, list]) => (
                  <section key={friday} className="pt-3">
                    <h2 className="section-title mb-3">{dayRange(friday, addDays(friday, 2))}</h2>
                    <ul className="space-y-3">{list.map(card)}</ul>
                  </section>
                ))
              ) : (
                <ul className="space-y-3">{visible.map(card)}</ul>
              )}
              {sorted.length > shown && <button type="button" className="btn w-full" onClick={() => setShown(shown + PAGE)}>Show more trips</button>}
            </>
          )}
        </div>
      </div>

      <Sheet
        title="Filters" open={sheet} onClose={() => setSheet(false)}
        footer={<><button type="button" className="btn" onClick={clear}>Clear</button><button type="button" className="btn btn-primary flex-1" onClick={() => setSheet(false)}>Show {count(total)} {unit}</button></>}
      >
        {panel}
      </Sheet>
    </div>
  );
}

/** Two watches behind one page: weekends, or the whole world. */
export function TripLengthSwitch({ value, onChange }: { value: TripLength; onChange: (t: TripLength) => void }) {
  return (
    <div role="group" aria-label="Trip length" className="mb-3 flex w-full rounded-xl border border-line bg-surface p-0.5 min-[560px]:w-fit">
      {([["weekend", "Weekend"], ["world", "World"]] as const).map(([t, label]) => (
        <button key={t} type="button" aria-pressed={value === t} className={`min-h-11 flex-1 rounded-[0.625rem] px-5 text-[0.9375rem] font-medium transition-colors ${value === t ? "bg-accent text-accent-ink" : "text-muted hover:text-ink"}`} onClick={() => value !== t && onChange(t)}>{label}</button>
      ))}
    </div>
  );
}

function NoResults({ stored, dear, clear, raise }: { stored: number; dear: boolean; clear: () => void; raise: () => void }) {
  if (!stored)
    return <Empty title="No prices stored yet" icon={<SearchIcon />}>They appear after the first fetch runs. Health shows when the last one was.</Empty>;
  return (
    <Empty title="No trips match" icon={<SearchIcon />} action={<><button type="button" className="btn btn-primary" onClick={clear}>Clear filters</button>{dear && <button type="button" className="btn" onClick={raise}>Show any price</button>}</>}>
      {dear ? "There are trips above your price limit." : "Loosen a filter, for example times or stops."}
    </Empty>
  );
}
