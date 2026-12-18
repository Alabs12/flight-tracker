-- Messages by one price formula instead of fixed limits (docs/DECISIONS.md 87). "Alert below" on a Tunisia watch becomes an
-- optional cap on top of the formula; the 100 € that 008 set is the formula's own value, so it is cleared. A cap set by hand stays.
UPDATE watches SET alert_below_eur = NULL WHERE mode = 'tunisia' AND alert_below_eur = 100;
