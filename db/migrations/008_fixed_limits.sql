-- Messages on fixed price limits instead of "usually" (docs/DECISIONS.md 82 to 85).

-- Tunisia: under 100 € (was 80 € plus 10 € per vacation day). A limit changed in the app stays.
UPDATE watches SET alert_below_eur = 100 WHERE mode = 'tunisia' AND alert_below_eur = 80;

-- World: Frankfurt for every band but the nearest (a long trip is worth the way there; Europe stays local).
UPDATE watches SET far_origins = array_append(far_origins, 'FRA')
WHERE mode = 'world' AND dests IS NULL AND NOT ('FRA' = ANY (far_origins))
  AND NOT EXISTS (SELECT 1 FROM app_settings WHERE key = 'priority_watch_seeded');

-- Jeddah and Medina: their own watch, searched by name every week of the year, also from Frankfurt.
-- An existing owner gets it here, a fresh database from the seeds; the flag keeps a deleted watch deleted.
INSERT INTO watches (owner, name, mode, origins, dests, nights_min, nights_max, max_price_eur, max_stops, bands)
SELECT id, 'Jeddah & Medina', 'world', '{BSL,SXB,FKB,FRA}', '{JED,MED}', 3, 10, 600, 1,
       '[{"name": "far", "to_km": null, "nights_min": 3, "nights_max": 10, "vac_min": null, "vac_max": 7, "penalise": false, "max_stops": 1, "weekend": false}]'
FROM users
WHERE is_owner AND NOT EXISTS (SELECT 1 FROM app_settings WHERE key = 'priority_watch_seeded')
ORDER BY id LIMIT 1;

INSERT INTO app_settings (key, value)
SELECT 'priority_watch_seeded', 'true' WHERE EXISTS (SELECT 1 FROM watches WHERE dests @> '{JED}')
ON CONFLICT (key) DO NOTHING;
