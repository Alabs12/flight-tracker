import Link from "next/link";
import { notFound } from "next/navigation";
import { RefreshButton } from "@/components/refresh-button";
import { WatchEditor } from "@/components/watch-editor";
import { requireUser } from "@/lib/auth";
import type { Search } from "@/lib/filters";
import { getOrigins, getWatch } from "@/lib/queries";
import { newWatch, type WatchInput } from "@/lib/watch-schema";

export const metadata = { title: "Watch" };

export default async function WatchPage({ params, searchParams }: { params: Promise<{ id: string }>; searchParams: Promise<Search> }) {
  const user = await requireUser();
  const { id } = await params;
  const search = await searchParams;
  const origins = await getOrigins();
  let initial: WatchInput;
  let watchId: number | null = null;
  if (id === "new") {
    initial = newWatch(search.mode === "explore" ? "explore" : "tunisia");
  } else {
    const watch = /^\d{1,9}$/.test(id) ? await getWatch(user.id, Number(id)) : null;
    if (!watch) notFound();
    const { id: found, ...rest } = watch;
    watchId = found;
    initial = rest;
  }
  return (
    <div className="space-y-4">
      <Link className="text-sm text-muted underline" href="/watches">All watches</Link>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-xl font-semibold">{watchId ? initial.name : `New ${initial.mode === "tunisia" ? "Tunisia" : "Explore"} watch`}</h1>
        {watchId && <RefreshButton mode="recompute" label="Recompute results" />}
      </div>
      {search.saved && <p role="status" className="rounded-lg bg-accent-soft px-3 py-2 text-sm">Created. Prices for new routes appear over the next runs.</p>}
      <WatchEditor id={watchId} initial={initial} origins={origins} />
    </div>
  );
}
