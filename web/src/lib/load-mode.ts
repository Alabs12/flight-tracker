import "server-only";
import { requireUser } from "./auth";
import { parseFilters, type Search } from "./filters";
import { getAirports, getFares, getLastRun, getTrips, getWatches } from "./queries";

const PAGE = 100;

/** Everything both result pages share. */
export async function loadMode(mode: "tunisia" | "explore", search: Search) {
  const user = await requireUser();
  const filters = parseFilters(search);
  const watches = await getWatches(user.id, mode);
  const watch = watches.find((w) => w.id === filters.watch) ?? watches[0] ?? null;
  const more = Math.min(Math.max(1, Number([search.more ?? "1"].flat()[0]) || 1), 10);
  const [airports, lastRun] = await Promise.all([getAirports(), getLastRun()]);
  if (!watch) return { filters, watches, watch: null, trips: [], total: 0, fares: {}, airports, lastRun, more };
  const { trips, total } = await getTrips(watch.id, filters, PAGE * more);
  const fares = await getFares(trips.flatMap((t) => [...t.out_ids, ...t.ret_ids]));
  return { filters, watches, watch, trips, total, fares, airports, lastRun, more };
}
