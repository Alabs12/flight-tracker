-- World watch, return tickets, deal scores, one Telegram message per run.

-- ---------------------------------------------------------------------------------------------------
-- Watches
ALTER TABLE watches DROP CONSTRAINT watches_mode_check;
ALTER TABLE watches ADD CONSTRAINT watches_mode_check CHECK (mode IN ('tunisia', 'explore', 'world'));
ALTER TABLE watches
    ADD COLUMN bands jsonb NOT NULL DEFAULT '[]',        -- world: distance bands, see fetcher models.Band
    ADD COLUMN far_origins text[] NOT NULL DEFAULT '{}', -- world: extra origins for the last band
    ADD COLUMN alert_below_eur numeric(8, 2);            -- tunisia: message when price + vacation-day cost is at most this
UPDATE watches SET alert_below_eur = 80 WHERE mode = 'tunisia';

-- ---------------------------------------------------------------------------------------------------
-- Return tickets: two fares rows (out, back) sharing `bundle`, each with half of the price. They are only
-- sold together, so they never mix with other legs and never merge with the one-way price of a flight.
ALTER TABLE fares
    ADD COLUMN bundle text,
    ADD COLUMN duration_min int,
    ADD COLUMN overnight_layover boolean NOT NULL DEFAULT false;
CREATE INDEX fares_bundle_idx ON fares (bundle) WHERE bundle IS NOT NULL;

CREATE OR REPLACE FUNCTION merge_fares(from_date date) RETURNS integer LANGUAGE plpgsql AS $$
DECLARE changed integer;
BEGIN
    WITH base AS (
        SELECT id, origin, dest, dep_date, flight_key, time_key, bundle FROM fares WHERE dep_date >= from_date
    ), numbered AS (
        SELECT origin, dest, dep_date, time_key, min(flight_key) AS fk
        FROM base WHERE flight_key IS NOT NULL AND time_key IS NOT NULL AND bundle IS NULL GROUP BY 1, 2, 3, 4
    ), keyed AS (
        SELECT b.id, b.origin, b.dest, b.dep_date,
               CASE WHEN b.bundle IS NOT NULL THEN '#' || b.id ELSE COALESCE(b.flight_key, n.fk, b.time_key, '#' || b.id) END AS k
        FROM base b LEFT JOIN numbered n USING (origin, dest, dep_date, time_key)
    ), grouped AS (
        SELECT id, min(id) OVER (PARTITION BY origin, dest, dep_date, k) AS g FROM keyed
    )
    UPDATE fares f SET group_id = g.g FROM grouped g WHERE f.id = g.id AND f.group_id IS DISTINCT FROM g.g;
    GET DIAGNOSTICS changed = ROW_COUNT;
    RETURN changed;
END $$;

-- What the sweeps found: cheapest return trip per city, departure week and band. Current state only, replaced by the
-- next sweep; the history lives in city_month_daily.
CREATE TABLE city_offers (
    task_key   text NOT NULL,
    dest       char(3) NOT NULL,
    origin     char(3) NOT NULL,
    dep_date   date NOT NULL,
    dep_time   time,
    ret_date   date NOT NULL,
    ret_time   time,
    nights     int NOT NULL,
    price_eur  numeric(8, 2) NOT NULL,
    max_stops  int NOT NULL,
    first_seen timestamptz NOT NULL DEFAULT now(),
    seen_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (task_key, dest)
);
CREATE INDEX city_offers_dest_idx ON city_offers (dest, dep_date);

-- One row per destination, departure month and day: "usually" for return trips.
CREATE TABLE city_month_daily (
    dest         char(3) NOT NULL,
    dep_month    date NOT NULL,
    day          date NOT NULL,
    median_price numeric(8, 2) NOT NULL,
    n            int NOT NULL,
    PRIMARY KEY (dest, dep_month, day)
);

-- ---------------------------------------------------------------------------------------------------
-- Results
ALTER TABLE trip_cache
    ADD COLUMN kind text NOT NULL DEFAULT 'legs' CHECK (kind IN ('legs', 'bundle', 'offer')),
    ADD COLUMN band text NOT NULL DEFAULT '',
    ADD COLUMN offer jsonb,                        -- kind = offer: the two directions, no flight known yet
    ADD COLUMN expected_eur numeric(8, 2),         -- "usually"
    ADD COLUMN deal_pct numeric(5, 1),             -- % below "usually", raw price
    ADD COLUMN deal_score numeric(6, 1),           -- the same after penalties
    ADD COLUMN deal_label text NOT NULL DEFAULT '' CHECK (deal_label IN ('', 'deal', 'mistake'));

ALTER TABLE alerts_sent
    ADD COLUMN dest char(3),
    ADD COLUMN out_date date,
    ADD COLUMN ret_date date;

-- ---------------------------------------------------------------------------------------------------
-- The World watch for an existing owner (a fresh database gets it from the seeds).
INSERT INTO watches (owner, name, mode, origins, dests, nights_min, nights_max, max_price_eur, max_stops, bands)
SELECT id, 'World', 'world', '{BSL,SXB,FKB}', NULL, 2, 14, 10000, 2,
       '[{"name": "near", "to_km": 2500, "nights_min": 2, "nights_max": 4, "vac_min": null, "vac_max": null, "penalise": true, "max_stops": 1, "weekend": true},
         {"name": "mid", "to_km": 6000, "nights_min": 4, "nights_max": 9, "vac_min": null, "vac_max": null, "penalise": true, "max_stops": 1, "weekend": false},
         {"name": "far", "to_km": null, "nights_min": null, "nights_max": null, "vac_min": 5, "vac_max": 8, "penalise": false, "max_stops": 2, "weekend": false}]'
FROM users WHERE is_owner;
INSERT INTO app_settings (key, value) SELECT 'world_watch_seeded', 'true' FROM users WHERE is_owner LIMIT 1 ON CONFLICT (key) DO NOTHING;
