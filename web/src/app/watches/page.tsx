import Link from "next/link";
import { Bell, Leave, Plane } from "@/components/icons";
import { Empty, PageHead, Stat } from "@/components/page-parts";
import { PricesAsOf } from "@/components/refresh-button";
import { logout } from "@/lib/actions";
import { requireUser } from "@/lib/auth";
import { asOf, count, euroShort } from "@/lib/format";
import { getLastRun, getWatchBests, getWatches } from "@/lib/queries";
import { MODE_NAMES, watchPath } from "@/lib/watch-schema";

export const metadata = { title: "Watches" };

export default async function WatchesPage() {
  const user = await requireUser();
  const [watches, bests, lastRun] = await Promise.all([getWatches(user.id), getWatchBests(user.id), getLastRun()]);
  const known = watches.flatMap((w) => (w.active && bests[w.id] ? [{ ...bests[w.id], name: w.name }] : []));
  const best = known.toSorted((a, b) => a.price - b.price)[0];
  return (
    <>
      <PageHead title="Watches" detail="What the tracker follows, and when it sends a message.">
        <Link className="btn btn-primary btn-sm" href="/watches/new?mode=tunisia">New Tunisia watch</Link>
        <Link className="btn btn-sm" href="/watches/new?mode=explore">New Explore watch</Link>
        <Link className="btn btn-sm" href="/watches/new?mode=world">New World watch</Link>
      </PageHead>
      <div className="grid grid-cols-2 gap-3 min-[900px]:grid-cols-3">
        <Stat label="Cheapest trip of all watches" value={best ? euroShort(best.price) : "–"} note={best?.name} tone={best && best.price <= best.max ? "good" : undefined} />
        <Stat label="Trips within the limits" value={count(known.reduce((sum, k) => sum + k.n, 0))} note={`${watches.filter((w) => w.active).length} active`} />
        <div className="col-span-2 min-[900px]:col-span-1 min-[900px]:self-center min-[900px]:justify-self-end"><PricesAsOf text={lastRun?.finished_at ? asOf(lastRun.finished_at) : null} /></div>
      </div>
      {watches.length === 0 && <div className="mt-6"><Empty title="No watches yet" icon={<Bell />}>Create one to start tracking prices.</Empty></div>}
      <ul className="mt-6 grid gap-3 min-[720px]:grid-cols-2 min-[1100px]:grid-cols-3">
        {watches.map((w) => {
          const b = bests[w.id];
          return (
            <li key={w.id} className="card card-hover flex flex-col p-5">
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <h2 className="truncate text-lg font-semibold tracking-tight">{w.name}</h2>
                  <p className="flex items-center gap-1.5 text-[0.8125rem] text-muted">{w.origins.join(" ")} <Plane size={12} className="rotate-45" /> {w.dests?.join(" ") ?? "anywhere"}</p>
                </div>
                <div className="flex-none text-right">
                  <p className="text-2xl font-bold leading-7 tracking-tight">{b ? euroShort(b.price) : "–"}</p>
                  <p className={`text-[0.8125rem] ${b ? (b.price <= b.max ? "text-good" : "text-bad") : "text-muted"}`}>{w.max_price_eur >= 10_000 ? "no limit" : `max ${euroShort(w.max_price_eur)}`}</p>
                </div>
              </div>
              <div className="mb-5 mt-3 flex flex-wrap gap-1">
                <span className="tag">{MODE_NAMES[w.mode]}</span>
                {b && <span className="tag">{count(b.n)} trip{b.n === 1 ? "" : "s"}</span>}
                {w.alert_below_eur !== null && <span className="tag">alert below {euroShort(w.alert_below_eur)}</span>}
                {w.max_vacation_days !== null && <span className="tag">max {w.max_vacation_days} {w.max_vacation_days <= 1 ? "day" : "days"} off</span>}
                {!w.active && <span className="tag">off</span>}
                {w.active && !w.alerts_enabled && <span className="tag">no alerts</span>}
              </div>
              <div className="mt-auto grid grid-cols-2 gap-2">
                <Link className="btn btn-sm" href={`/watches/${w.id}`}>Edit</Link>
                {w.active ? <Link className="btn btn-sm" href={watchPath(w.mode, w.id)}>Show trips</Link> : <span className="btn btn-sm opacity-50">Off</span>}
              </div>
            </li>
          );
        })}
      </ul>
      <form action={logout} className="mt-10"><button className="btn btn-sm"><Leave />Log out</button></form>
    </>
  );
}
