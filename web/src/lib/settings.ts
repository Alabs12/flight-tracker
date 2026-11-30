/** Everything in `app_settings` that the UI can edit. Defaults mirror fetcher/src/flight_tracker/config.py. */
export type SettingDef = {
  key: string;
  label: string;
  help: string;
  type: "number" | "time" | "list" | "json";
  fallback: unknown;
  min?: number;
  max?: number;
};

export const SETTING_GROUPS: { title: string; items: SettingDef[] }[] = [
  {
    title: "Vacation rules",
    items: [
      { key: "half_day_return_arrival", label: "Half day on return: land by", help: "Landing on a working day up to this time costs 0.5 instead of 1 day.", type: "time", fallback: "10:00" },
      { key: "night_arrival_cutoff", label: "Night landing cutoff", help: "Landing after midnight but before this time counts as the evening before.", type: "time", fallback: "03:00" },
    ],
  },
  {
    title: "Alerts",
    items: [
      { key: "alert_redrop_eur", label: "Alert again after a drop of €", help: "Same trip, at least this much cheaper than the lowest alert so far.", type: "number", fallback: 5, min: 0, max: 500 },
      { key: "alert_big_drop_pct", label: "Big drop %", help: "Below the 30-day median of route and month.", type: "number", fallback: 25, min: 1, max: 90 },
      { key: "alert_atl_min_days", label: "All-time low: days of history", help: "No all-time-low alert before this much history exists.", type: "number", fallback: 7, min: 1, max: 90 },
      { key: "alert_price_factor", label: "Low / drop alerts up to max price ×", help: "1.25 = also up to 25% above your max price.", type: "number", fallback: 1.25, min: 1, max: 10 },
      { key: "alert_top_n", label: "Single messages per run", help: "The rest goes into one summary.", type: "number", fallback: 10, min: 1, max: 30 },
      { key: "source_fail_alert_runs", label: "Source alert after failed runs", help: "Telegram message when a source fails this many runs in a row.", type: "number", fallback: 3, min: 1, max: 50 },
    ],
  },
  {
    title: "Self-transfer (Explore with stops)",
    items: [
      { key: "hubs", label: "Hub airports", help: "IATA codes, separated by commas.", type: "list", fallback: ["STN", "BGY", "BCN", "BUD", "PMI"] },
      { key: "min_connection_minutes", label: "Minimum connection (minutes)", help: "Between two separate tickets.", type: "number", fallback: 180, min: 60, max: 1440 },
      { key: "min_dest_hours", label: "Minimum stay at destination (hours)", help: "", type: "number", fallback: 12, min: 0, max: 72 },
      { key: "hub_horizon_days", label: "Look ahead for hub flights (days)", help: "More days = more requests.", type: "number", fallback: 120, min: 14, max: 400 },
    ],
  },
  {
    title: "Fetching and budget",
    items: [
      { key: "run_budget_seconds", label: "Fetch time per run (seconds)", help: "540 s plus setup stays below 12 minutes. Raising it costs Actions minutes.", type: "number", fallback: 540, min: 60, max: 600 },
      { key: "source_shares", label: "Time share per source", help: "Should add up to 1.", type: "json", fallback: { google: 0.45, ryanair: 0.3, wizz: 0.25 } },
      { key: "max_requests", label: "Request cap per run", help: "", type: "json", fallback: { google: 35, ryanair: 120, wizz: 80 } },
      { key: "pacing_seconds", label: "Pause between requests [min, max]", help: "Keep these generous.", type: "json", fallback: { google: [4, 8], ryanair: [1, 3], wizz: [1, 3] } },
      { key: "google_window_days", label: "Google calendar window (days)", help: "Longer windows need fewer requests but failed more often.", type: "number", fallback: 31, min: 7, max: 61 },
      { key: "google_detail_pages", label: "Google detail pages per run", help: "Flight times and numbers of the cheapest trips.", type: "number", fallback: 10, min: 0, max: 60 },
      { key: "google_fallback_pages", label: "Google fallback pages per run", help: "Used only while the calendar is refused.", type: "number", fallback: 25, min: 0, max: 60 },
      { key: "breaker_threshold", label: "Stop a source after errors in a row", help: "", type: "number", fallback: 4, min: 1, max: 20 },
      { key: "disabled_sources", label: "Disabled sources", help: "google, ryanair, wizz", type: "list", fallback: [] },
      { key: "horizon_days", label: "Days to look ahead", help: "", type: "number", fallback: 400, min: 30, max: 400 },
      { key: "tier1_days", label: "Every run: next days", help: "", type: "number", fallback: 60, min: 7, max: 120 },
      { key: "tier2_days", label: "Once a day: up to day", help: "Everything later is refreshed every 3 days.", type: "number", fallback: 180, min: 60, max: 400 },
      { key: "expensive_route_factor", label: "Route counts as expensive above max price ×", help: "Expensive routes are refreshed less often.", type: "number", fallback: 1.5, min: 1, max: 10 },
      { key: "expensive_route_slowdown", label: "Refresh expensive routes × less often", help: "", type: "number", fallback: 3, min: 1, max: 20 },
    ],
  },
  {
    title: "Other",
    items: [
      { key: "pax", label: "Travellers", help: "Reserved for later. All prices and limits are per adult.", type: "number", fallback: 1, min: 1, max: 9 },
      { key: "db_limit_mb", label: "Database limit (MB)", help: "Neon free plan; check the current limit.", type: "number", fallback: 512, min: 100, max: 100000 },
      { key: "db_warn_pct", label: "Database warning at %", help: "", type: "number", fallback: 70, min: 10, max: 100 },
      { key: "actions_minutes_limit", label: "Free Actions minutes per month", help: "", type: "number", fallback: 2000, min: 0, max: 100000 },
      { key: "actions_minutes_warn", label: "Warn at projected minutes", help: "", type: "number", fallback: 1600, min: 0, max: 100000 },
      { key: "run_overhead_seconds", label: "Job setup time (seconds)", help: "Checkout and install, added to every run for the estimate.", type: "number", fallback: 75, min: 0, max: 600 },
    ],
  },
];

export const SETTINGS = SETTING_GROUPS.flatMap((g) => g.items);

export function settingNumber(values: Record<string, unknown>, key: string): number {
  const def = SETTINGS.find((s) => s.key === key);
  const value = values[key];
  return typeof value === "number" ? value : Number(def?.fallback);
}

/** Text of a form field -> JSON value. Throws with a readable message. */
export function parseSetting(def: SettingDef, text: string): unknown {
  const value = text.trim();
  if (def.type === "number") {
    const n = Number(value.replace(",", "."));
    if (value === "" || !Number.isFinite(n)) throw new Error(`${def.label}: not a number`);
    if ((def.min !== undefined && n < def.min) || (def.max !== undefined && n > def.max)) throw new Error(`${def.label}: must be between ${def.min} and ${def.max}`);
    return n;
  }
  if (def.type === "time") {
    if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(value)) throw new Error(`${def.label}: use HH:MM`);
    return value;
  }
  if (def.type === "list") {
    const items = value.split(/[\s,]+/).filter(Boolean);
    if (def.key === "hubs") {
      const codes = items.map((i) => i.toUpperCase());
      if (codes.some((c) => !/^[A-Z]{3}$/.test(c))) throw new Error(`${def.label}: use 3-letter airport codes`);
      return codes;
    }
    if (items.some((i) => !["google", "ryanair", "wizz"].includes(i))) throw new Error(`${def.label}: only google, ryanair, wizz`);
    return items;
  }
  return parseJsonSetting(def, value);
}

function parseJsonSetting(def: SettingDef, value: string): unknown {
  let parsed: unknown;
  try {
    parsed = JSON.parse(value);
  } catch {
    throw new Error(`${def.label}: not valid JSON`);
  }
  const bad = new Error(`${def.label}: expected the same shape as ${JSON.stringify(def.fallback)}`);
  if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) throw bad;
  for (const [key, v] of Object.entries(parsed)) {
    if (!(key in (def.fallback as object))) throw bad;
    const positive = (n: unknown) => typeof n === "number" && Number.isFinite(n) && n >= 0;
    if (def.key === "pacing_seconds") {
      if (!Array.isArray(v) || v.length !== 2 || !v.every(positive) || v[0] > v[1]) throw bad;
      if (v[0] < 1) throw new Error(`${def.label}: at least 1 second, please stay polite`);
    } else if (!positive(v)) throw bad;
  }
  return parsed;
}
