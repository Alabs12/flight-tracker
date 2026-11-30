import "server-only";
import { cache } from "react";
import { sql } from "./db";
import type { Filters } from "./filters";
import { mergeSeries, type Point, type Series } from "./history";
import type { Airport, Fare, Trip, Watch } from "./types";

const watchColumns = () => sql()`
  id, name, mode, origins, dests, date_from::text, date_to::text, nights_min, nights_max, patterns,
  max_vacation_days::float8, max_price_eur::float8, max_price_by_origin, max_stops, max_stopover_hours,
  interesting_dests, alerts_enabled, active`;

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
  const rows = await sql()<Airport[]>`SELECT iata, city, country, country_code, lat, lon FROM airports`;
  return Object.fromEntries(rows.map((r) => [r.iata, r]));
});

export async function getOrigins(): Promise<{ iata: string; city: string; origin_group: string; after_work: string; half_day: string }[]> {
  return sql()`
    SELECT a.iata, a.city, COALESCE(a.origin_group, 'core') AS origin_group,
           to_char(s.after_work_dep, 'HH24:MI') AS after_work, to_char(s.half_day_dep, 'HH24:MI') AS half_day
    FROM origin_settings s JOIN airports a USING (iata) ORDER BY origin_group, a.iata`;
}

/** Without an explicit max price the watch's own limits apply (also the stricter ones of "only if cheap"
 * origins), except for a chosen day or map place: tapping a dear one must show its trips. */
function priceCondition(f: Filters) {
  if (f.maxPrice !== null) return sql()`AND t.total_eur <= ${f.maxPrice}`;
  return f.date || f.place ? sql()`` : sql()`AND t.total_eur <= t.max_allowed_eur`;
}

function conditions(watchId: number, f: Filters, skip: { date?: boolean; price?: boolean; place?: boolean } = {}) {
  const s = sql();
  return s`
    t.watch_id = ${watchId} AND t.out_date >= (now() AT TIME ZONE 'Europe/Berlin')::date
    ${f.origins.length ? s`AND t.origin = ANY(${f.origins}) AND t.return_to = ANY(${f.origins})` : s``}
    ${f.dests.length ? s`AND (t.dest_in = ANY(${f.dests}) OR t.dest_out = ANY(${f.dests}))` : s``}
    ${f.countries.length ? s`AND t.dest_in IN (SELECT iata FROM airports WHERE country_code = ANY(${f.countries}))` : s``}
    ${f.patterns.length ? s`AND t.pattern = ANY(${f.patterns})` : s``}
    ${f.nightsMin !== null ? s`AND t.nights >= ${f.nightsMin}` : s``}
    ${f.nightsMax !== null ? s`AND t.nights <= ${f.nightsMax}` : s``}
    ${f.maxVacation !== null ? s`AND t.vacation_days <= ${f.maxVacation}` : s``}
    ${f.place && !skip.place ? s`AND (t.dest_in = ${f.place} OR t.dest_out = ${f.place})` : s``}
    ${skip.price ? s`` : priceCondition(f)}
    ${f.stops === "direct" ? s`AND t.stops = 0` : s``}
    ${f.date && !skip.date ? s`AND t.out_date = ${f.date}` : s``}`;
}

const tripColumns = () => sql()`
  t.watch_id, t.trip_key, t.vacation_days::float8, t.vacation_estimated, t.origin, t.dest_in, t.dest_out, t.return_to,
  t.out_date::text, t.ret_date::text, t.nights, t.pattern, t.total_eur::float8 AS total,
  t.max_allowed_eur::float8 AS max_allowed, t.open_jaw, t.self_transfer, t.stops,
  t.out_fare_ids::int[] AS out_ids, t.ret_fare_ids::int[] AS ret_ids, t.warnings`;

export async function getTrips(watchId: number, f: Filters, limit: number): Promise<{ trips: Trip[]; total: number }> {
  const where = conditions(watchId, f);
  const [trips, [count]] = await Promise.all([
    sql()<Trip[]>`SELECT ${tripColumns()} FROM trip_cache t WHERE ${where} ORDER BY t.total_eur, t.vacation_days, t.out_date LIMIT ${limit}`,
    sql()`SELECT count(*)::int AS n FROM trip_cache t WHERE ${conditions(watchId, f)}`,
  ]);
  return { trips, total: count.n };
}

export async function getHeatmap(watchId: number, f: Filters): Promise<{ date: string; price: number; n: number }[]> {
  return sql()`
    SELECT t.out_date::text AS date, min(t.total_eur)::float8 AS price, count(*)::int AS n
    FROM trip_cache t WHERE ${conditions(watchId, f, { date: true, price: true })} GROUP BY 1 ORDER BY 1`;
}

/** The cheapest trip under the current filters, whatever it costs. */
export async function getCheapest(watchId: number, f: Filters): Promise<Trip | null> {
  const [trip] = await sql()<Trip[]>`
    SELECT ${tripColumns()} FROM trip_cache t WHERE ${conditions(watchId, f, { price: true })} ORDER BY t.total_eur, t.vacation_days, t.out_date LIMIT 1`;
  return trip ?? null;
}

/** Cheapest trip per destination, for the map: also those above the limit (grey), unless a max price is typed in. */
export async function getDestinations(watchId: number, f: Filters): Promise<{ dest: string; price: number; max: number; n: number }[]> {
  return sql()`
    SELECT DISTINCT ON (t.dest_in) t.dest_in AS dest, t.total_eur::float8 AS price, t.max_allowed_eur::float8 AS max,
           (count(*) OVER (PARTITION BY t.dest_in))::int AS n
    FROM trip_cache t WHERE ${conditions(watchId, f, { place: true, price: f.maxPrice === null })}
    ORDER BY t.dest_in, t.total_eur`;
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

export async function getTripOptions(watchId: number): Promise<{ patterns: string[]; countries: { code: string; name: string }[] }> {
  const [patterns, countries] = await Promise.all([
    sql()`SELECT DISTINCT pattern FROM trip_cache WHERE watch_id = ${watchId} AND pattern <> '' ORDER BY 1`,
    sql()`SELECT DISTINCT a.country_code AS code, a.country AS name FROM trip_cache t JOIN airports a ON a.iata = t.dest_in
          WHERE t.watch_id = ${watchId} ORDER BY 2`,
  ]);
  return { patterns: patterns.map((r) => r.pattern), countries: countries.map((r) => ({ code: r.code, name: r.name })) };
}

export async function getFares(ids: number[]): Promise<Record<number, Fare>> {
  if (!ids.length) return {};
  const rows = await sql()<Fare[]>`
    SELECT id::int, origin, dest, dep_date::text, dep_time::text, dep_not_before::text, arr_date::text, arr_time::text,
           arr_estimated, carrier, flight_no, stops, via, separate_tickets, price_eur::float8 AS price, bag_label, source, booking_url, last_seen,
           (SELECT COALESCE(jsonb_agg(jsonb_build_object('source', s.source, 'price', s.price) ORDER BY s.price, s.source), '[]')
            FROM (SELECT g.source, min(g.price_eur)::float8 AS price FROM fares g
                  WHERE g.active AND (g.id = f.id OR g.group_id = f.group_id) GROUP BY g.source) s) AS sources
    FROM fares f WHERE id = ANY(${[...new Set(ids)]}::bigint[])`;
  return Object.fromEntries(rows.map((r) => [r.id, r]));
}

export async function getTripVariants(userId: number, watchId: number, key: string): Promise<Trip[]> {
  return sql()<Trip[]>`
    SELECT ${tripColumns()} FROM trip_cache t JOIN watches w ON w.id = t.watch_id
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
