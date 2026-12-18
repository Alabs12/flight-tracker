import "server-only";
import { sql } from "./db";
import { metered } from "./egress";
import { mergeSeries, type Point, type Series } from "./history";
import type { SearchTrip } from "./search";
import type { Airport, Fare, Place, Trip, Watch } from "./types";
import { decodeFares, decodeTrips } from "./wire";

// Every read is counted (egress.ts): Neon's free plan includes 5 GB a month of what the database sends.

const watchColumns = () => sql()`
  id, name, mode, origins, dests, date_from::text, date_to::text, nights_min, nights_max, patterns,
  max_vacation_days::float8, max_price_eur::float8, max_price_by_origin, max_stops, max_stopover_hours,
  interesting_dests, bands, far_origins, alert_below_eur::float8, alerts_enabled, active`;

export async function getWatches(userId: number, mode?: Watch["mode"]): Promise<Watch[]> {
  return metered(
    await sql()<Watch[]>`
      SELECT ${watchColumns()} FROM watches
      WHERE owner = ${userId} ${mode ? sql()`AND mode = ${mode} AND active` : sql()``} ORDER BY mode DESC, id`,
  );
}

export async function getWatch(userId: number, id: number): Promise<Watch | null> {
  const [row] = metered(await sql()<Watch[]>`SELECT ${watchColumns()} FROM watches WHERE owner = ${userId} AND id = ${id}`);
  return row ?? null;
}

/** The airports a page names, not all of them. */
export async function getAirports(codes: Iterable<string>): Promise<Record<string, Airport>> {
  const wanted = [...new Set(codes)];
  if (!wanted.length) return {};
  const rows = metered(await sql()<Airport[]>`SELECT iata, city, country, country_code, lat, lon, tz, metro FROM airports WHERE iata = ANY(${wanted})`);
  return Object.fromEntries(rows.map((r) => [r.iata, r]));
}

type Origin = { iata: string; city: string; origin_group: string; after_work: string; half_day: string };

export async function getOrigins(): Promise<Origin[]> {
  return metered(
    await sql()<Origin[]>`
      SELECT a.iata, a.city, COALESCE(a.origin_group, 'core') AS origin_group,
             to_char(s.after_work_dep, 'HH24:MI') AS after_work, to_char(s.half_day_dep, 'HH24:MI') AS half_day
      FROM origin_settings s JOIN airports a USING (iata) ORDER BY origin_group, a.iata`,
  );
}

/**
 * One trip as text (wire.ts `decodeTrips`): fields split by chr(31), lists by chr(29). Airports and dates are in the key;
 * a sweep price keeps only its times and prices. A NULL never reaches concat_ws, which would drop it.
 */
const TRIP_TEXT = () => sql()`
  concat_ws(chr(31), t.trip_key, t.vacation_days, t.vacation_estimated::int, t.pattern, t.total_eur, t.max_allowed_eur, t.self_transfer::int, t.stops,
    array_to_string(t.out_fare_ids, ','), array_to_string(t.ret_fare_ids, ','), array_to_string(t.warnings, chr(29)), t.kind, t.band,
    CASE WHEN t.offer IS NULL THEN '' ELSE concat_ws(chr(29),
      COALESCE(t.offer->0->>'dep_time', ''), COALESCE(t.offer->0->>'arr_date', ''), COALESCE(t.offer->0->>'arr_time', ''), t.offer->0->>'price',
      COALESCE(t.offer->1->>'dep_time', ''), COALESCE(t.offer->1->>'arr_date', ''), COALESCE(t.offer->1->>'arr_time', ''), t.offer->1->>'price') END,
    COALESCE(t.expected_eur::text, ''), COALESCE(t.deal_pct::text, ''), COALESCE(t.deal_score::text, ''), t.deal_label, t.bridge)`;

/** Every upcoming trip a watch shows (at most max_cached_trips, 6000; World 4000). The page filters them itself. */
export async function getTrips(watchId: number): Promise<SearchTrip[]> {
  const [row] = metered(
    await sql()<{ rows: string | null }[]>`
      SELECT string_agg(${TRIP_TEXT()}, chr(30) ORDER BY t.total_eur, t.vacation_days, t.out_date) AS rows FROM trip_cache t
      WHERE t.watch_id = ${watchId} AND t.shown AND t.out_date >= (now() AT TIME ZONE 'Europe/Berlin')::date`,
  );
  return decodeTrips(row.rows);
}

/** Cheapest trip and number of trips within the limit, per watch. */
export async function getWatchBests(userId: number): Promise<Record<number, { price: number; max: number; n: number }>> {
  const rows = metered(
    await sql()`
      SELECT DISTINCT ON (t.watch_id) t.watch_id AS id, t.total_eur::float8 AS price, t.max_allowed_eur::float8 AS max,
             (count(*) FILTER (WHERE t.total_eur <= t.max_allowed_eur) OVER (PARTITION BY t.watch_id))::int AS n
      FROM trip_cache t JOIN watches w ON w.id = t.watch_id
      WHERE w.owner = ${userId} AND t.shown AND t.out_date >= (now() AT TIME ZONE 'Europe/Berlin')::date ORDER BY t.watch_id, t.total_eur`,
  );
  return Object.fromEntries(rows.map((r) => [r.id, { price: r.price, max: r.max, n: r.n }]));
}

/** The link a source builds from route and day (wire.ts `STANDARD_LINKS`): such a link travels as "~". Anything else is sent whole. */
const STANDARD_LINK = () => sql()`
  CASE f.source
    WHEN 'ryanair' THEN 'https://www.ryanair.com/gb/en/trip/flights/select?adults=1&teens=0&children=0&infants=0&dateOut=' || to_char(f.dep_date, 'YYYY-MM-DD')
                        || '&isConnectedFlight=false&isReturn=false&discount=0&originIata=' || f.origin || '&destinationIata=' || f.dest
    WHEN 'wizz' THEN 'https://www.wizzair.com/en-gb/booking/select-flight/' || f.origin || '/' || f.dest || '/' || to_char(f.dep_date, 'YYYY-MM-DD') || '/null/1/0/0/null'
    WHEN 'kiwi' THEN 'https://www.kiwi.com/deep?from=' || f.origin || '&to=' || f.dest || '&departure=' || to_char(f.dep_date, 'YYYY-MM-DD') || '&lang=en'
    WHEN 'tunisair' THEN 'https://flights.tunisair.com/en/' || f.origin || '-' || f.dest || '/R'
    WHEN 'volotea' THEN 'https://www.volotea.com/en/'
  END`;

/** One fare as text (wire.ts `decodeFares`), with the price of every source of the same flight. */
export async function getFares(ids: number[]): Promise<Record<number, Fare>> {
  if (!ids.length) return {};
  const [row] = metered(
    await sql()<{ rows: string | null }[]>`
      SELECT string_agg(concat_ws(chr(31),
               f.id, f.origin, f.dest, f.dep_date, COALESCE(f.dep_time::text, ''), COALESCE(f.dep_not_before::text, ''), COALESCE(f.arr_date::text, ''),
               COALESCE(f.arr_time::text, ''), f.arr_estimated::int, f.carrier, f.flight_no, f.stops, array_to_string(f.via, ','), f.separate_tickets::int,
               f.price_eur, f.bag_label, f.source, CASE WHEN f.booking_url = ${STANDARD_LINK()} THEN '~' ELSE f.booking_url END,
               floor(extract(epoch FROM f.last_seen) * 1000)::bigint, (f.bundle IS NOT NULL)::int, COALESCE(f.duration_min::text, ''),
               (SELECT COALESCE(string_agg(s.source || ':' || s.price, chr(29) ORDER BY s.price, s.source), '')
                FROM (SELECT g.source, min(g.price_eur) AS price FROM fares g
                      WHERE g.active AND (g.id = f.id OR g.group_id = f.group_id) GROUP BY g.source) s)), chr(30)) AS rows
      FROM fares f WHERE id = ANY(${[...new Set(ids)]}::bigint[])`,
  );
  return Object.fromEntries(decodeFares(row.rows).map((f) => [f.id, f]));
}

export async function getTripVariants(userId: number, watchId: number, key: string): Promise<Trip[]> {
  const [row] = metered(
    await sql()<{ rows: string | null }[]>`
      SELECT string_agg(${TRIP_TEXT()}, chr(30) ORDER BY t.total_eur) AS rows FROM trip_cache t JOIN watches w ON w.id = t.watch_id
      WHERE w.owner = ${userId} AND t.watch_id = ${watchId} AND t.trip_key = ${key} AND t.shown`,
  );
  return decodeTrips(row.rows).map((t) => ({ watch_id: watchId, ...t }));
}

/** Price history of the flight behind each fare: the cheapest of all sources at any moment. One row per source's fare, its points as [ms, price]. */
export async function getHistory(ids: number[]): Promise<Record<number, Point[]>> {
  const rows = metered(
    await sql()<{ asked: number; active: boolean; end: number; points: [number, number][] }[]>`
      SELECT f.id::int AS asked, x.active, floor(extract(epoch FROM x.last_seen) * 1000)::float8 AS end,
             json_agg(json_build_array(floor(extract(epoch FROM h.seen_at) * 1000)::bigint, h.price_eur) ORDER BY h.seen_at) AS points
      FROM fares f JOIN fares x ON x.id = f.id OR x.group_id = f.group_id JOIN fare_history h ON h.fare_id = x.id
      WHERE f.id = ANY(${ids}::bigint[]) GROUP BY f.id, x.id, x.active, x.last_seen ORDER BY f.id, min(h.seen_at), x.id`,
  );
  const series: Record<number, Series[]> = {};
  for (const r of rows) (series[r.asked] ??= []).push({ points: r.points.map(([t, price]) => ({ t, price })), end: r.active ? null : r.end });
  return Object.fromEntries(Object.entries(series).map(([asked, parts]) => [asked, mergeSeries(parts)]));
}

export async function getAlertsFor(watchId: number, key: string): Promise<{ reason: string; price: number; sent_at: Date }[]> {
  return metered(
    await sql()<{ reason: string; price: number; sent_at: Date }[]>`
      SELECT reason, price_eur::float8 AS price, sent_at FROM alerts_sent
      WHERE watch_id = ${watchId} AND trip_key = ${key} ORDER BY sent_at DESC LIMIT 10`,
  );
}

export async function getLastRun(): Promise<{ finished_at: Date | null; status: string } | null> {
  const [row] = metered(await sql()`SELECT finished_at, status FROM runs WHERE source = 'total' ORDER BY started_at DESC LIMIT 1`);
  return row ? { finished_at: row.finished_at, status: row.status } : null;
}

export async function getAppSettings(): Promise<Record<string, unknown>> {
  const rows = metered(await sql()`SELECT key, value FROM app_settings`);
  return Object.fromEntries(rows.map((r) => [r.key, r.value]));
}

export type Run = {
  id: number; run_group: string; kind: string; trigger: string; source: string; started_at: Date; finished_at: Date | null;
  status: string; requests: number; errors: number; tasks_done: number; tasks_due: number; fares_seen: number;
  fares_changed: number; alerts: number; notes: string; worker: string; egress_bytes: number;
};

export async function getRuns(groups: number): Promise<Run[]> {
  return metered(
    await sql()<Run[]>`
      SELECT id::int, run_group::text, kind, trigger, source, started_at, finished_at, status, requests, errors, tasks_done, tasks_due,
             fares_seen, fares_changed, alerts, notes, worker, egress_bytes::float8
      FROM runs WHERE run_group IN (SELECT run_group FROM runs WHERE source = 'total' ORDER BY started_at DESC LIMIT ${groups})
      ORDER BY started_at DESC, id`,
  );
}

/** Only asked for when the repository has a minutes limit (a private one). */
export async function getMonthRuns(): Promise<{ startedAt: Date; finishedAt: Date | null }[]> {
  return metered(
    await sql()<{ startedAt: Date; finishedAt: Date | null }[]>`
      SELECT started_at AS "startedAt", finished_at AS "finishedAt" FROM runs
      WHERE source = 'total' AND trigger IN ('schedule', 'workflow_dispatch') AND started_at >= date_trunc('month', now())`,
  );
}

export async function getSourceHealth(): Promise<{ source: string; fail_streak: number; last_ok_at: Date | null; last_error: string }[]> {
  return metered(await sql()<{ source: string; fail_streak: number; last_ok_at: Date | null; last_error: string }[]>`SELECT source, fail_streak, last_ok_at, last_error FROM source_health WHERE source NOT IN ('neon', 'egress') ORDER BY source`);
}

export type WorkerRow = { name: string; kind: string; sources: string[]; interval_min: number | null; last_seen: Date; last_run: Date | null; last_status: string };

export async function getWorkers(): Promise<WorkerRow[]> {
  return metered(await sql()<WorkerRow[]>`SELECT name, kind, sources, interval_min, last_seen, last_run, last_status FROM workers WHERE kind <> 'local' ORDER BY kind, name`);
}

/** Same SQL function the fetcher's guard uses (db/migrations/002). */
export async function getNeonEstimate(cu: number, idleMinutes: number, otherHours: number): Promise<{ used: number; projected: number }> {
  const [row] = metered(await sql()`SELECT used::float8, projected::float8 FROM neon_estimate(now(), ${cu}::numeric, ${idleMinutes}::int, ${otherHours}::numeric)`);
  return { used: row.used ?? 0, projected: row.projected ?? 0 };
}

/** Bytes the database sent this month (UTC), measured by the fetcher and the app; same function as the fetcher's guard (db/migrations/007). */
export async function getEgress(): Promise<{ used: number; projected: number; app: number }> {
  const [row] = metered(
    await sql()`
      SELECT e.used::float8, e.projected::float8,
             (SELECT COALESCE(sum(bytes), 0)::float8 FROM egress_daily WHERE reader = 'web' AND day >= date_trunc('month', now() AT TIME ZONE 'UTC')::date) AS app
      FROM egress_estimate(now()) e`,
  );
  return { used: row.used ?? 0, projected: row.projected ?? 0, app: row.app ?? 0 };
}

export async function getDbStats(): Promise<{ mb: number; fares: number; history: number; routes: number; activeRoutes: number }> {
  const [row] = metered(await sql()`
    SELECT (pg_database_size(current_database()) / 1048576.0)::float8 AS mb,
           (SELECT count(*)::int FROM fares WHERE active AND dep_date >= current_date) AS fares,
           (SELECT count(*)::int FROM fare_history) AS history,
           (SELECT count(*)::int FROM routes) AS routes,
           (SELECT count(*)::int FROM routes WHERE status = 'active') AS "activeRoutes"`);
  return { mb: row.mb, fares: row.fares, history: row.history, routes: row.routes, activeRoutes: row.activeRoutes };
}

type UserRow = { id: number; name: string; chat: string | null; isOwner: boolean; active: boolean; hasPassword: boolean };

export async function getUsers(): Promise<UserRow[]> {
  return metered(
    await sql()<UserRow[]>`
      SELECT id, name, telegram_chat_id AS chat, is_owner AS "isOwner", active, password_hash IS NOT NULL AS "hasPassword"
      FROM users ORDER BY id`,
  );
}

/** Every city we know, origins excluded: what can be marked as visited. */
export async function getPlaces(): Promise<Place[]> {
  return metered(
    await sql()<Place[]>`
      SELECT metro, min(coalesce(metro_city, city)) AS city, min(country) AS country, min(country_code) AS cc,
             avg(lat)::float8 AS lat, avg(lon)::float8 AS lon, array_agg(iata::text ORDER BY iata) AS airports
      FROM airports
      WHERE metro NOT IN (SELECT metro FROM airports WHERE is_origin)
      GROUP BY metro ORDER BY 2`,
  );
}

/** Metro keys this person has been to. */
export async function getVisited(userId: number): Promise<string[]> {
  const rows = metered(await sql()<{ metro: string }[]>`SELECT metro FROM visited WHERE owner = ${userId} ORDER BY metro`);
  return rows.map((r) => r.metro);
}
