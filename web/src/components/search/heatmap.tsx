"use client";

import { useRef } from "react";
import { monthGrids } from "@/lib/dates";
import { day, euroShort, monthName } from "@/lib/format";
import { heatStep } from "@/lib/history";
import { holidayOn } from "@/lib/holidays";
import type { DayPrice } from "@/lib/search";
import { Left, Right } from "../icons";

const SHADES = ["#171e2a", "#1b2432", "#202b3c", "#273549", "var(--good-soft)"];

/** Whole months, cheapest trip per departure day. Lighter = cheaper, the cheapest fifth is green. */
export function Heatmap({ from, prices, selected, onSelect }: { from: string; prices: DayPrice[]; selected: string | null; onSelect: (date: string | null) => void }) {
  const track = useRef<HTMLDivElement>(null);
  const byDate = new Map(prices.map((p) => [p.date, p]));
  const sorted = prices.map((p) => p.price).sort((a, b) => a - b);
  const months = monthGrids(from, 14).filter((m) => m.cells.some((d) => d && byDate.has(d)));
  const step = (by: number) => track.current?.scrollBy({ left: by * track.current.clientWidth, behavior: "smooth" });
  if (!prices.length) return null;
  return (
    <section className="card p-4" aria-label="Calendar of cheapest prices">
      <div className="mb-2 flex min-h-11 items-center justify-between gap-3">
        <p className="text-sm text-muted">Cheapest trip per departure day. Green is cheapest, <span className="holiday-mark" aria-hidden /> a holiday in Baden-Württemberg.</p>
        {months.length > 1 && (
          <span className="-mr-2 flex">
            <button type="button" className="icon-btn" aria-label="Earlier month" onClick={() => step(-1)}><Left /></button>
            <button type="button" className="icon-btn" aria-label="Later month" onClick={() => step(1)}><Right /></button>
          </span>
        )}
      </div>
      <div ref={track} className="no-scrollbar flex snap-x snap-mandatory gap-6 overflow-x-auto">
        {months.map((m) => (
          <div key={m.month} className="w-full flex-none snap-start min-[720px]:w-[calc((100%-1.5rem)/2)] min-[1024px]:w-[calc((100%-3rem)/3)]">
            <h3 className="mb-2 text-sm font-semibold">{monthName(m.month)}</h3>
            <div className="grid grid-cols-7 gap-1">
              {["M", "T", "W", "T", "F", "S", "S"].map((d, i) => <span key={i} className="pb-1 text-center text-xs text-muted" aria-hidden>{d}</span>)}
              {m.cells.map((d, i) => {
                if (!d) return <span key={i} />;
                const cell = byDate.get(d);
                const number = Number(d.slice(8));
                const holiday = holidayOn(d);
                const mark = holiday && <span className="holiday-mark absolute right-1 top-1" aria-hidden />;
                if (!cell)
                  return (
                    <span key={d} className="relative flex h-11 items-start justify-center pt-1.5 text-[0.6875rem] text-muted" title={holiday} aria-label={holiday ? `${day(d)}, holiday: ${holiday}` : undefined}>
                      <span className="opacity-50">{number}</span>{mark}
                    </span>
                  );
                const heat = heatStep(cell.price, sorted);
                const on = d === selected;
                return (
                  <button
                    key={d} type="button" aria-pressed={on} aria-label={`${day(d)}, from ${euroShort(cell.price)}${holiday ? `, holiday: ${holiday}` : ""}`} title={holiday} data-heat={heat} onClick={() => onSelect(on ? null : d)}
                    className={`relative flex h-11 flex-col items-center justify-center rounded-lg leading-tight hover:ring-1 hover:ring-accent ${heat === 4 ? "text-good" : ""} ${on ? "ring-2 !ring-accent" : ""}`}
                    style={{ background: SHADES[heat] }}
                  >
                    <span className={`text-[0.6875rem] ${heat === 4 ? "" : "text-muted"}`}>{number}</span>
                    <span className="text-xs font-bold">{Math.round(cell.price)}</span>
                    {mark}
                  </button>
                );
              })}
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}
