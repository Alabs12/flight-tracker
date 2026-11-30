"use client";

import Link from "next/link";
import { useRef, useState } from "react";
import type { MonthGrid } from "@/lib/dates";
import { day, euroShort, monthName } from "@/lib/format";
import { heatStep } from "@/lib/history";
import { Left, Right } from "./icons";

export type HeatCell = { date: string; price: number; n: number };

/** Cheapest trip per departure date, one month per swipe. Lighter grey = cheaper, the cheapest fifth is green. */
export function Heatmap({ months, cells, selected, hrefs }: { months: MonthGrid[]; cells: HeatCell[]; selected: string | null; hrefs: Record<string, string> }) {
  const [focus, setFocus] = useState<HeatCell | null>(null);
  const track = useRef<HTMLDivElement>(null);
  const byDate = new Map(cells.map((c) => [c.date, c]));
  const sorted = cells.map((c) => c.price).sort((a, b) => a - b);
  const shown = focus ?? (selected ? byDate.get(selected) : undefined) ?? null;
  const filled = months.filter((m) => m.cells.some((d) => d && byDate.has(d)));
  const step = (by: number) => track.current?.scrollBy({ left: by * track.current.clientWidth, behavior: "smooth" });

  if (!cells.length) return null;
  return (
    <section className="mt-9" aria-label="Cheapest trip per departure date">
      <div className="mb-1 flex min-h-11 items-center justify-between">
        <h2 className="section-label">Calendar</h2>
        {filled.length > 1 && (
          <span className="-mr-3 flex">
            <button type="button" className="icon-btn" aria-label="Earlier month" onClick={() => step(-1)}><Left /></button>
            <button type="button" className="icon-btn" aria-label="Later month" onClick={() => step(1)}><Right /></button>
          </span>
        )}
      </div>
      <p className="mb-2 min-h-5 text-[0.8125rem] text-muted" aria-live="polite">
        {shown ? `${day(shown.date)}: from ${euroShort(shown.price)}, ${shown.n} trip${shown.n === 1 ? "" : "s"}` : "Tap a day to see its trips. Green is cheapest."}
      </p>
      <div ref={track} className="flex snap-x snap-mandatory gap-4 overflow-x-auto [scrollbar-width:none]">
        {filled.map((m) => (
          <div key={m.month} className="w-full flex-none snap-start">
            <h3 className="mb-1.5 text-sm font-medium">{monthName(m.month)}</h3>
            <div className="grid grid-cols-7 gap-1 pb-1">
              {["M", "T", "W", "T", "F", "S", "S"].map((d, i) => (
                <span key={i} className="text-center text-[0.6875rem] text-dim" aria-hidden>{d}</span>
              ))}
              {m.cells.map((d, i) => {
                if (!d) return <span key={i} />;
                const cell = byDate.get(d);
                const number = Number(d.slice(8));
                if (!cell) return <span key={d} className="flex h-11 items-center justify-center text-[0.6875rem] text-dim opacity-60">{number}</span>;
                const heat = heatStep(cell.price, sorted);
                return (
                  <Link
                    key={d}
                    href={hrefs[d]}
                    scroll={false}
                    prefetch={false}
                    aria-label={`${day(d)}, from ${euroShort(cell.price)}`}
                    aria-current={d === selected ? "date" : undefined}
                    data-heat={heat}
                    onMouseEnter={() => setFocus(cell)}
                    onMouseLeave={() => setFocus(null)}
                    onFocus={() => setFocus(cell)}
                    onBlur={() => setFocus(null)}
                    className={`flex h-11 flex-col items-center justify-center rounded-lg leading-tight ${heat === 4 ? "text-good" : "text-ink"} ${d === selected ? "outline-2 -outline-offset-2 outline-ink" : ""}`}
                    style={{ background: heat === 4 ? "var(--good-soft)" : `var(--heat-${heat})` }}
                  >
                    <span className={`text-[0.625rem] ${heat === 4 ? "" : "text-muted"}`}>{number}</span>
                    <span className="text-xs font-semibold">{Math.round(cell.price)}</span>
                  </Link>
                );
              })}
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}
