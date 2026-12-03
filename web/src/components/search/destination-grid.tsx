"use client";

import { DEAL_LABELS, dealText, euroShort, tripDates, usually } from "@/lib/format";
import { bridgeText } from "@/lib/holidays";
import type { Destination } from "@/lib/search";
import { cityOf, type Airports } from "./common";

/** "Everywhere": one card per destination, cheapest or best deal first. */
export function DestinationGrid({ places, airports, seen = () => false, limit, onSelect, onMore }: { places: Destination[]; airports: Airports; seen?: (code: string) => boolean; limit: number; onSelect: (code: string) => void; onMore: () => void }) {
  return (
    <>
      <ul className="grid gap-3 min-[560px]:grid-cols-2 min-[1180px]:grid-cols-3">
        {places.slice(0, limit).map((p) => {
          const t = p.best.trip;
          const deal = dealText(t.deal_pct);
          const label = DEAL_LABELS[t.deal_label];
          const stops = t.stops < 0 ? "Price" : t.stops === 0 ? "Direct" : t.stops === 1 ? "1 stop" : `${t.stops} stops`;
          return (
            <li key={p.code} className={seen(p.code) ? "visited" : undefined}>
              <button type="button" className="card card-hover flex size-full flex-col p-4 text-left" onClick={() => onSelect(p.code)}>
                <span className="flex w-full items-start justify-between gap-3">
                  <span className="min-w-0">
                    <span className="block truncate text-lg font-semibold tracking-tight">{cityOf(airports, p.code)}</span>
                    <span className="block truncate text-[0.8125rem] text-muted">{airports[p.code]?.country ?? p.code}{seen(p.code) && " · visited"}</span>
                  </span>
                  <span className="flex-none text-right">
                    <span className="block text-xs text-muted">from</span>
                    <span className={`block text-xl font-bold leading-6 ${p.under ? "text-good" : ""}`}>{euroShort(t.total)}</span>
                    {deal && <span className={`block text-[0.8125rem] font-semibold ${label ? "text-good" : "text-muted"}`}>{deal}</span>}
                  </span>
                </span>
                <span className="mt-4 block w-full border-t border-line pt-3 text-[0.8125rem]">
                  <span className="block font-medium">{tripDates(t.out_date, t.ret_date)}</span>
                  <span className="block text-muted">
                    {stops} from {t.origin}{p.best.separate && ", separate tickets"}
                    {t.stops > 0 && p.direct !== null && `, direct from ${euroShort(p.direct)}`}
                  </span>
                  <span className="block text-muted">{[t.expected !== null && `usually ${usually(t.expected)}`, label, `${p.n} trip${p.n === 1 ? "" : "s"}`].filter(Boolean).join(", ")}</span>
                  {t.bridge && <span className="block font-medium text-accent">{bridgeText(t.bridge, t.vacation_days)}</span>}
                </span>
              </button>
            </li>
          );
        })}
      </ul>
      {places.length > limit && <button type="button" className="btn mt-4 w-full" onClick={onMore}>Show more destinations</button>}
    </>
  );
}
