"use client";

import Link from "next/link";
import { useState } from "react";
import { ago, airline, dayYear, daysOff, DEAL_LABELS, dealText, duration, euro, euroShort, legTime, priceChange, sourceList, sourceName, usually } from "@/lib/format";
import { combine, type Point } from "@/lib/history";
import { bridgeText } from "@/lib/holidays";
import type { Row, SearchFare } from "@/lib/search";
import { Chevron, External } from "../icons";
import { PriceChart } from "../price-chart";
import { useDismiss } from "../ui";
import { AirlineBadge, JourneyRow, Note } from "./journey";
import { cityOf, NO_LIMIT, type Airports } from "./common";

const route = (f: SearchFare) => `${f.origin} → ${f.dest}`;

/** One address: a plain link. Several tickets: a short menu, because browsers block more than one new tab at a time. */
export function DealButton({ legs }: { legs: SearchFare[] }) {
  const [open, setOpen] = useState(false);
  const box = useDismiss(open, () => setOpen(false));
  const linked = legs.filter((l) => l.booking_url);
  const urls = new Set(linked.map((l) => l.booking_url));
  if (!linked.length) return <button type="button" className="btn w-full" disabled>No booking link</button>;
  if (urls.size === 1 && linked.length === legs.length)
    return <a className="btn btn-primary w-full" href={linked[0].booking_url} target="_blank" rel="noreferrer">View deal<External /></a>;
  return (
    <div ref={box} className="relative">
      <button type="button" className="btn btn-primary w-full" aria-expanded={open} aria-haspopup="true" onClick={() => setOpen(!open)}>View deal<Chevron className="chevron !text-accent-ink" /></button>
      {open && (
        <div className="menu absolute right-0 top-[calc(100%+0.375rem)] z-30 w-[min(19rem,calc(100vw-4rem))] p-2" role="group" aria-label="Booking links">
          <p className="px-2 pb-1 pt-1 text-[0.8125rem] text-muted">{linked.length} separate bookings</p>
          {linked.map((l) => (
            <a key={l.id} href={l.booking_url} target="_blank" rel="noreferrer" className="flex min-h-12 items-center gap-3 rounded-lg px-2 hover:bg-hover" onClick={() => setOpen(linked.length > 1)}>
              <span className="min-w-0 flex-1">
                <span className="block text-sm font-semibold">{route(l)}</span>
                <span className="block truncate text-[0.8125rem] text-muted">{airline(l.carrier)}</span>
              </span>
              <span className="text-sm font-bold">{euro(l.price)}</span>
              <External className="text-accent" />
            </a>
          ))}
        </div>
      )}
    </div>
  );
}

function LegDetails({ leg, change, now }: { leg: SearchFare; change: boolean; now: number }) {
  return (
    <li className="py-3">
      {change && <div className="mb-2"><Note>Change here: new ticket, collect bags, check in again.</Note></div>}
      <div className="flex items-start gap-3">
        <AirlineBadge code={leg.carrier.slice(0, 2)} />
        <div className="min-w-0 flex-1 text-[0.8125rem] text-muted">
          <p className="text-sm font-semibold text-ink">{[leg.origin, ...leg.via, leg.dest].join(" → ")}</p>
          <p>{dayYear(leg.dep_date)}, {legTime(leg)}{leg.minutes !== null && `, ${duration(leg.minutes, leg.minutes_estimated)}`}</p>
          <p>{[`${airline(leg.carrier)} ${leg.flight_no}`.trim(), leg.bag_label || "check bag rules"].join(", ")}</p>
          {leg.offer ? <p>Cheapest price of that week on Kiwi.com. The flights are looked up for the best deals.</p> : <p>Found on {sourceList(leg.sources) || sourceName(leg.source)}, seen {ago(leg.last_seen, now)}</p>}
        </div>
        <div className="flex-none text-right">
          <p className="font-bold">{leg.bundle ? <span className="text-[0.8125rem] font-medium text-muted">return ticket</span> : euro(leg.price)}</p>
          {leg.booking_url && !leg.bundle && <a className="link" href={leg.booking_url} target="_blank" rel="noreferrer" aria-label={`Book ${route(leg)} for ${euro(leg.price)}`}>Book</a>}
        </div>
      </div>
    </li>
  );
}

export function TripCard({ row, watchId, airports, now, historyOf, visited = false }: { row: Row; watchId: number; airports: Airports; now: number; historyOf: (id: number) => Point[] | undefined; /** dimmed: a place already seen */ visited?: boolean }) {
  const [open, setOpen] = useState(false);
  const { trip: t, out, ret } = row;
  const legs = [...(out?.legs ?? []), ...(ret?.legs ?? [])];
  const histories = legs.map((l) => historyOf(l.id));
  const loaded = histories.every((h) => h !== undefined);
  const points = loaded ? combine(histories.map((h) => h ?? [])) : [];
  const before = points.length > 1 ? points[points.length - 2].price : null;
  const change = before === null ? null : priceChange(t.total, before);
  const under = t.total <= t.max_allowed;
  const limited = t.max_allowed < NO_LIMIT;
  const bags = [...new Set(legs.map((l) => l.bag_label || "check bag rules"))].join(", ");
  const city = cityOf(airports, t.dest_in);
  const country = airports[t.dest_in]?.country;
  const deal = dealText(t.deal_pct);
  const label = DEAL_LABELS[t.deal_label];
  const tags = [t.pattern, `${t.nights} night${t.nights === 1 ? "" : "s"}`, t.open_jaw && "open jaw", t.self_transfer && "self-transfer"].filter(Boolean) as string[];
  return (
    <article className={`card card-hover ${visited ? "visited" : ""}`} aria-label={`${t.origin} to ${city}, ${euroShort(t.total)}${visited ? ", visited" : ""}`}>
      <div className="grid min-[720px]:grid-cols-[1fr_13rem]">
        <div className="min-w-0 px-4 pt-3 min-[720px]:px-5 min-[720px]:pb-3">
          <p className="text-[0.9375rem] font-semibold">{city}{country && <span className="font-normal text-muted">, {country}</span>}{visited && <span className="font-normal text-muted"> · visited</span>}</p>
          {t.bridge && <p className="text-[0.8125rem] font-medium text-accent">{bridgeText(t.bridge, t.vacation_days)}</p>}
          <JourneyRow journey={out} word="Out" />
          <JourneyRow journey={ret} word="Back" otherAirport={t.return_to !== t.origin} />
        </div>
        <div className="flex flex-col justify-center gap-3 border-t border-line p-4 max-[719px]:mt-3 min-[720px]:border-l min-[720px]:border-t-0">
          <div className="flex items-end justify-between gap-3 min-[720px]:block min-[720px]:text-right">
            <div>
              <p className="text-[1.75rem] font-bold leading-8 tracking-tight">{euroShort(t.total)}</p>
              {t.expected !== null && (
                <p className="text-[0.8125rem] text-muted">
                  {deal && <span className={`font-semibold ${label ? "text-good" : "text-ink"}`}>{deal} </span>}usually {usually(t.expected)}
                </p>
              )}
              {change ? <p className={`text-[0.8125rem] font-medium ${change.tone === "good" ? "text-good" : "text-bad"}`}>{change.text}</p> : under && limited && <p className="text-[0.8125rem] font-medium text-good">under max</p>}
            </div>
            <div className="text-right text-[0.8125rem] text-muted">
              <p>1 adult · {bags}</p>
              <p className={t.vacation_days === 0 ? "text-ink" : ""}>{daysOff(t.vacation_days, t.vacation_estimated)}</p>
            </div>
          </div>
          <div className="flex flex-wrap gap-1 min-[720px]:justify-end">{label && <span className="tag !border-[#2c7d51] !text-good">{label}</span>}{tags.map((x) => <span key={x} className="tag">{x}</span>)}</div>
          <DealButton legs={legs} />
        </div>
      </div>
      {row.separate && (
        <div className="border-t border-line px-4 py-2 min-[720px]:px-5">
          <Note>{t.self_transfer ? "Self-transfer: separate tickets, no protection if a flight is late." : "Airlines that do not cooperate: bags may have to be checked in again."}</Note>
        </div>
      )}
      <div className="border-t border-line">
        <button type="button" className="flex min-h-11 w-full items-center justify-center gap-1.5 text-sm font-medium text-muted hover:text-ink" aria-expanded={open} onClick={() => setOpen(!open)}>
          {open ? "Hide details" : "Details and price history"}<Chevron className="chevron" />
        </button>
        {open && (
          <div className="grid gap-x-8 gap-y-5 px-4 pb-5 min-[720px]:px-5 min-[1100px]:grid-cols-2">
            <div className="min-w-0">
              <h3 className="text-sm font-semibold">Prices per flight</h3>
              <ul className="divide-y divide-line">
                {out?.legs.map((l, i) => <LegDetails key={l.id} leg={l} change={i > 0} now={now} />)}
                {ret?.legs.map((l, i) => <LegDetails key={l.id} leg={l} change={i > 0} now={now} />)}
              </ul>
              <p className="flex justify-between border-t border-line pt-3 font-semibold"><span>Total</span><span>{euro(t.total)}</span></p>
              {t.warnings.map((w) => <div key={w} className="mt-3"><Note>{w}</Note></div>)}
            </div>
            <div className="min-w-0">
              <h3 className="mb-3 text-sm font-semibold">Price history</h3>
              {t.kind === "offer" ? <p className="text-sm text-muted">Starts when the flights are known.</p> : loaded ? <PriceChart title="Whole trip" points={points} now={now} /> : <span className="skeleton block h-32 w-full" role="status" aria-label="Loading price history" />}
              <Link href={`/trip?watch=${watchId}&key=${encodeURIComponent(t.trip_key)}`} className="link mt-1">All details and alerts</Link>
            </div>
          </div>
        )}
      </div>
    </article>
  );
}
