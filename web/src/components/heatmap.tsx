"use client";

import Link from "next/link";
import { useState } from "react";
import type { MonthGrid } from "@/lib/dates";
import { day, euro, monthName } from "@/lib/format";
import { heatStep } from "@/lib/history";

export type HeatCell = { date: string; price: number; n: number };

/** Cheapest trip per departure date. One hue; the stronger the colour, the cheaper. */
export function Heatmap({ months, cells, selected, hrefs }: { months: MonthGrid[]; cells: HeatCell[]; selected: string | null; hrefs: Record<string, string> }) {
  const [focus, setFocus] = useState<HeatCell | null>(null);
  const byDate = new Map(cells.map((c) => [c.date, c]));
  const sorted = cells.map((c) => c.price).sort((a, b) => a - b);
  const shown = focus ?? (selected ? byDate.get(selected) : undefined) ?? null;
  const filled = months.filter((m) => m.cells.some((d) => d && byDate.has(d)));
  const [open, setOpen] = useState(false);
  const visible = open ? filled : filled.slice(0, 6);

  if (!cells.length) return null;
  return (
    <section className="card p-4" aria-label="Cheapest trip per departure date">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-sm font-semibold">Cheapest trip by departure date</h2>
        <div className="flex items-center gap-1.5 text-xs text-muted">
          <span>{euro(sorted.at(-1)!)}</span>
          {[0, 1, 2, 3, 4].map((i) => (
            <span key={i} className="size-4 rounded-sm" style={{ background: `var(--heat-${i})` }} />
          ))}
          <span>{euro(sorted[0])} (cheapest)</span>
        </div>
      </div>
      <p className="mb-3 min-h-5 text-sm text-muted" aria-live="polite">
        {shown ? `${day(shown.date)}: from ${euro(shown.price)}, ${shown.n} trip${shown.n === 1 ? "" : "s"}` : "Tap a day to see its trips."}
      </p>
      <div className="grid gap-x-6 gap-y-5 sm:grid-cols-2 lg:grid-cols-3">
        {visible.map((m) => (
          <div key={m.month}>
            <h3 className="mb-1.5 text-sm font-medium">{monthName(m.month)}</h3>
            <div className="grid grid-cols-7 gap-0.5">
              {["M", "T", "W", "T", "F", "S", "S"].map((d, i) => (
                <span key={i} className="text-center text-[11px] text-muted" aria-hidden>{d}</span>
              ))}
              {m.cells.map((d, i) => {
                if (!d) return <span key={i} />;
                const cell = byDate.get(d);
                const number = Number(d.slice(8));
                if (!cell)
                  return (
                    <span key={d} className="flex h-11 flex-col items-center justify-center rounded text-[11px] text-muted/60">{number}</span>
                  );
                const step = heatStep(cell.price, sorted);
                return (
                  <Link
                    key={d}
                    href={hrefs[d]}
                    scroll={false}
                    prefetch={false}
                    aria-label={`${day(d)}, from ${euro(cell.price)}`}
                    aria-current={d === selected ? "date" : undefined}
                    onMouseEnter={() => setFocus(cell)}
                    onMouseLeave={() => setFocus(null)}
                    onFocus={() => setFocus(cell)}
                    onBlur={() => setFocus(null)}
                    className={`flex h-11 flex-col items-center justify-center rounded leading-tight ${d === selected ? "ring-2 ring-ink ring-offset-1 ring-offset-surface" : ""}`}
                    style={{ background: `var(--heat-${step})`, color: `var(--heat-ink-${step})` }}
                  >
                    <span className="text-[10px] opacity-80">{number}</span>
                    <span className="text-xs font-semibold">{Math.round(cell.price)}</span>
                  </Link>
                );
              })}
            </div>
          </div>
        ))}
      </div>
      {filled.length > 6 && (
        <button className="btn mt-4" onClick={() => setOpen(!open)}>{open ? "Show fewer months" : `Show all ${filled.length} months`}</button>
      )}
    </section>
  );
}
