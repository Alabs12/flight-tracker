-- Several fetchers (GitHub + laptop), fares merged across sources, Neon compute estimate.

-- ---------------------------------------------------------------------------------------------------
-- Task queue: fetch_state holds one row per task; a lease marks a task somebody is working on.
-- An expired lease counts as free, so the tasks of a crashed worker come back by themselves.
ALTER TABLE fetch_state
    ADD COLUMN lease_owner text,
    ADD COLUMN lease_until timestamptz;

CREATE TABLE workers (
    name         text PRIMARY KEY,
    kind         text NOT NULL DEFAULT 'worker' CHECK (kind IN ('worker', 'github', 'local')),
    sources      text[] NOT NULL DEFAULT '{}',
    interval_min int,                     -- NULL = started from outside (GitHub cron)
    last_seen    timestamptz NOT NULL DEFAULT now(),
    last_run     timestamptz,
    last_status  text NOT NULL DEFAULT ''
);

ALTER TABLE runs ADD COLUMN worker text NOT NULL DEFAULT '';

-- ---------------------------------------------------------------------------------------------------
-- The same flight seen by several sources is one fare: the rows stay (each source keeps its own price
-- history) and share a group_id. Readers take the cheapest row of a group.
--   flight_key: normalised flight number(s), e.g. RK4182 and FR4182 are the same Ryanair flight.
--   time_key:   carrier group + departure minute, for sources that do not tell flight numbers.

CREATE FUNCTION carrier_group(code text) RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT CASE upper(code) WHEN 'RK' THEN 'FR' WHEN 'RR' THEN 'FR' WHEN 'W4' THEN 'W6' WHEN 'W9' THEN 'W6' WHEN '5W' THEN 'W6'
                            WHEN 'EC' THEN 'U2' WHEN 'DS' THEN 'U2' ELSE upper(code) END
$$;

CREATE FUNCTION flight_key(flight_no text) RETURNS text LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT CASE WHEN flight_no = '' THEN NULL ELSE
        regexp_replace(regexp_replace(regexp_replace(regexp_replace(
            upper(regexp_replace(flight_no, '\s', '', 'g')),
            '(^|\+)(RK|RR)(?=[0-9])', '\1FR', 'g'),
            '(^|\+)(W4|W9|5W)(?=[0-9])', '\1W6', 'g'),
            '(^|\+)(EC|DS)(?=[0-9])', '\1U2', 'g'),
            '(^|\+)([A-Z0-9]{2})0+(?=[0-9])', '\1\2', 'g')
    END
$$;

ALTER TABLE fares
    ADD COLUMN separate_tickets boolean NOT NULL DEFAULT false,   -- connecting itinerary of several airlines (Kiwi)
    ADD COLUMN group_id bigint,                                   -- NULL = not merged yet
    ADD COLUMN flight_key text GENERATED ALWAYS AS (flight_key(flight_no)) STORED,
    ADD COLUMN time_key text GENERATED ALWAYS AS (
        CASE WHEN stops = 0 AND dep_time IS NOT NULL AND carrier <> ''
             THEN carrier_group(carrier) || '@' || (extract(hour FROM dep_time) * 60 + extract(minute FROM dep_time))::int END) STORED;
CREATE INDEX fares_group_idx ON fares (group_id);

-- Gives every upcoming fare the id of the oldest row of its flight. Runs on the server, so no fares travel.
CREATE FUNCTION merge_fares(from_date date) RETURNS integer LANGUAGE plpgsql AS $$
DECLARE changed integer;
BEGIN
    WITH base AS (
        SELECT id, origin, dest, dep_date, flight_key, time_key FROM fares WHERE dep_date >= from_date
    ), numbered AS (
        SELECT origin, dest, dep_date, time_key, min(flight_key) AS fk
        FROM base WHERE flight_key IS NOT NULL AND time_key IS NOT NULL GROUP BY 1, 2, 3, 4
    ), keyed AS (
        SELECT b.id, b.origin, b.dest, b.dep_date, COALESCE(b.flight_key, n.fk, b.time_key, '#' || b.id) AS k
        FROM base b LEFT JOIN numbered n USING (origin, dest, dep_date, time_key)
    ), grouped AS (
        SELECT id, min(id) OVER (PARTITION BY origin, dest, dep_date, k) AS g FROM keyed
    )
    UPDATE fares f SET group_id = g.g FROM grouped g WHERE f.id = g.id AND f.group_id IS DISTINCT FROM g.g;
    GET DIAGNOSTICS changed = ROW_COUNT;
    RETURN changed;
END $$;

-- ---------------------------------------------------------------------------------------------------
-- Estimated Neon compute. The database is awake while a run works plus `idle_minutes` (Neon suspends it
-- after 5 idle minutes); overlapping runs count once. Web visits are a flat allowance per day.
--   used:      CU-hours since the start of the month
--   projected: used + what the rest of the month costs at the pace of the last 7 days
CREATE FUNCTION neon_estimate(at timestamptz, cu numeric, idle_minutes int, other_hours_day numeric,
                              OUT used numeric, OUT projected numeric) LANGUAGE sql STABLE AS $$
    WITH bounds AS (
        SELECT date_trunc('month', at) AS m0, date_trunc('month', at) + interval '1 month' AS m1
    ), awake AS (
        SELECT range_agg(tstzrange(started_at, COALESCE(finished_at, started_at + interval '12 minutes')
                                               + make_interval(mins => idle_minutes))) AS r
        FROM runs WHERE source = 'total' AND started_at > at - interval '40 days' AND started_at <= at
    ), first_run AS (
        SELECT GREATEST(min(started_at), at - interval '7 days') AS f
        FROM runs WHERE source = 'total' AND started_at > at - interval '7 days' AND started_at <= at
    ), hours AS (
        SELECT COALESCE((SELECT sum(extract(epoch FROM upper(x) - lower(x))) / 3600
                         FROM unnest(awake.r * tstzmultirange(tstzrange(bounds.m0, at))) x), 0) AS month_h,
               COALESCE((SELECT sum(extract(epoch FROM upper(x) - lower(x))) / 3600
                         FROM unnest(awake.r * tstzmultirange(tstzrange(first_run.f, at))) x), 0)
                   -- at least one day, so that the first hours do not explode the projection
                   / GREATEST(extract(epoch FROM at - first_run.f) / 86400, 1) AS per_day,
               extract(epoch FROM at - bounds.m0) / 86400 AS days_gone,
               extract(epoch FROM bounds.m1 - at) / 86400 AS days_left
        FROM bounds, awake, first_run
    )
    SELECT round(((month_h + other_hours_day * days_gone) * cu)::numeric, 1),
           round(((month_h + other_hours_day * days_gone + (per_day + other_hours_day) * days_left) * cu)::numeric, 1)
    FROM hours
$$;

-- ---------------------------------------------------------------------------------------------------
-- Tunisair's own calendar. Candidates until it shows a price.
INSERT INTO routes (origin,dest,source,carrier,scope,status)
SELECT o, d, 'tunisair', 'TU', 'tunisia', 'candidate'
FROM (VALUES ('SXB','TUN'),('TUN','SXB'),('FRA','TUN'),('TUN','FRA'),('ZRH','TUN'),('TUN','ZRH')) v(o, d)
ON CONFLICT (origin, dest, source) DO NOTHING;
