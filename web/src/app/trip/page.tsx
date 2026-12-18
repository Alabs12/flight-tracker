import Link from "next/link";
import { notFound } from "next/navigation";
import { Left, SearchIcon } from "@/components/icons";
import { Empty, PageHead, Section, Stat } from "@/components/page-parts";
import { PriceChart } from "@/components/price-chart";
import { AirlineBadge, Note } from "@/components/search/journey";
import { requireUser } from "@/lib/auth";
import type { Search } from "@/lib/filters";
import { bridgeText } from "@/lib/holidays";
import { ago, airline, dayYear, DEAL_LABELS, dealText, euro, euroShort, legTime, priceChange, sourceList, sourceName, stamp, usually, vacation } from "@/lib/format";
import { combine } from "@/lib/history";
import { getAirports, getAlertsFor, getFares, getHistory, getTripVariants, getWatch } from "@/lib/queries";
import type { Fare } from "@/lib/types";
import { watchPath } from "@/lib/watch-schema";

export const metadata = { title: "Trip" };

const REASONS: Record<string, string> = { tunisia: "Tunisia deal", mistake: "possible mistake fare", world: "World deal", short: "Short trip", weekend: "Weekend deal", under_max: "under max", all_time_low: "all-time low", big_drop: "big drop" };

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
      <div className="pt-9">
        <Empty title="This trip is no longer available" icon={<SearchIcon />} action={<Link className="btn btn-primary" href={watchPath(watch.mode, watch.id)}>Back to the flights</Link>}>
          A flight was sold out or removed, or it no longer fits the watch.
        </Empty>
      </div>
    );
  const trip = variants[0];
  const ids = [...trip.out_ids, ...trip.ret_ids];
  const [fares, history, alerts] = await Promise.all([getFares(ids), getHistory(ids), getAlertsFor(watchId, key)]);
  const airports = await getAirports([trip.origin, trip.dest_in, trip.dest_out, trip.return_to, ...Object.values(fares).flatMap((f) => [f.origin, ...f.via, f.dest])]);
  const name = (code: string) => (airports[code] ? `${airports[code].city} (${code})` : code);
  const now = new Date().getTime();
  const total = combine(ids.map((id) => history[id] ?? []));
  const before = total.length > 1 ? total[total.length - 2].price : null;
  const change = before === null ? null : priceChange(trip.total, before);

  const leg = (f: Fare | undefined, i: number) =>
    f && (
      <li key={f.id} className="p-4">
        {i > 0 && <div className="mb-2"><Note>Change here: new ticket, collect bags, check in again.</Note></div>}
        <div className="flex items-start gap-3">
          <AirlineBadge code={f.carrier.slice(0, 2)} />
          <div className="min-w-0 flex-1 text-[0.8125rem] text-muted">
            <p className="text-[0.9375rem] font-semibold text-ink">{[f.origin, ...f.via, f.dest].map(name).join(" → ")}</p>
            <p>{dayYear(f.dep_date)}, {legTime(f)}{f.arr_estimated ? " (arrival estimated)" : ""}</p>
            <p>{`${airline(f.carrier)} ${f.flight_no}`.trim()}, {f.bag_label || "check bag rules"}</p>
            <p>Found on {sourceList(f.sources) || sourceName(f.source)}, seen {ago(f.last_seen)}</p>
          </div>
          <div className="flex-none text-right">
            {!f.bundle && <p className="text-lg font-bold">{euro(f.price)}</p>}
            {f.booking_url && <a className="btn btn-primary btn-sm mt-1" href={f.booking_url} target="_blank" rel="noreferrer" aria-label={f.bundle ? `Book the return ticket for ${euro(trip.total)}` : `Book ${f.origin} to ${f.dest} for ${euro(f.price)}`}>View deal</a>}
          </div>
        </div>
      </li>
    );

  return (
    <>
      <Link className="link mt-3" href={watchPath(watch.mode, watch.id)}><Left className="-ml-1.5" />Back to the flights</Link>
      <PageHead
        title={name(trip.dest_in)}
        detail={[
          trip.pattern,
          trip.bridge && `${bridgeText(trip.bridge, trip.vacation_days)}.`,
          trip.origin !== trip.return_to && `You leave from ${name(trip.origin)} and come back to ${name(trip.return_to)}.`,
          trip.dest_in !== trip.dest_out && `You land at ${name(trip.dest_in)} and fly back from ${name(trip.dest_out)}.`,
        ].filter(Boolean).join(" ")}
      />
      <div className="grid grid-cols-2 gap-3 min-[900px]:grid-cols-4">
        <Stat label="Total" value={euro(trip.total)} note={change && <span className={change.tone === "good" ? "text-good" : "text-bad"}>{change.text}</span>} />
        {trip.expected !== null ? (
          <Stat label="Usually" value={usually(trip.expected)} note={[dealText(trip.deal_pct), DEAL_LABELS[trip.deal_label]].filter(Boolean).join(", ") || undefined} tone={trip.deal_label ? "good" : undefined} />
        ) : (
          <Stat label="Max price" value={euroShort(trip.max_allowed)} tone={trip.total <= trip.max_allowed ? "good" : "bad"} />
        )}
        <Stat label="Nights" value={String(trip.nights)} />
        <Stat label="Vacation" value={vacation(trip.vacation_days, trip.vacation_estimated)} />
      </div>
      {trip.warnings.map((w) => <div key={w} className="mt-4"><Note>{w}</Note></div>)}

      <div className="grid items-start gap-x-6 min-[1024px]:grid-cols-2">
        {trip.offer ? (
          <Section title="Flights">
            <div className="card p-4 text-sm text-muted">
              <p>Cheapest price of that week on Kiwi.com, leaving {dayYear(trip.out_date)} and back {dayYear(trip.ret_date)}. The flights are looked up for the best deals.</p>
              <a className="btn btn-primary btn-sm mt-3" href={trip.offer[0].booking_url} target="_blank" rel="noreferrer">View deal</a>
            </div>
          </Section>
        ) : (
          <>
            <Section title="Out"><ul className="group-list">{trip.out_ids.map((id, i) => leg(fares[id], i))}</ul></Section>
            <Section title="Back"><ul className="group-list">{trip.ret_ids.map((id, i) => leg(fares[id], i))}</ul></Section>
          </>
        )}
      </div>
      <p className="mt-3 text-[0.8125rem] text-muted">
        {trip.kind === "legs" ? "Every leg is booked separately. " : "Both directions are one return ticket. "}Prices are the raw cheapest fare without extras; check them on the booking page.
        {variants.length > 1 && ` Other flights on the same days: ${variants.slice(1).map((v) => `${euro(v.total)} with ${vacation(v.vacation_days, v.vacation_estimated)} off`).join(", ")}.`}
      </p>

      {ids.length > 0 && <Section title="Price history">
        <div className="grid gap-3 min-[900px]:grid-cols-2">
          <div className="card p-4"><PriceChart title="Whole trip" points={total} now={now} /></div>
          {ids.map((id) => fares[id] && <div key={id} className="card p-4"><PriceChart title={`${fares[id].origin} → ${fares[id].dest}`} points={history[id] ?? []} now={now} /></div>)}
        </div>
      </Section>}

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
