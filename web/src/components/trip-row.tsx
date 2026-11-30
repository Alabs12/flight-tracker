"use client";

import Link from "next/link";
import { useState } from "react";
import { airline, day, euro, legTime, priceChange, vacation } from "@/lib/format";
import type { Point } from "@/lib/history";
import type { Airport, Fare, Trip } from "@/lib/types";
import { Chevron } from "./icons";
import { PriceChart } from "./price-chart";

const tripHref = (t: Trip) => `/trip?watch=${t.watch_id}&key=${encodeURIComponent(t.trip_key)}`;
type Cities = Record<string, Pick<Airport, "city" | "country"> | undefined>;

function Leg({ fare, first, word }: { fare: Fare; first: boolean; word: string }) {
  return (
    <li className="flex items-center justify-between gap-3 py-2">
      <div className="min-w-0 text-[0.8125rem]">
        {!first && <p className="note mb-2">Change here: new ticket, collect bags, check in again.</p>}
        <p className="text-sm">{[fare.origin, ...fare.via, fare.dest].join(" → ")}</p>
        <p className="text-muted">{day(fare.dep_date)}, {legTime(fare)}</p>
        <p className="text-muted">{[`${airline(fare.carrier)} ${fare.flight_no}`.trim(), fare.bag_label || "check bag rules"].join(" · ")}</p>
      </div>
      {fare.booking_url && (
        <a className="btn" href={fare.booking_url} target="_blank" rel="noreferrer" aria-label={`Book ${word} ${fare.origin} to ${fare.dest} for ${euro(fare.price)}`}>
          {euro(fare.price)}
        </a>
      )}
    </li>
  );
}

/** One trip like a holding: name left, price right, the rest behind the chevron. */
export function TripRow({ trip: t, out, ret, points, cities, now }: { trip: Trip; out: Fare[]; ret: Fare[]; points: Point[]; cities: Cities; now: number }) {
  const [open, setOpen] = useState(false);
  const dest = cities[t.dest_in]?.city ?? t.dest_in;
  const before = points.length > 1 ? points[points.length - 2].price : null;
  const change = before === null ? null : priceChange(t.total, before);
  const legs = [...out, ...ret];
  const airlines = [...new Set(legs.map((l) => airline(l.carrier)))].join(" + ");
  const bags = [...new Set(legs.map((l) => l.bag_label || "check bag rules"))].join(", ");
  const tags = [
    t.pattern,
    `${t.nights} night${t.nights === 1 ? "" : "s"}`,
    `${vacation(t.vacation_days, t.vacation_estimated)} off`,
    t.open_jaw ? "open jaw" : "",
    t.self_transfer ? "self-transfer" : t.stops > 0 ? `${t.stops} stop${t.stops === 1 ? "" : "s"}` : "",
  ].filter(Boolean);
  return (
    <details onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary className="flex items-center gap-3 px-4 py-3">
        <span className="min-w-0 flex-1">
          <span className="block truncate font-medium">{t.origin} → {dest}</span>
          <span className="block text-[0.8125rem] text-muted">
            <span className="inline-block">{day(t.out_date)} {legTime(out[0])} –</span> <span className="inline-block">{day(ret[0]?.dep_date ?? t.ret_date)} {legTime(ret[0])}</span>
          </span>
          <span className="block text-[0.8125rem] text-muted">
            {airlines && <span className="inline-block">{airlines} ·</span>} <span className="inline-block">{bags}</span>
          </span>
          {tags.length > 0 && <span className="mt-1 flex flex-wrap gap-1">{tags.map((x) => <span key={x} className="tag">{x}</span>)}</span>}
        </span>
        <span className="flex-none text-right">
          <span className="block font-semibold">{euro(t.total)}</span>
          {change && <span className={`block text-[0.8125rem] ${change.tone === "good" ? "text-good" : "text-bad"}`}>{change.text}</span>}
          {!change && t.total <= t.max_allowed && <span className="block text-[0.8125rem] text-good">under max</span>}
        </span>
        <Chevron className="chevron" />
      </summary>
      <div className="px-4 pb-4">
        {t.warnings.map((w) => <p key={w} className="note mb-3">{w}</p>)}
        {cities[t.dest_in] && <p className="mb-3 text-[0.8125rem] text-muted">{cities[t.dest_in]!.city}, {cities[t.dest_in]!.country}</p>}
        <h3 className="stat-label mt-1">Out</h3>
        <ul>{out.length ? out.map((f, i) => <Leg key={f.id} fare={f} first={i === 0} word="outbound" />) : <li className="py-2 text-sm text-muted">Flight no longer stored</li>}</ul>
        <h3 className="stat-label mt-2">Back</h3>
        <ul>{ret.length ? ret.map((f, i) => <Leg key={f.id} fare={f} first={i === 0} word="return" />) : <li className="py-2 text-sm text-muted">Flight no longer stored</li>}</ul>
        {open && points.length > 0 && <div className="mt-3"><PriceChart title="Price" points={points} now={now} /></div>}
        <Link href={tripHref(t)} className="link">Details and history</Link>
      </div>
    </details>
  );
}
