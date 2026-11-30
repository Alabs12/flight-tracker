import Link from "next/link";
import { notFound } from "next/navigation";
import { Empty, Hero, Section } from "@/components/hero";
import { PriceChart } from "@/components/price-chart";
import { requireUser } from "@/lib/auth";
import type { Search } from "@/lib/filters";
import { ago, airline, dayYear, euro, euroShort, legTime, priceChange, sourceList, sourceName, stamp, vacation } from "@/lib/format";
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
      <Empty title="This trip is no longer available">
        A flight was sold out or removed, or it no longer fits the watch. <Link className="underline" href={`/${watch.mode}`}>Back to the list</Link>
      </Empty>
    );
  const trip = variants[0];
  const ids = [...trip.out_ids, ...trip.ret_ids];
  const [fares, history, airports, alerts] = await Promise.all([getFares(ids), getHistory(ids), getAirports(), getAlertsFor(watchId, key)]);
  const name = (code: string) => (airports[code] ? `${airports[code].city} (${code})` : code);
  const now = new Date().getTime();
  const total = combine(ids.map((id) => history[id] ?? []));
  const before = total.length > 1 ? total[total.length - 2].price : null;

  const leg = (f: Fare | undefined, i: number) =>
    f && (
      <li key={f.id} className="px-4 py-3">
        {i > 0 && <p className="note mb-2">Change here: new ticket, collect bags, check in again.</p>}
        <div className="flex items-center justify-between gap-3">
          <div className="min-w-0 text-[0.8125rem]">
            <p className="text-[0.9375rem] font-medium">{[f.origin, ...f.via, f.dest].map(name).join(" → ")}</p>
            <p className="text-muted">{dayYear(f.dep_date)}, {legTime(f)}{f.arr_estimated ? " (arrival estimated)" : ""}</p>
            <p className="text-muted">{`${airline(f.carrier)} ${f.flight_no}`.trim()} · {f.bag_label || "check bag rules"}</p>
            <p className="text-dim">{f.sources.length > 1 ? "Found on " : ""}{sourceList(f.sources) || sourceName(f.source)}, seen {ago(f.last_seen)}</p>
          </div>
          {f.booking_url && <a className="btn" href={f.booking_url} target="_blank" rel="noreferrer" aria-label={`Book ${f.origin} to ${f.dest} for ${euro(f.price)}`}>{euro(f.price)}</a>}
        </div>
      </li>
    );

  return (
    <>
      <Link className="link mt-2" href={`/${watch.mode}?watch=${watch.id}`}>Back to the list</Link>
      <Hero
        label={name(trip.dest_in)}
        value={euro(trip.total)}
        change={before === null ? null : priceChange(trip.total, before)}
        stats={[
          { label: "Max price", value: euroShort(trip.max_allowed), tone: trip.total <= trip.max_allowed ? "good" : "bad" },
          { label: "Nights", value: String(trip.nights) },
          { label: "Vacation", value: vacation(trip.vacation_days, trip.vacation_estimated) },
        ]}
      >
        {trip.pattern && <span className="tag">{trip.pattern}</span>}
        {trip.origin !== trip.return_to && <p className="text-sm text-muted">You leave from {name(trip.origin)} and come back to {name(trip.return_to)}.</p>}
        {trip.dest_in !== trip.dest_out && <p className="text-sm text-muted">You land at {name(trip.dest_in)} and fly back from {name(trip.dest_out)}.</p>}
        {trip.warnings.map((w) => <p key={w} className="note mt-3">{w}</p>)}
      </Hero>

      <Section title="Out"><ul className="group-list">{trip.out_ids.map((id, i) => leg(fares[id], i))}</ul></Section>
      <Section title="Back"><ul className="group-list">{trip.ret_ids.map((id, i) => leg(fares[id], i))}</ul></Section>
      <p className="mt-3 text-[0.8125rem] text-dim">
        Every leg is booked separately. Prices are the raw cheapest fare without extras; check them on the booking page.
        {variants.length > 1 && ` Other flights on the same days: ${variants.slice(1).map((v) => `${euro(v.total)} with ${vacation(v.vacation_days, v.vacation_estimated)} off`).join(", ")}.`}
      </p>

      <Section title="Price history">
        <div className="space-y-7">
          <PriceChart title="Whole trip" points={total} now={now} />
          {ids.map((id) => fares[id] && <PriceChart key={id} title={`${fares[id].origin} → ${fares[id].dest}`} points={history[id] ?? []} now={now} />)}
        </div>
      </Section>

      {alerts.length > 0 && (
        <Section title="Alerts sent">
          <ul className="group-list">
            {alerts.map((a, i) => (
              <li key={i} className="row text-sm"><span className="text-muted">{stamp(a.sent_at)}, {a.reason.split("+").map((r) => REASONS[r] ?? r).join(", ")}</span><span className="font-medium">{euro(a.price)}</span></li>
            ))}
          </ul>
        </Section>
      )}
    </>
  );
}
