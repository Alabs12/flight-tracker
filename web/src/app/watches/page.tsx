import Link from "next/link";
import { logout } from "@/lib/actions";
import { requireUser } from "@/lib/auth";
import { euro } from "@/lib/format";
import { getWatches } from "@/lib/queries";

export const metadata = { title: "Watches" };

export default async function WatchesPage() {
  const user = await requireUser();
  const watches = await getWatches(user.id);
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-xl font-semibold">Watches</h1>
        <div className="flex flex-wrap gap-2">
          <Link className="btn" href="/watches/new?mode=tunisia">New Tunisia watch</Link>
          <Link className="btn" href="/watches/new?mode=explore">New Explore watch</Link>
        </div>
      </div>
      {watches.length === 0 && <p className="text-muted">No watches yet. Create one to start tracking prices.</p>}
      <ul className="card divide-y divide-line">
        {watches.map((w) => (
          <li key={w.id}>
            <Link href={`/watches/${w.id}`} className="flex flex-wrap items-center justify-between gap-2 p-4 hover:bg-sunken">
              <span>
                <span className="font-medium">{w.name}</span>
                <span className="block text-sm text-muted">
                  {w.origins.join(", ")} → {w.dests?.join(", ") ?? "anywhere"} · max {euro(w.max_price_eur)}
                  {w.max_vacation_days !== null && ` · max ${w.max_vacation_days} vacation days`}
                </span>
              </span>
              <span className="flex gap-1">
                <span className="tag">{w.mode === "tunisia" ? "Tunisia" : "Explore"}</span>
                {!w.active && <span className="tag">off</span>}
                {w.active && !w.alerts_enabled && <span className="tag">no alerts</span>}
              </span>
            </Link>
          </li>
        ))}
      </ul>
      <form action={logout} className="sm:hidden"><button className="btn">Log out</button></form>
    </div>
  );
}
