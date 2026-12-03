import "server-only";
import { cache } from "react";
import { sql } from "./db";
import { mergeSeries, type Point, type Series } from "./history";
import type { SearchTrip } from "./search";
import type { Airport, Fare, Place, Trip, Watch } from "./types";

const watchColumns = () => sql()`
  id, name, mode, origins, dests, date_from::text, date_to::text, nights_min, nights_max, patterns,
  max_vacation_days::float8, max_price_eur::float8, max_price_by_origin, max_stops, max_stopover_hours,
  interesting_dests, bands, far_origins, alert_below_eur::float8, alerts_enabled, active`;

export async function getWatches(userId: number, mode?: Watch["mode"]): Promise<Watch[]> {
  return sql()<Watch[]>`
    SELECT ${watchColumns()} FROM watches
    WHERE owner = ${userId} ${mode ? sql()`AND mode = ${mode} AND active` : sql()``} ORDER BY mode DESC, id`;
}

export async function getWatch(userId: number, id: number): Promise<Watch | null> {
  const [row] = await sql()<Watch[]>`SELECT ${watchColumns()} FROM watches WHERE owner = ${userId} AND id = ${id}`;
  return row ?? null;
}

export const getAirports = cache(async (): Promise<Record<string, Airport>> => {
  const rows = await sql()<Airport[]>`SELECT iata, city, country, country_code, lat, lon, tz, metro FROM airports`;
  return Object.fromEntries(rows.map((r) => [r.iata, r]));
});

export async function getOrigins(): Promise<{ iata: string; city: string; origin_group: string; after_work: string; half_day: string }[]> {
  return sql()`
    SELECT a.iata, a.city, COALESCE(a.origin_group, 'core') AS origin_group,
           to_char(s.after_work_dep, 'HH24:MI') AS after_work, to_char(s.half_day_dep, 'HH24:MI') AS half_day
    FROM origin_settings s JOIN airports a USING (iata) ORDER BY origin_group, a.iata`;
}

const tripColumns = () => sql()`
  t.trip_key, t.vacation_days::float8, t.vacation_estimated, t.origin, t.dest_in, t.dest_out, t.return_to,
  t.out_date::text, t.ret_date::text, t.nights, t.pattern, t.total_eur::float8 AS total,
  t.max_allowed_eur::float8 AS max_allowed, t.open_jaw, t.self_transfer, t.stops,
  t.out_fare_ids::int[] AS out_ids, t.ret_fare_ids::int[] AS ret_ids, t.warnings,
  t.kind, t.band, t.offer, t.expected_eur::float8 AS expected, t.deal_pct::float8, t.deal_score::float8, t.deal_label, t.bridge`;

/** Every upcoming trip of a watch (at most max_cached_trips, 6000). The page filters them itself. */
export async function getTrips(watchId: number): Promise<SearchTrip[]> {
  return sql()<SearchTrip[]>`
    SELECT ${tripColumns()} FROM trip_cache t
    WHERE t.watch_id = ${watchId} AND t.out_date >= (now() AT TIME ZONE 'Europe/Berlin')::date ORDER BY t.total_eur, t.vacation_days, t.out_date`;
}

/** Cheapest trip and number of trips within the limit, per watch. */
export async function getWatchBests(userId: number): Promise<Record<number, { price: number; max: number; n: number }>> {
  const rows = await sql()`
    SELECT DISTINCT ON (t.watch_id) t.watch_id AS id, t.total_eur::float8 AS price, t.max_allowed_eur::float8 AS max,
           (count(*) FILTER (WHERE t.total_eur <= t.max_allowed_eur) OVER (PARTITION BY t.watch_id))::int AS n
    FROM trip_cache t JOIN watches w ON w.id = t.watch_id
    WHERE w.owner = ${userId} AND t.out_date >= (now() AT TIME ZONE 'Europe/Berlin')::date ORDER BY t.watch_id, t.total_eur`;
  return Object.fromEntries(rows.map((r) => [r.id, { price: r.price, max: r.max, n: r.n }]));
}

export async function getFares(ids: number[]): Promise<Record<number, Fare>> {
  if (!ids.length) return {};
  const rows = await sql()<Fare[]>`
    SELECT id::int, origin, dest, dep_date::text, dep_time::text, dep_not_before::text, arr_date::text, arr_time::text,
           arr_estimated, carrier, flight_no, stops, via, separate_tickets, price_eur::float8 AS price, bag_label, source, booking_url, last_seen,
           bundle IS NOT NULL AS bundle, duration_min,
           (SELECT COALESCE(jsonb_agg(jsonb_build_object('source', s.source, 'price', s.price) ORDER BY s.price, s.source), '[]')
            FROM (SELECT g.source, min(g.price_eur)::float8 AS price FROM fares g
                  WHERE g.active AND (g.id = f.id OR g.group_id = f.group_id) GROUP BY g.source) s) AS sources
    FROM fares f WHERE id = ANY(${[...new Set(ids)]}::bigint[])`;
  return Object.fromEntries(rows.map((r) => [r.id, r]));
}

export async function getTripVariants(userId: number, watchId: number, key: string): Promise<Trip[]> {
  return sql()<Trip[]>`
    SELECT t.watch_id, ${tripColumns()} FROM trip_cache t JOIN watches w ON w.id = t.watch_id
    WHERE w.owner = ${userId} AND t.watch_id = ${watchId} AND t.trip_key = ${key} ORDER BY t.total_eur`;
}

/** Price history of the flight behind each fare: the cheapest of all sources at any moment. */
export async function getHistory(ids: number[]): Promise<Record<number, Point[]>> {
  const rows = await sql()`
    SELECT f.id::int AS asked, x.id::int AS id, x.active, x.last_seen, h.seen_at, h.price_eur::float8 AS price
    FROM fares f JOIN fares x ON x.id = f.id OR x.group_id = f.group_id JOIN fare_history h ON h.fare_id = x.id
    WHERE f.id = ANY(${ids}::bigint[]) ORDER BY h.seen_at`;
  const series: Record<number, Record<number, Series>> = {};
  for (const r of rows) {
    const s = ((series[r.asked] ??= {})[r.id] ??= { points: [], end: r.active ? null : new Date(r.last_seen).getTime() });
    s.points.push({ t: new Date(r.seen_at).getTime(), price: r.price });
  }
  return Object.fromEntries(Object.entries(series).map(([asked, parts]) => [asked, mergeSeries(Object.values(parts))]));
}

export async function getAlertsFor(watchId: number, key: string): Promise<{ reason: string; price: number; sent_at: Date }[]> {
  return sql()`
    SELECT reason, price_eur::float8 AS price, sent_at FROM alerts_sent
    WHERE watch_id = ${watchId} AND trip_key = ${key} ORDER BY sent_at DESC LIMIT 10`;
}

export async function getLastRun(): Promise<{ finished_at: Date | null; status: string } | null> {
  const [row] = await sql()`SELECT finished_at, status FROM runs WHERE source = 'total' ORDER BY started_at DESC LIMIT 1`;
  return row ? { finished_at: row.finished_at, status: row.status } : null;
}

export async function getAppSettings(): Promise<Record<string, unknown>> {
  const rows = await sql()`SELECT key, value FROM app_settings`;
  return Object.fromEntries(rows.map((r) => [r.key, r.value]));
}

export type Run = {
  id: number; run_group: string; kind: string; trigger: string; source: string; started_at: Date; finished_at: Date | null;
  status: string; requests: number; errors: number; tasks_done: number; tasks_due: number; fares_seen: number;
  fares_changed: number; alerts: number; notes: string; worker: string;
};

export async function getRuns(groups: number): Promise<Run[]> {
  return sql()<Run[]>`
    SELECT id::int, run_group::text, kind, trigger, source, started_at, finished_at, status, requests, errors, tasks_done, tasks_due,
           fares_seen, fares_changed, alerts, notes, worker
    FROM runs WHERE run_group IN (SELECT run_group FROM runs WHERE source = 'total' ORDER BY started_at DESC LIMIT ${groups})
    ORDER BY started_at DESC, id`;
}

export async function getMonthRuns(): Promise<{ startedAt: Date; finishedAt: Date | null }[]> {
  return sql()`
    SELECT started_at AS "startedAt", finished_at AS "finishedAt" FROM runs
    WHERE source = 'total' AND trigger IN ('schedule', 'workflow_dispatch') AND started_at >= date_trunc('month', now())`;
}

export async function getSourceHealth(): Promise<{ source: string; fail_streak: number; last_ok_at: Date | null; last_error: string }[]> {
  return sql()`SELECT source, fail_streak, last_ok_at, last_error FROM source_health WHERE source <> 'neon' ORDER BY source`;
}

export type WorkerRow = { name: string; kind: string; sources: string[]; interval_min: number | null; last_seen: Date; last_run: Date | null; last_status: string };

export async function getWorkers(): Promise<WorkerRow[]> {
  return sql()<WorkerRow[]>`SELECT name, kind, sources, interval_min, last_seen, last_run, last_status FROM workers WHERE kind <> 'local' ORDER BY kind, name`;
}

/** Same SQL function the fetcher's guard uses (db/migrations/002). */
export async function getNeonEstimate(cu: number, idleMinutes: number, otherHours: number): Promise<{ used: number; projected: number }> {
  const [row] = await sql()`SELECT used::float8, projected::float8 FROM neon_estimate(now(), ${cu}::numeric, ${idleMinutes}::int, ${otherHours}::numeric)`;
  return { used: row.used ?? 0, projected: row.projected ?? 0 };
}

export async function getDbStats(): Promise<{ mb: number; fares: number; history: number; routes: number; activeRoutes: number }> {
  const [row] = await sql()`
    SELECT (pg_database_size(current_database()) / 1048576.0)::float8 AS mb,
           (SELECT count(*)::int FROM fares WHERE active AND dep_date >= current_date) AS fares,
           (SELECT count(*)::int FROM fare_history) AS history,
           (SELECT count(*)::int FROM routes) AS routes,
           (SELECT count(*)::int FROM routes WHERE status = 'active') AS "activeRoutes"`;
  return { mb: row.mb, fares: row.fares, history: row.history, routes: row.routes, activeRoutes: row.activeRoutes };
}

export async function getUsers(): Promise<{ id: number; name: string; chat: string | null; isOwner: boolean; active: boolean; hasPassword: boolean }[]> {
  return sql()`
    SELECT id, name, telegram_chat_id AS chat, is_owner AS "isOwner", active, password_hash IS NOT NULL AS "hasPassword"
    FROM users ORDER BY id`;
}

/** Every city we know, origins excluded: what can be marked as visited. */
export async function getPlaces(): Promise<Place[]> {
  return sql()<Place[]>`
    SELECT metro, min(coalesce(metro_city, city)) AS city, min(country) AS country, min(country_code) AS cc,
           avg(lat)::float8 AS lat, avg(lon)::float8 AS lon, array_agg(iata::text ORDER BY iata) AS airports
    FROM airports
    WHERE metro NOT IN (SELECT metro FROM airports WHERE is_origin)
    GROUP BY metro ORDER BY 2`;
}

/** Metro keys this person has been to. */
export async function getVisited(userId: number): Promise<string[]> {
  const rows = await sql()<{ metro: string }[]>`SELECT metro FROM visited WHERE owner = ${userId} ORDER BY metro`;
  return rows.map((r) => r.metro);
}
