"use client";

import dynamic from "next/dynamic";
import { useMemo, useState, useTransition } from "react";
import { setVisited, type Result } from "@/lib/actions";
import type { Place } from "@/lib/types";
import { countryAction, placePoints, searchPlaces, visitedList } from "@/lib/visited";
import { CloseSmall, SearchIcon } from "../icons";

const VisitedMap = dynamic(() => import("./visited-map"), { ssr: false, loading: () => <span className="skeleton absolute inset-0 !rounded-none" role="status" aria-label="Loading map" /> });

/** Map, search and list of the places this person has been to. Changes are saved at once. */
export function VisitedView({ places, initial, codes }: { places: Place[]; initial: string[]; codes: Record<number, string> }) {
  const [visited, setLocal] = useState<ReadonlySet<string>>(() => new Set(initial));
  const [status, setStatus] = useState<Result>(null);
  const [failed, setFailed] = useState(false);
  const [query, setQuery] = useState("");
  const [, start] = useTransition();
  const byMetro = useMemo(() => new Map(places.map((p) => [p.metro, p])), [places]);
  const points = useMemo(() => placePoints(places, visited), [places, visited]);
  const found = useMemo(() => searchPlaces(places, query), [places, query]);
  const list = useMemo(() => visitedList(places, visited), [places, visited]);

  const change = (metros: string[], on: boolean) => {
    const before = visited;
    const next = new Set(visited);
    for (const m of metros) if (on) next.add(m); else next.delete(m);
    setLocal(next);
    start(async () => {
      const result = await setVisited(metros, on).catch(() => ({ ok: false, message: "Not saved: no connection." }));
      if (!result?.ok) setLocal(before);
      setStatus(result);
    });
  };
  const toggle = (metro: string) => change([metro], !visited.has(metro));
  const country = (cc: string) => {
    const action = countryAction(places, cc, visited);
    if (action && window.confirm(action.question)) change(action.metros, action.on);
  };
  const name = (metro: string) => byMetro.get(metro)?.city ?? metro;

  return (
    <div className="space-y-6 pb-16">
      <section aria-label="Map of places">
        <div className="map-box !h-[min(70vh,34rem)] max-[559px]:!h-[24rem]">
          {failed ? (
            <p className="flex size-full items-center justify-center p-6 text-center text-sm text-muted">The map tiles could not be loaded. Search and list below still work.</p>
          ) : (
            <VisitedMap points={points} codes={codes} onPlace={toggle} onCountry={country} onFail={() => setFailed(true)} />
          )}
        </div>
        <p className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-[0.8125rem] text-muted">
          <span className="flex items-center gap-1.5"><span className="inline-block size-2.5 rounded-full bg-accent" aria-hidden />not yet</span>
          <span className="flex items-center gap-1.5"><span className="inline-block size-2.5 rounded-full bg-[#7d8799]" aria-hidden />visited</span>
          <span>Click a city to switch it, a country to mark all of it.</span>
          <span role="status" className={`ml-auto ${status && !status.ok ? "text-bad" : ""}`}>{status?.message}</span>
        </p>
      </section>

      <div className="grid items-start gap-6 min-[1024px]:grid-cols-2">
        <section className="card p-4" aria-labelledby="find-title">
          <h2 id="find-title" className="section-title">Find a place</h2>
          <label className="mt-3 flex items-center gap-2 rounded-xl border border-line bg-surface px-3">
            <SearchIcon />
            <span className="sr-only">City, country or airport code</span>
            <input className="min-h-11 w-full bg-transparent outline-none" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="City, country or airport code" autoComplete="off" />
          </label>
          {query.trim().length >= 2 && (
            <ul className="mt-2 divide-y divide-line">
              {found.countries.map((c) => {
                const all = c.places.every((p) => visited.has(p.metro));
                return (
                  <li key={c.cc} className="flex min-h-12 items-center justify-between gap-3">
                    <span className="min-w-0 text-sm">All of <span className="font-semibold">{c.country}</span> <span className="text-muted">({c.places.length} place{c.places.length === 1 ? "" : "s"})</span></span>
                    <button type="button" className="btn btn-sm flex-none" onClick={() => country(c.cc)}>{all ? "Remove all" : "Mark all"}</button>
                  </li>
                );
              })}
              {found.places.map((p) => {
                const on = visited.has(p.metro);
                return (
                  <li key={p.metro} className="flex min-h-12 items-center justify-between gap-3">
                    <span className="min-w-0 text-sm"><span className="font-semibold">{p.city}</span><span className="text-muted">, {p.country} · {p.airports.join(" ")}</span></span>
                    <button type="button" className={`btn btn-sm flex-none ${on ? "" : "btn-primary"}`} aria-pressed={on} onClick={() => toggle(p.metro)}>{on ? "Visited" : "Mark visited"}</button>
                  </li>
                );
              })}
              {!found.places.length && !found.countries.length && <li className="py-3 text-sm text-muted">No city, country or airport of that name.</li>}
            </ul>
          )}
        </section>

        <section className="card p-4" aria-labelledby="list-title">
          <h2 id="list-title" className="section-title">Visited <span className="font-normal text-muted">({list.length})</span></h2>
          {list.length ? (
            <ul className="mt-2 divide-y divide-line">
              {list.map((p) => (
                <li key={p.metro} className="flex min-h-11 items-center justify-between gap-3">
                  <span className="min-w-0 truncate text-sm">{p.city}<span className="text-muted">, {p.country}</span></span>
                  <button type="button" className="icon-btn flex-none" aria-label={`Remove ${name(p.metro)}`} onClick={() => toggle(p.metro)}><CloseSmall /></button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-2 text-sm text-muted">Nothing yet. Places you mark never trigger a Telegram message.</p>
          )}
        </section>
      </div>
    </div>
  );
}
