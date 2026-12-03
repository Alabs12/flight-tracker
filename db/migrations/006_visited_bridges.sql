-- Visited places, metro areas, bridge trips (docs/DECISIONS.md 71 to 75).

-- Airports of one city are one place: both Bucharest airports, all of London, Bergamo with Milan.
-- metro_city: the city an airport serves when its own city name is another one. metro: the key everyone uses.
ALTER TABLE airports ADD COLUMN metro_city text;
UPDATE airports SET metro_city = m.city FROM (VALUES
    ('ORY', 'Paris'), ('BVA', 'Paris'), ('XCR', 'Paris'), ('LIN', 'Milan'), ('BGY', 'Milan'), ('SAW', 'Istanbul'), ('DWC', 'Dubai'),
    ('SEN', 'London'), ('TFN', 'Tenerife'), ('CRL', 'Brussels'), ('TRF', 'Oslo'), ('RYG', 'Oslo'), ('NRN', 'Düsseldorf'), ('SPX', 'Cairo'),
    ('RDO', 'Warsaw'), ('LGA', 'New York'), ('DMK', 'Bangkok'), ('ITM', 'Osaka'), ('GMP', 'Seoul'), ('PKX', 'Beijing'), ('SHA', 'Shanghai'),
    ('CGH', 'São Paulo'), ('VCP', 'São Paulo'), ('SDU', 'Rio de Janeiro'), ('AEP', 'Buenos Aires'), ('YTZ', 'Toronto'), ('DCA', 'Washington'),
    ('BWI', 'Washington'), ('MDW', 'Chicago'), ('DME', 'Moscow'), ('SVO', 'Moscow'), ('VKO', 'Moscow'), ('SZB', 'Kuala Lumpur'),
    ('TSF', 'Venice'), ('FRL', 'Bologna'), ('PIK', 'Glasgow'), ('BBU', 'Bucharest'), ('CIA', 'Rome'), ('ADJ', 'Amman'), ('TVT', 'Tashkent')
) AS m (iata, city) WHERE airports.iata = m.iata;
ALTER TABLE airports ADD COLUMN metro text GENERATED ALWAYS AS (lower(country_code || ':' || coalesce(metro_city, city))) STORED;
CREATE INDEX airports_metro_idx ON airports (metro);

-- Per person. Never alerted; dimmed in the app. Seeded once for the owner in db/seed/030_defaults.sql.
CREATE TABLE visited (
    owner    int NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    metro    text NOT NULL,
    added_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (owner, metro)
);

-- "Bridge: Ascension Day + 1 vacation day": the holiday name(s), empty when the trip is no bridge.
ALTER TABLE trip_cache ADD COLUMN bridge text NOT NULL DEFAULT '';
