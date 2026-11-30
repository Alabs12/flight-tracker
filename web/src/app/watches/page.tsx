import Link from "next/link";
import { Empty, Hero, Section } from "@/components/hero";
import { Right } from "@/components/icons";
import { PricesAsOf } from "@/components/refresh-button";
import { requireUser } from "@/lib/auth";
import { asOf, count, euro, euroShort } from "@/lib/format";
import { getLastRun, getWatchBests, getWatches } from "@/lib/queries";

export const metadata = { title: "Watches" };

export default async function WatchesPage() {
  const user = await requireUser();
  const [watches, bests, lastRun] = await Promise.all([getWatches(user.id), getWatchBests(user.id), getLastRun()]);
  const known = watches.flatMap((w) => (w.active && bests[w.id] ? [{ ...bests[w.id], name: w.name }] : []));
  const best = known.toSorted((a, b) => a.price - b.price)[0];
  return (
    <>
      <h1 className="sr-only">Watches</h1>
      <Hero
        label="Cheapest trip of all watches"
        value={best ? euro(best.price) : "–"}
        detail={best?.name}
        stats={[
          { label: "Watches", value: String(watches.filter((w) => w.active).length) },
          { label: "Trips", value: count(known.reduce((sum, k) => sum + k.n, 0)) },
          { label: "Max price", value: best ? euroShort(best.max) : "–", tone: best ? (best.price <= best.max ? "good" : "bad") : undefined },
        ]}
      >
        <PricesAsOf text={lastRun?.finished_at ? asOf(lastRun.finished_at) : null} />
      </Hero>
      <Section title="Watches">
        {watches.length === 0 && <Empty title="No watches yet">Create one to start tracking prices.</Empty>}
        <ul className="group-list">
          {watches.map((w) => {
            const b = bests[w.id];
            return (
              <li key={w.id}>
                <Link href={`/watches/${w.id}`} className="flex items-center gap-3 px-4 py-3">
                  <span className="min-w-0 flex-1">
                    <span className="block truncate font-medium">{w.name}</span>
                    <span className="block text-[0.8125rem] text-muted">{w.origins.join(" ")} → {w.dests?.join(" ") ?? "anywhere"}</span>
                    <span className="mt-1 flex flex-wrap gap-1">
                      <span className="tag">{w.mode === "tunisia" ? "Tunisia" : "Explore"}</span>
                      {w.max_vacation_days !== null && <span className="tag">max {w.max_vacation_days} {w.max_vacation_days === 1 ? "day" : "days"} off</span>}
                      {!w.active && <span className="tag">off</span>}
                      {w.active && !w.alerts_enabled && <span className="tag">no alerts</span>}
                    </span>
                  </span>
                  <span className="flex-none text-right">
                    <span className="block font-semibold">{b ? euro(b.price) : "–"}</span>
                    <span className={`block text-[0.8125rem] ${b ? (b.price <= b.max ? "text-good" : "text-bad") : "text-muted"}`}>max {euroShort(w.max_price_eur)}</span>
                  </span>
                  <Right className="flex-none text-dim" />
                </Link>
              </li>
            );
          })}
        </ul>
        <div className="mt-4 grid grid-cols-2 gap-3">
          <Link className="btn" href="/watches/new?mode=tunisia">New Tunisia</Link>
          <Link className="btn" href="/watches/new?mode=explore">New Explore</Link>
        </div>
      </Section>
    </>
  );
}
