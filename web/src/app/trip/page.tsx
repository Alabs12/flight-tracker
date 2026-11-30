import Link from "next/link";
import { notFound } from "next/navigation";
import { PriceChart } from "@/components/price-chart";
import { legTime } from "@/components/trip-list";
import { requireUser } from "@/lib/auth";
import type { Search } from "@/lib/filters";
import { ago, airline, dayYear, euro, sourceList, sourceName, stamp, vacation } from "@/lib/format";
import { combine } from "@/lib/history";
import { getAirports, getAlertsFor, getFares, getHistory, getTripVariants, getWatch } from "@/lib/queries";
import type { Fare } from "@/lib/types";

export const metadata = { title: "Trip" };

const REASONS: Record<string, string> = { under_max: "under max", all_time_low: "all-time low", big_drop: "big drop" };

export default async function TripPage({ searchParams }: { searchParams: Promise<Search> }) {
  const search = await searchParams;
  const user = await requireUser();
  const watchId = Number([search.watch ?? ""].flat()[0]);
  const key = [search.key ?? ""].flat()[0];
  if (!Number.isInteger(watchId) || watchId < 1 || !key) notFound();
  const [watch, variants] = await Promise.all([getWatch(user.id, watchId), getTripVariants(user.id, watchId, key)]);
  if (!watch) notFound();
  if (!variants.length)
    return (
      <div className="card p-8 text-center">
        <h1 className="font-semibold">This trip is no longer available</h1>
        <p className="mt-1 text-muted">A flight was sold out or removed, or it no longer fits the watch.</p>
        <Link className="btn mt-4" href={`/${watch.mode}`}>Back to the list</Link>
      </div>
    );
  const trip = variants[0];
  const ids = [...trip.out_ids, ...trip.ret_ids];
  const [fares, history, airports, alerts] = await Promise.all([getFares(ids), getHistory(ids), getAirports(), getAlertsFor(watchId, key)]);
  const name = (code: string) => (airports[code] ? `${airports[code].city} (${code})` : code);
  const now = new Date().getTime();
  const total = combine(ids.map((id) => history[id] ?? []));

  const leg = (f: Fare | undefined, i: number) =>
    f && (
      <li key={f.id} className="flex flex-wrap items-center justify-between gap-3 border-t border-line py-3 first:border-0">
        <div>
          {i > 0 && <div className="mb-1 text-sm text-warn-ink">Change here: new ticket, collect bags, check in again</div>}
          <div className="font-medium">{[f.origin, ...f.via, f.dest].map(name).join(" → ")}</div>
          <div className="text-sm">{dayYear(f.dep_date)} · {legTime(f)}{f.arr_estimated ? " (arrival estimated)" : ""}</div>
          <div className="text-sm text-muted">{airline(f.carrier)} {f.flight_no} · {f.bag_label || "check bag rules"} · seen {ago(f.last_seen)}</div>
          <div className="text-sm text-muted">{f.sources.length > 1 ? "Found on " : "Source: "}{sourceList(f.sources) || sourceName(f.source)}</div>
        </div>
        {f.booking_url && <a className="btn btn-primary" href={f.booking_url} target="_blank" rel="noreferrer">Book {euro(f.price)}</a>}
      </li>
    );

  return (
    <div className="space-y-4">
      <Link className="text-sm text-muted underline" href={`/${watch.mode}?watch=${watch.id}`}>Back to the list</Link>
      <div className="card p-5">
        <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
          <h1 className="text-2xl font-semibold">{euro(trip.total)}</h1>
          <span className="text-lg">{name(trip.dest_in)}</span>
        </div>
        <p className="mt-1 text-muted">
          {trip.nights} night{trip.nights === 1 ? "" : "s"} · {vacation(trip.vacation_days, trip.vacation_estimated)} of vacation
          {trip.pattern && ` · ${trip.pattern}`} · max {euro(trip.max_allowed)}
        </p>
        {trip.origin !== trip.return_to && <p className="mt-2 text-sm">You leave from {name(trip.origin)} and come back to {name(trip.return_to)}.</p>}
        {trip.dest_in !== trip.dest_out && <p className="mt-2 text-sm">You land at {name(trip.dest_in)} and fly back from {name(trip.dest_out)}.</p>}
        {trip.warnings.map((w) => <p key={w} className="mt-3 rounded-lg bg-warn-bg px-3 py-2 text-sm text-warn-ink">⚠ {w}</p>)}
        <h2 className="mt-5 text-sm font-semibold">Outbound</h2>
        <ul>{trip.out_ids.map((id, i) => leg(fares[id], i))}</ul>
        <h2 className="mt-4 text-sm font-semibold">Return</h2>
        <ul>{trip.ret_ids.map((id, i) => leg(fares[id], i))}</ul>
        <p className="mt-3 text-sm text-muted">Every leg is booked separately. Prices are the raw cheapest fare without extras; check them on the booking page.</p>
        {variants.length > 1 && (
          <p className="mt-2 text-sm">Other flights on the same days: {variants.slice(1).map((v) => `${euro(v.total)} with ${vacation(v.vacation_days, v.vacation_estimated)} off`).join(", ")}.</p>
        )}
      </div>
      <div className="card space-y-6 p-5">
        <PriceChart title="Whole trip" points={total} now={now} limit={trip.max_allowed} />
        {ids.map((id) => fares[id] && <PriceChart key={id} title={`${fares[id].origin} → ${fares[id].dest}`} points={history[id] ?? []} now={now} />)}
      </div>
      {alerts.length > 0 && (
        <div className="card p-5">
          <h2 className="mb-2 text-sm font-semibold">Alerts sent</h2>
          <ul className="space-y-1 text-sm">
            {alerts.map((a, i) => <li key={i}>{stamp(a.sent_at)}: {euro(a.price)}, {a.reason.split("+").map((r) => REASONS[r] ?? r).join(", ")}</li>)}
          </ul>
        </div>
      )}
    </div>
  );
}
