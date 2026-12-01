import Link from "next/link";
import { notFound } from "next/navigation";
import { Left } from "@/components/icons";
import { RefreshButton } from "@/components/refresh-button";
import { WatchEditor } from "@/components/watch-editor";
import { requireUser } from "@/lib/auth";
import type { Search } from "@/lib/filters";
import { getOrigins, getWatch } from "@/lib/queries";
import { MODE_NAMES, newWatch, type WatchInput } from "@/lib/watch-schema";

export const metadata = { title: "Watch" };

export default async function WatchPage({ params, searchParams }: { params: Promise<{ id: string }>; searchParams: Promise<Search> }) {
  const user = await requireUser();
  const { id } = await params;
  const search = await searchParams;
  const origins = await getOrigins();
  let initial: WatchInput;
  let watchId: number | null = null;
  if (id === "new") {
    initial = newWatch(search.mode === "explore" || search.mode === "world" ? search.mode : "tunisia");
  } else {
    const watch = /^\d{1,9}$/.test(id) ? await getWatch(user.id, Number(id)) : null;
    if (!watch) notFound();
    const { id: found, ...rest } = watch;
    watchId = found;
    initial = rest;
  }
  return (
    <div className="mx-auto max-w-5xl">
      <Link className="link mt-3" href="/watches"><Left className="-ml-1.5" />All watches</Link>
      <div className="flex flex-wrap items-center justify-between gap-3 pb-2">
        <h1 className="text-2xl font-semibold tracking-tight min-[720px]:text-[1.75rem]">{watchId ? initial.name : `New ${MODE_NAMES[initial.mode]} watch`}</h1>
        {watchId && <RefreshButton mode="recompute" className="btn btn-sm">Recompute</RefreshButton>}
      </div>
      {search.saved && <p role="status" className="mt-2 text-sm text-good">Created. Prices for new routes appear over the next runs.</p>}
      <WatchEditor id={watchId} initial={initial} origins={origins} />
    </div>
  );
}
