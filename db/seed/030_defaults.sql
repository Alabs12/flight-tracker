-- Owner, origins, departure-time defaults (PLAN.md §6) and default watches (PLAN.md §8).
INSERT INTO users (id, name, is_owner) VALUES (1, 'Ala', true) ON CONFLICT (id) DO NOTHING;
SELECT setval('users_id_seq', GREATEST((SELECT max(id) FROM users), 1));

UPDATE airports SET is_origin = true, origin_group = 'core'          WHERE iata IN ('BSL', 'SXB', 'FKB');
UPDATE airports SET is_origin = true, origin_group = 'only_if_cheap' WHERE iata IN ('STR', 'FRA', 'ZRH');
UPDATE airports SET name = 'EuroAirport Basel', city = 'Basel' WHERE iata = 'BSL';

INSERT INTO origin_settings (iata, after_work_dep, half_day_dep) VALUES
    ('BSL', '18:00', '14:00'),
    ('SXB', '18:00', '14:00'),
    ('FKB', '18:15', '14:15'),
    ('STR', '19:30', '15:30'),
    ('FRA', '19:30', '15:30'),
    ('ZRH', '19:30', '15:30')
ON CONFLICT (iata) DO NOTHING;

-- Only inserted on an empty table, so deleting or editing a watch in the UI sticks.
INSERT INTO watches (owner, name, mode, origins, dests, nights_min, nights_max, max_price_eur, max_price_by_origin, max_stops)
SELECT 1, 'Tunisia', 'tunisia', '{BSL,SXB,FKB,STR,FRA,ZRH}', '{TUN,NBE,MIR}', 2, 5, 120,
       '{"STR": 80, "FRA": 80, "ZRH": 80}', 0
WHERE NOT EXISTS (SELECT 1 FROM watches WHERE mode = 'tunisia')
  AND NOT EXISTS (SELECT 1 FROM app_settings WHERE key = 'default_watches_seeded');

INSERT INTO watches (owner, name, mode, origins, dests, nights_min, nights_max, patterns, max_vacation_days, max_price_eur, max_stops)
SELECT 1, 'Weekend anywhere', 'explore', '{BSL,SXB,FKB}', NULL, 1, 4,
       '[{"name": "Fri→Sun", "out_dow": [5], "ret_dow": [7], "depart": "after_work", "enabled": true},
         {"name": "Thu→Sun", "out_dow": [4], "ret_dow": [7], "depart": "after_work", "enabled": true},
         {"name": "Fri→Mon", "out_dow": [5], "ret_dow": [1], "depart": "after_work", "enabled": true},
         {"name": "Fri half day→Sun", "out_dow": [5], "ret_dow": [7], "depart": "half_day", "enabled": false}]',
       1, 120, 1
WHERE NOT EXISTS (SELECT 1 FROM watches WHERE mode = 'explore')
  AND NOT EXISTS (SELECT 1 FROM app_settings WHERE key = 'default_watches_seeded');

INSERT INTO app_settings (key, value) VALUES ('default_watches_seeded', 'true') ON CONFLICT (key) DO NOTHING;

UPDATE watches SET alert_below_eur = 100 WHERE mode = 'tunisia' AND alert_below_eur IS NULL
  AND NOT EXISTS (SELECT 1 FROM app_settings WHERE key = 'world_watch_seeded');

INSERT INTO watches (owner, name, mode, origins, dests, nights_min, nights_max, max_price_eur, max_stops, bands)
SELECT 1, 'World', 'world', '{BSL,SXB,FKB}', NULL, 2, 14, 10000, 2,
       '[{"name": "near", "to_km": 2500, "nights_min": 2, "nights_max": 4, "vac_min": null, "vac_max": null, "penalise": true, "max_stops": 1, "weekend": true},
         {"name": "mid", "to_km": 6000, "nights_min": 4, "nights_max": 9, "vac_min": null, "vac_max": null, "penalise": true, "max_stops": 1, "weekend": false},
         {"name": "far", "to_km": null, "nights_min": null, "nights_max": null, "vac_min": 5, "vac_max": 8, "penalise": false, "max_stops": 2, "weekend": false}]'
WHERE NOT EXISTS (SELECT 1 FROM watches WHERE mode = 'world')
  AND NOT EXISTS (SELECT 1 FROM app_settings WHERE key = 'world_watch_seeded');

INSERT INTO app_settings (key, value) VALUES ('world_watch_seeded', 'true') ON CONFLICT (key) DO NOTHING;

-- Jeddah and Medina (migration 008 adds them to an existing database); World also from Frankfurt beyond Europe.
UPDATE watches SET far_origins = '{FRA}' WHERE mode = 'world' AND dests IS NULL AND far_origins = '{}'
  AND NOT EXISTS (SELECT 1 FROM app_settings WHERE key = 'priority_watch_seeded');

INSERT INTO watches (owner, name, mode, origins, dests, nights_min, nights_max, max_price_eur, max_stops, bands)
SELECT 1, 'Jeddah & Medina', 'world', '{BSL,SXB,FKB,FRA}', '{JED,MED}', 3, 10, 600, 1,
       '[{"name": "far", "to_km": null, "nights_min": 3, "nights_max": 10, "vac_min": null, "vac_max": 7, "penalise": false, "max_stops": 1, "weekend": false}]'
WHERE NOT EXISTS (SELECT 1 FROM app_settings WHERE key = 'priority_watch_seeded');

INSERT INTO app_settings (key, value) VALUES ('priority_watch_seeded', 'true') ON CONFLICT (key) DO NOTHING;

-- Places Ala has been to (once: removing one in the app keeps it removed).
INSERT INTO visited (owner, metro)
SELECT u.id, m FROM users u, unnest(ARRAY['hu:budapest', 'ro:bucharest', 'hr:zagreb']) AS m
WHERE u.is_owner AND NOT EXISTS (SELECT 1 FROM app_settings WHERE key = 'visited_seeded')
ON CONFLICT DO NOTHING;
INSERT INTO app_settings (key, value) VALUES ('visited_seeded', 'true') ON CONFLICT (key) DO NOTHING;
