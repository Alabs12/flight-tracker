import Link from "next/link";
import { airline, clock, day, euro, vacation } from "@/lib/format";
import type { Airport, Fare, Trip } from "@/lib/types";

export function legTime(f: Fare | undefined): string {
  if (!f) return "";
  if (f.dep_time) return `${clock(f.dep_time)}${f.arr_time ? `–${f.arr_estimated ? "~" : ""}${clock(f.arr_time)}` : ""}`;
  return f.dep_not_before ? `after ${clock(f.dep_not_before)}` : "time on booking page";
}

const tripHref = (t: Trip) => `/trip?watch=${t.watch_id}&key=${encodeURIComponent(t.trip_key)}`;

function Direction({ ids, fares, date, word }: { ids: number[]; fares: Record<number, Fare>; date: string; word: string }) {
  const legs = ids.map((id) => fares[id]).filter(Boolean);
  if (!legs.length) return <span className="text-muted">Flight no longer stored</span>;
  const route = [legs[0].origin, ...legs.flatMap((l) => [...l.via, l.dest])].join(" → ");
  const bags = [...new Set(legs.map((l) => l.bag_label || "check bag rules"))].join(", ");
  return (
    <div className="min-w-0">
      <div className="font-medium"><span className="sr-only">{word} </span>{route}</div>
      <div className="text-sm">{day(date)} · {legTime(legs[0])}</div>
      <div className="text-xs text-muted">{[...new Set(legs.map((l) => airline(l.carrier)))].join(" + ")} · {bags}</div>
    </div>
  );
}

function BookLinks({ trip, fares }: { trip: Trip; fares: Record<number, Fare> }) {
  const out = trip.out_ids.map((id) => fares[id]).filter((f) => f?.booking_url);
  const ret = trip.ret_ids.map((id) => fares[id]).filter((f) => f?.booking_url);
  const item = (f: Fare, word: string) => (
    <a key={f.id} className="btn !min-h-9 text-sm" href={f.booking_url} target="_blank" rel="noreferrer">
      {word} {euro(f.price)}
    </a>
  );
  return (
    <div className="flex flex-wrap gap-1.5">
      {out.map((f, i) => item(f, out.length > 1 ? `Out ${i + 1}` : "Out"))}
      {ret.map((f, i) => item(f, ret.length > 1 ? `Back ${i + 1}` : "Back"))}
    </div>
  );
}

/** One row per trip, cheapest first. A table on wide screens, cards on the phone, same markup. */
export function TripList({ trips, fares, airports }: { trips: Trip[]; fares: Record<number, Fare>; airports: Record<string, Airport> }) {
  return (
    <ul className="card divide-y divide-line">
      {trips.map((t) => (
        <li key={`${t.trip_key}/${t.vacation_days}`} className="grid gap-x-5 gap-y-3 p-4 md:grid-cols-[6.5rem_1fr_1fr_auto] md:items-center">
          <div className="flex items-baseline justify-between gap-2 md:block">
            <Link href={tripHref(t)} className="text-xl font-semibold hover:underline" aria-label={`${euro(t.total)}, details and price history`}>{euro(t.total)}</Link>
            <div className="text-sm text-muted">{t.nights} night{t.nights === 1 ? "" : "s"}</div>
            <div className="text-sm text-muted" title="Vacation days">{vacation(t.vacation_days, t.vacation_estimated)} off</div>
          </div>
          <div className="min-w-0">
            <div className="mb-0.5 text-sm text-muted">{airports[t.dest_in]?.city ?? t.dest_in}{airports[t.dest_in] ? `, ${airports[t.dest_in].country}` : ""}</div>
            <Direction ids={t.out_ids} fares={fares} date={t.out_date} word="Outbound" />
          </div>
          <Direction ids={t.ret_ids} fares={fares} date={fares[t.ret_ids[0]]?.dep_date ?? t.ret_date} word="Return" />
          <div className="space-y-2 md:text-right">
            <div className="flex flex-wrap gap-1 md:justify-end">
              {t.total <= t.max_allowed && <span className="tag !text-good">under max</span>}
              {t.pattern && <span className="tag">{t.pattern}</span>}
              {t.open_jaw && <span className="tag">open jaw</span>}
              {t.stops > 0 && !t.self_transfer && <span className="tag">{t.stops} stop{t.stops === 1 ? "" : "s"}</span>}
              {t.self_transfer && <span className="tag tag-warn">⚠ self-transfer</span>}
            </div>
            <div className="flex flex-wrap gap-1.5 md:justify-end">
              <BookLinks trip={t} fares={fares} />
              <Link href={tripHref(t)} className="btn !min-h-9 text-sm">History</Link>
            </div>
          </div>
          {t.warnings.map((w) => (
            <p key={w} className="rounded-lg bg-warn-bg px-3 py-2 text-sm text-warn-ink md:col-span-4">⚠ {w}</p>
          ))}
        </li>
      ))}
    </ul>
  );
}
