"use client";

import type { Sort } from "@/lib/filters";
import { dealText, duration, euroShort } from "@/lib/format";
import type { Row } from "@/lib/search";

const LABELS: [Sort, string, string][] = [
  ["deal", "Best deal", "Furthest below the usual price, after penalties"],
  ["cheapest", "Cheapest", "Lowest price first"],
  ["best", "Best", "Price, travel time and vacation days together"],
  ["fastest", "Fastest", "Shortest travel time first"],
];

export function SortTabs({ tops, value, onChange }: { tops: Record<Sort, Row | null>; value: Sort; onChange: (s: Sort) => void }) {
  return (
    <div role="group" aria-label="Sort by" className="card grid grid-cols-4 divide-x divide-line overflow-hidden">
      {LABELS.map(([sort, label, title]) => {
        const top = tops[sort];
        const on = value === sort;
        return (
          <button key={sort} type="button" className={`sort-tab ${on ? "bg-accent-soft" : ""}`} aria-pressed={on} title={title} onClick={() => onChange(sort)}>
            <span className={`block text-sm font-semibold ${on ? "text-accent" : ""}`}>{label}</span>
            <span className="mt-0.5 flex flex-col gap-x-2 min-[720px]:flex-row min-[720px]:items-baseline">
              <span className="text-lg font-bold">{top ? euroShort(top.trip.total) : "–"}</span>
              <span className="text-xs text-muted min-[720px]:text-[0.8125rem]">{top && (sort === "deal" ? dealText(top.trip.deal_pct) : duration(top.minutes, top.estimated))}</span>
            </span>
          </button>
        );
      })}
    </div>
  );
}
