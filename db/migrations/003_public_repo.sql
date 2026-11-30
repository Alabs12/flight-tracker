-- The repo is public: Actions minutes are unlimited. Removes the limit of the private plan if it was saved in Settings;
-- the default is 0 = unlimited.
DELETE FROM app_settings WHERE key = 'actions_minutes_limit' AND value = '2000'::jsonb;
