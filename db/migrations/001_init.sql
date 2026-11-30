-- Core schema (PLAN.md §5, refined). All timestamps are UTC; flight dates and
-- times are LOCAL to the airport concerned.

CREATE TABLE users (
    id               serial PRIMARY KEY,
    name             text NOT NULL UNIQUE,
    telegram_chat_id text,                 -- NULL for user 1 = use TELEGRAM_CHAT_ID secret
    password_hash    text,                 -- NULL = logs in with APP_PASSWORD (owner only)
    is_owner         boolean NOT NULL DEFAULT false,
    active           boolean NOT NULL DEFAULT true,
    created_at       timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE login_attempts (
    ip           text NOT NULL,
    attempted_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX login_attempts_ip_idx ON login_attempts (ip, attempted_at);

CREATE TABLE airports (
    iata         char(3) PRIMARY KEY,
    name         text NOT NULL,
    city         text NOT NULL,
    country      text NOT NULL,
    country_code char(2) NOT NULL,
    lat          double precision NOT NULL,
    lon          double precision NOT NULL,
    tz           text NOT NULL,
    is_origin    boolean NOT NULL DEFAULT false,
    origin_group text CHECK (origin_group IN ('core', 'only_if_cheap'))
);

-- Editable in the UI: earliest usable departure after a full / half working day.
CREATE TABLE origin_settings (
    iata           char(3) PRIMARY KEY REFERENCES airports (iata),
    after_work_dep time NOT NULL,
    half_day_dep   time NOT NULL
);

-- Every other tunable (see docs/CONFIG.md). Missing key = code default.
CREATE TABLE app_settings (
    key        text PRIMARY KEY,
    value      jsonb NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE routes (
    origin      char(3) NOT NULL,
    dest        char(3) NOT NULL,
    source      text NOT NULL,
    carrier     text NOT NULL DEFAULT '',
    scope       text NOT NULL DEFAULT 'explore' CHECK (scope IN ('tunisia', 'explore', 'hub')),
    status      text NOT NULL DEFAULT 'candidate' CHECK (status IN ('candidate', 'active', 'inactive')),
    weekdays    int[] NOT NULL DEFAULT '{}',   -- ISO, 1 = Monday
    first_seen  timestamptz NOT NULL DEFAULT now(),
    last_seen   timestamptz,
    PRIMARY KEY (origin, dest, source)
);

CREATE TABLE fares (
    id              bigserial PRIMARY KEY,
    origin          char(3) NOT NULL,
    dest            char(3) NOT NULL,
    dep_date        date NOT NULL,
    dep_time        time,                  -- NULL = day price known, exact flight not yet
    dep_not_before  time,                  -- lower bound when the query was time-filtered
    arr_date        date,
    arr_time        time,
    arr_estimated   boolean NOT NULL DEFAULT false,
    carrier         text NOT NULL DEFAULT '',
    flight_no       text NOT NULL DEFAULT '',
    stops           int NOT NULL DEFAULT 0,
    via             text[] NOT NULL DEFAULT '{}',
    price_eur       numeric(8, 2) NOT NULL,
    price_orig      numeric(12, 2),
    currency_orig   text,
    bag_label       text NOT NULL DEFAULT '',
    source          text NOT NULL,
    slot            text NOT NULL,         -- stable identity within (source, route, date)
    booking_url     text NOT NULL DEFAULT '',
    details_price   numeric(8, 2),         -- price at which flight details were confirmed
    only_flight     boolean NOT NULL DEFAULT false, -- the only flight that day, so details stay valid
    first_seen      timestamptz NOT NULL DEFAULT now(),
    last_seen       timestamptz NOT NULL DEFAULT now(),
    active          boolean NOT NULL DEFAULT true,
    UNIQUE (source, origin, dest, dep_date, slot)
);
CREATE INDEX fares_lookup_idx ON fares (origin, dest, dep_date) WHERE active;
CREATE INDEX fares_dep_date_idx ON fares (dep_date);

-- Append-only, one row per price CHANGE.
CREATE TABLE fare_history (
    fare_id   bigint NOT NULL REFERENCES fares (id) ON DELETE CASCADE,
    price_eur numeric(8, 2) NOT NULL,
    seen_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (fare_id, seen_at)
);

-- One compact row per day: the baseline for the "big drop" alert.
CREATE TABLE route_month_daily (
    origin       char(3) NOT NULL,
    dest         char(3) NOT NULL,
    dep_month    date NOT NULL,
    day          date NOT NULL,
    median_price numeric(8, 2) NOT NULL,
    n            int NOT NULL,
    PRIMARY KEY (origin, dest, dep_month, day)
);

CREATE TABLE watches (
    id                  serial PRIMARY KEY,
    owner               int NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    name                text NOT NULL,
    mode                text NOT NULL CHECK (mode IN ('tunisia', 'explore')),
    origins             text[] NOT NULL,
    dests               text[],            -- NULL = anywhere
    date_from           date,              -- NULL = today
    date_to             date,              -- NULL = end of the rolling window
    nights_min          int NOT NULL DEFAULT 2 CHECK (nights_min >= 0),
    nights_max          int NOT NULL DEFAULT 5 CHECK (nights_max >= 0),
    patterns            jsonb NOT NULL DEFAULT '[]',
    max_vacation_days   numeric(3, 1),
    max_price_eur       numeric(8, 2) NOT NULL DEFAULT 120,
    max_price_by_origin jsonb NOT NULL DEFAULT '{}',
    max_stops           int NOT NULL DEFAULT 0,
    max_stopover_hours  int NOT NULL DEFAULT 48,
    interesting_dests   text[] NOT NULL DEFAULT '{}', -- Google connecting itineraries
    sort                text NOT NULL DEFAULT 'price_asc',
    alerts_enabled      boolean NOT NULL DEFAULT true,
    active              boolean NOT NULL DEFAULT true,
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now(),
    CHECK (nights_min <= nights_max)
);

-- Result of the trip engine, rebuilt after every run and read by the web app.
CREATE TABLE trip_cache (
    watch_id           int NOT NULL REFERENCES watches (id) ON DELETE CASCADE,
    trip_key           text NOT NULL,
    vacation_days      numeric(3, 1) NOT NULL,
    vacation_estimated boolean NOT NULL DEFAULT false,
    origin             char(3) NOT NULL,
    dest_in            char(3) NOT NULL,   -- where the outbound lands
    dest_out           char(3) NOT NULL,   -- where the return starts
    return_to          char(3) NOT NULL,
    out_date           date NOT NULL,
    ret_date           date NOT NULL,
    nights             int NOT NULL,
    pattern            text NOT NULL DEFAULT '',
    total_eur          numeric(8, 2) NOT NULL,
    max_allowed_eur    numeric(8, 2) NOT NULL, -- limit that applies to this trip's origins
    open_jaw           boolean NOT NULL,
    self_transfer      boolean NOT NULL,
    stops              int NOT NULL,
    out_fare_ids       bigint[] NOT NULL,
    ret_fare_ids       bigint[] NOT NULL,
    warnings           text[] NOT NULL DEFAULT '{}',
    computed_at        timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (watch_id, trip_key, vacation_days)
);
CREATE INDEX trip_cache_price_idx ON trip_cache (watch_id, total_eur);
CREATE INDEX trip_cache_date_idx ON trip_cache (watch_id, out_date);

CREATE TABLE alerts_sent (
    id        bigserial PRIMARY KEY,
    watch_id  int NOT NULL REFERENCES watches (id) ON DELETE CASCADE,
    trip_key  text NOT NULL,
    reason    text NOT NULL,
    price_eur numeric(8, 2) NOT NULL,
    delivery  text NOT NULL DEFAULT 'message' CHECK (delivery IN ('message', 'summary')),
    sent_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX alerts_sent_key_idx ON alerts_sent (watch_id, trip_key);

-- source = 'total' is the whole run; other rows are one per source.
CREATE TABLE runs (
    id            bigserial PRIMARY KEY,
    run_group     uuid NOT NULL,
    kind          text NOT NULL DEFAULT 'fetch',
    trigger       text NOT NULL DEFAULT 'local',
    source        text NOT NULL,
    started_at    timestamptz NOT NULL DEFAULT now(),
    finished_at   timestamptz,
    status        text NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'ok', 'partial', 'failed', 'skipped')),
    requests      int NOT NULL DEFAULT 0,
    errors        int NOT NULL DEFAULT 0,
    tasks_done    int NOT NULL DEFAULT 0,
    tasks_due     int NOT NULL DEFAULT 0,
    fares_seen    int NOT NULL DEFAULT 0,
    fares_changed int NOT NULL DEFAULT 0,
    alerts        int NOT NULL DEFAULT 0,
    notes         text NOT NULL DEFAULT ''
);
CREATE INDEX runs_started_idx ON runs (started_at DESC);
CREATE INDEX runs_source_idx ON runs (source, started_at DESC);

-- When each fetch task last ran: this is what makes the freshness tiers work.
CREATE TABLE fetch_state (
    task_key    text PRIMARY KEY,
    last_ok_at  timestamptz,
    last_try_at timestamptz,
    fails       int NOT NULL DEFAULT 0,
    last_count  int NOT NULL DEFAULT 0
);

CREATE TABLE source_health (
    source      text PRIMARY KEY,
    fail_streak int NOT NULL DEFAULT 0,
    last_ok_at  timestamptz,
    last_error  text NOT NULL DEFAULT '',
    alerted     boolean NOT NULL DEFAULT false
);

CREATE TABLE fx_rates (
    currency   char(3) PRIMARY KEY,
    per_eur    numeric(14, 6) NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE dispatch_log (
    id         bigserial PRIMARY KEY,
    user_id    int REFERENCES users (id) ON DELETE SET NULL,
    workflow   text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
