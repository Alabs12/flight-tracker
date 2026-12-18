-- Network transfer (egress): Neon's free plan includes 5 GB a month of what the database sends back.
-- Measured per run and per day, budgeted, and trips are rebuilt only where their inputs changed (docs/DECISIONS.md 76 to 81).

-- ---------------------------------------------------------------------------------------------------
-- Measured bytes: per fetch run, and per day and reader for the monthly estimate.
ALTER TABLE runs ADD COLUMN egress_bytes bigint NOT NULL DEFAULT 0;

CREATE TABLE egress_daily (
    day     date NOT NULL,                -- UTC
    reader  text NOT NULL CHECK (reader IN ('fetcher', 'web')),
    bytes   bigint NOT NULL DEFAULT 0,
    queries int NOT NULL DEFAULT 0,
    PRIMARY KEY (day, reader)
);

-- used:      bytes since the start of the month (UTC)
-- projected: used + what the rest of the month costs at the pace of the last 7 days (at least one day of it)
CREATE FUNCTION egress_estimate(at timestamptz, OUT used bigint, OUT projected bigint) LANGUAGE sql STABLE AS $$
    WITH b AS (
        SELECT (at AT TIME ZONE 'UTC')::date AS today,
               date_trunc('month', at AT TIME ZONE 'UTC')::date AS m0,
               (date_trunc('month', at AT TIME ZONE 'UTC') + interval '1 month') AT TIME ZONE 'UTC' AS m1
    ), pace AS (
        SELECT COALESCE(sum(e.bytes), 0) AS week, min(e.day) AS first
        FROM egress_daily e, b WHERE e.day > b.today - 7 AND e.day <= b.today
    ), x AS (
        SELECT (SELECT COALESCE(sum(e.bytes), 0) FROM egress_daily e, b WHERE e.day >= b.m0 AND e.day <= b.today) AS used,
               pace.week / GREATEST(extract(epoch FROM at - (pace.first::timestamp AT TIME ZONE 'UTC')) / 86400, 1) AS per_day,
               GREATEST(extract(epoch FROM b.m1 - at) / 86400, 0) AS days_left
        FROM b, pace
    )
    SELECT used::bigint, (used + COALESCE(per_day, 0) * days_left)::bigint FROM x
$$;

-- ---------------------------------------------------------------------------------------------------
-- What the last trip rebuild was built from: one hash per leg, half of a return ticket (bundle) and sweep price.
-- The next rebuild compares on the server and loads only the destinations whose inputs changed.
CREATE TABLE trip_inputs (
    kind   char(1) NOT NULL CHECK (kind IN ('l', 'b', 'o')),
    id     text NOT NULL,                 -- fare id, or task_key/dest of a sweep price
    origin char(3) NOT NULL,
    dest   char(3) NOT NULL,
    h      bigint NOT NULL,
    PRIMARY KEY (kind, id)
);

CREATE TABLE trip_rebuild (
    id      int PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    full_at timestamptz,                  -- last rebuild of everything
    inputs  text NOT NULL DEFAULT '',     -- hash of the watches, settings and departure times that rebuild used
    pending boolean NOT NULL DEFAULT false -- a message was due last time: look again even when nothing changed
);

-- The caps of a watch (6,000 trips, World: 4,000 with every destination once) are applied here, so that a partial
-- rebuild ranks exactly as a full one. Trips beyond them stay, hidden, until others drop out.
ALTER TABLE trip_cache
    ADD COLUMN shown boolean NOT NULL DEFAULT true,
    ADD COLUMN rank_score float8,         -- World order: exact deal score plus the bridge boost
    ADD COLUMN deal_raw float8[];         -- exact pct, score, penalty and weight: messages are chosen from the stored trips
CREATE INDEX trip_cache_dest_idx ON trip_cache (watch_id, dest_in);
