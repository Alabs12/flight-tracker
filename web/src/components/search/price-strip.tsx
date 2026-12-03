"use client";

import { useEffect, useRef } from "react";
import { addDays } from "@/lib/dates";
import { dayMonth, dayRange, euroShort, weekdayName } from "@/lib/format";
import { heatStep } from "@/lib/history";
import { cellHolidays } from "@/lib/holidays";
import type { DayPrice } from "@/lib/search";
import { Left, Right } from "../icons";

/** Cheapest price per departure day or weekend, the cheapest fifth in green. A second click shows all again. */
export function PriceStrip({ prices, by, all, selected, onSelect }: { prices: DayPrice[]; by: "day" | "week"; /** name of the first cell */ all?: string; selected: string | null; onSelect: (date: string | null) => void }) {
  const track = useRef<HTMLDivElement>(null);
  const sorted = prices.map((p) => p.price).sort((a, b) => a - b);

  useEffect(() => {
    const el = track.current;
    const cell = el?.querySelector<HTMLElement>("[data-chosen]");
    if (el && cell && (cell.offsetLeft < el.scrollLeft || cell.offsetLeft + cell.offsetWidth > el.scrollLeft + el.clientWidth)) el.scrollTo({ left: cell.offsetLeft - el.clientWidth / 2 + cell.offsetWidth / 2 });
  }, [selected]);

  if (!prices.length) return null;
  const move = (by: number) => track.current?.scrollBy({ left: by * track.current.clientWidth * 0.8, behavior: "smooth" });
  return (
    <section className="card flex items-center p-1.5" aria-label={by === "day" ? "Cheapest price per departure day" : "Cheapest price per weekend"}>
      <button type="button" className="icon-btn hidden min-[1024px]:inline-flex" aria-label="Earlier dates" onClick={() => move(-1)}><Left /></button>
      <div ref={track} className="no-scrollbar relative flex min-w-0 flex-1 snap-x gap-1 overflow-x-auto">
        <button type="button" className="strip-cell" aria-pressed={selected === null} onClick={() => onSelect(null)}>
          <span className="text-[0.8125rem] text-muted">{all ?? (by === "day" ? "All dates" : "All weekends")}</span>
          <span className="text-[0.9375rem] font-bold">{euroShort(sorted[0])}</span>
        </button>
        {prices.map((p) => {
          const label = by === "day" ? `${weekdayName(p.date)} ${dayMonth(p.date)}` : dayRange(p.date, addDays(p.date, 2));
          const cheap = heatStep(p.price, sorted) === 4;
          const on = p.date === selected;
          const holidays = cellHolidays(p.date, by).join(", ");
          return (
            <button key={p.date} type="button" className="strip-cell" data-chosen={on || undefined} data-cheap={cheap || undefined} aria-pressed={on} title={holidays ? `Holiday: ${holidays}` : undefined} aria-label={`${label}, from ${euroShort(p.price)}, ${p.n} trip${p.n === 1 ? "" : "s"}${holidays && `, holiday: ${holidays}`}`} onClick={() => onSelect(on ? null : p.date)}>
              <span className={`flex items-center gap-1 text-[0.8125rem] ${on ? "text-ink" : "text-muted"}`}>{label}{holidays && <span className="holiday-mark" aria-hidden />}</span>
              <span className={`text-[0.9375rem] font-bold ${cheap ? "text-good" : ""}`}>{euroShort(p.price)}</span>
            </button>
          );
        })}
      </div>
      <button type="button" className="icon-btn hidden min-[1024px]:inline-flex" aria-label="Later dates" onClick={() => move(1)}><Right /></button>
    </section>
  );
}
