export const SOURCES = ["kiwi", "google", "tunisair", "volotea", "ryanair", "wizz"];
export const REGIONS = ["asia", "africa", "latin_america", "middle_east", "eastern_europe"];
export const TIP_FEEDS = ["travel-dealz", "fly4free"];

/** Everything in `app_settings` that the UI can edit. Defaults mirror fetcher/src/flight_tracker/config.py. */
export type SettingDef = {
  key: string;
  label: string;
  help: string;
  type: "number" | "time" | "list" | "json" | "switch";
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
      { key: "alert_redrop_eur", label: "Repeat a trip after a drop of €", help: "At most one message per run, only for a deal by the formula below. A trip, or a similar one, comes again only when it is this much cheaper.", type: "number", fallback: 10, min: 1, max: 500 },
      { key: "alert_group_eur", label: "Similar: within €", help: "Same destination, overlapping dates and a price this close are one deal.", type: "number", fallback: 10, min: 0, max: 200 },
      { key: "cheap_base_eur", label: "Deal price: base €", help: "A deal costs at most base + € per km × distance from Basel (return; from Frankfurt too, the way there is not free). Jeddah 4,030 km: 141 €, Istanbul 1,820 km: 75 €, Barcelona 820 km: 45 €, Tokyo 9,600 km: 309 €.", type: "number", fallback: 20, min: 0, max: 500 },
      { key: "cheap_eur_per_km", label: "Deal price: € per km", help: "", type: "number", fallback: 0.03, min: 0.001, max: 1 },
      { key: "tunisia_weight", label: "Tunisia: × the deal price", help: "1.7: about 100 € to Enfidha. First in line.", type: "number", fallback: 1.7, min: 0.1, max: 5 },
      { key: "priority_dests", label: "Priority places", help: "Airport codes. Visited or not, second in line.", type: "list", fallback: ["JED", "MED"] },
      { key: "priority_weight", label: "Priority places: × the deal price", help: "1.3: about 180 € to Jeddah.", type: "number", fallback: 1.3, min: 0.1, max: 5 },
      { key: "tunisia_free_days", label: "Tunisia: free vacation days", help: "Each day beyond the free ones lowers the deal price (below).", type: "number", fallback: 3.5, min: 0, max: 30 },
      { key: "priority_free_days", label: "Priority places: free vacation days", help: "", type: "number", fallback: 7, min: 0, max: 30 },
      { key: "km_per_free_day", label: "Elsewhere: one free day per km", help: "At least 1 free day; a bridge over a holiday 1 more. Istanbul 1.5, Cairo 2.5, Jeddah 4, Tokyo 9.5.", type: "number", fallback: 1000, min: 100, max: 10000 },
      { key: "bridge_extra_days", label: "Bridge: extra free days", help: "", type: "number", fallback: 1, min: 0, max: 5 },
      { key: "vacation_penalty_pct", label: "Each extra vacation day: deal price −%", help: "", type: "number", fallback: 15, min: 0, max: 100 },
      { key: "unusual_regions", label: "Far away: regions", help: "asia, africa, latin_america, middle_east, eastern_europe: third in line, before Europe. So is anything farther than the distance below.", type: "list", fallback: ["asia", "africa", "latin_america", "middle_east"] },
      { key: "unusual_min_km", label: "Far away: from km", help: "", type: "number", fallback: 2500, min: 500, max: 20000 },
      { key: "mistake_factor", label: "Mistake fare: at most × other dates", help: "0.5 = half the cheapest price of every other week of that place. A message even above the deal price, not with too many vacation days.", type: "number", fallback: 0.5, min: 0.05, max: 1 },
      { key: "mistake_min_dates", label: "Mistake fare: other dates known", help: "", type: "number", fallback: 8, min: 2, max: 100 },
      { key: "bridge_boost", label: "Bridge boost (%)", help: "A trip over a holiday with 0.5 to 2 vacation days ranks as if this many % cheaper.", type: "number", fallback: 10, min: 0, max: 100 },
      { key: "bridge_max_days", label: "Bridge: at most vacation days", help: "", type: "number", fallback: 2, min: 0.5, max: 5 },
      { key: "bridge_search", label: "Search around holidays", help: "Explore: trips that its day patterns miss. World: about 20 extra sweeps a day.", type: "switch", fallback: true },
      { key: "source_fail_alert_runs", label: "Source alert after failed runs", help: "Telegram message when a source fails this many runs in a row.", type: "number", fallback: 3, min: 1, max: 50 },
    ],
  },
  {
    title: "Deal score",
    items: [
      { key: "deal_pct", label: "Deal from % below usual", help: "Labels and sorting in the app; messages use the fixed limits under Alerts.", type: "number", fallback: 40, min: 1, max: 99 },
      { key: "mistake_pct", label: "Possible mistake fare from %", help: "Needs at least half real data behind the usual price.", type: "number", fallback: 60, min: 1, max: 99 },
      { key: "deal_penalties", label: "Penalties in €", help: "Vacation day; per hour beyond slow_factor × the best known time; overnight layover; self-transfer; each departure between 00:00 and 05:00.", type: "json", fallback: { vacation_day: 10, slow_hour: 8, slow_factor: 1.6, overnight_layover: 20, self_transfer: 25, night_departure: 15 } },
      { key: "deal_prior", label: "Distance prior", help: "Return price = base + per_km × km, per distance band. \"python -m flight_tracker calibrate\" fits it to the stored fares.", type: "json", fallback: { base: [92.4, -128.8, 528.7], per_km: [0.0342, 0.119, 0.0492], borders_km: [2500, 6000] } },
      { key: "deal_full_fares", label: "Fares that replace the prior", help: "Stored fares of the destination country in that month.", type: "number", fallback: 15, min: 1, max: 500 },
      { key: "deal_full_days", label: "Or days of the exact route", help: "", type: "number", fallback: 7, min: 1, max: 60 },
    ],
  },
  {
    title: "World",
    items: [
      { key: "world_sweeps_per_run", label: "Sweeps per run", help: "About 160 a day cover every week of the year.", type: "number", fallback: 8, min: 0, max: 30 },
      { key: "world_details_per_run", label: "Flight lookups per run", help: "For the best finds of the sweeps.", type: "number", fallback: 6, min: 0, max: 20 },
      { key: "world_sweep_hours", label: "Refresh every week after hours", help: "", type: "number", fallback: 22, min: 6, max: 168 },
      { key: "tip_feeds", label: "Tips from deal sites", help: "travel-dealz, fly4free. Far places they report cheap are searched by name; a message still needs a real price under the limits.", type: "list", fallback: ["travel-dealz", "fly4free"] },
      { key: "tip_hours", label: "Read each site every hours", help: "", type: "number", fallback: 3, min: 1, max: 48 },
      { key: "tip_days", label: "Search a tipped place for days", help: "", type: "number", fallback: 14, min: 1, max: 60 },
      { key: "tip_max", label: "Tipped places at once", help: "The newest ones.", type: "number", fallback: 20, min: 0, max: 60 },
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
      { key: "run_budget_seconds", label: "Fetch time per run (seconds)", help: "Runs come hourly. Longer runs keep the database awake longer (Neon CU-hours).", type: "number", fallback: 480, min: 60, max: 560 },
      { key: "source_shares", label: "Time share per source", help: "Should add up to 1.", type: "json", fallback: { kiwi: 0.45, google: 0.15, tunisair: 0.08, volotea: 0.07, ryanair: 0.15, wizz: 0.1 } },
      { key: "min_source_seconds", label: "Guaranteed time per source (seconds)", help: "Every enabled source gets at least this, whatever its share.", type: "number", fallback: 45, min: 0, max: 90 },
      { key: "max_requests", label: "Request cap per run", help: "", type: "json", fallback: { kiwi: 40, google: 20, tunisair: 10, volotea: 8, ryanair: 45, wizz: 35 } },
      { key: "pacing_seconds", label: "Pause between requests [min, max]", help: "Keep these generous.", type: "json", fallback: { kiwi: [3, 6], google: [4, 8], tunisair: [2, 4], volotea: [2, 4], ryanair: [1, 3], wizz: [1, 3] } },
      { key: "google_window_days", label: "Google calendar window (days)", help: "Longer windows need fewer requests but failed more often.", type: "number", fallback: 31, min: 7, max: 61 },
      { key: "google_detail_pages", label: "Google detail pages per run", help: "Flight times and numbers of the cheapest trips.", type: "number", fallback: 10, min: 0, max: 60 },
      { key: "google_fallback_pages", label: "Google fallback pages per run", help: "Used only while the calendar is refused.", type: "number", fallback: 25, min: 0, max: 60 },
      { key: "kiwi_horizon_days", label: "Kiwi: days to look ahead (Explore)", help: "Tunisia always uses the full horizon.", type: "number", fallback: 180, min: 14, max: 400 },
      { key: "kiwi_max_stops", label: "Kiwi: most stops per direction", help: "Only for watches that allow stops.", type: "number", fallback: 2, min: 0, max: 3 },
      { key: "kiwi_slowdown", label: "Kiwi: refresh Explore × less often", help: "Compared with the other sources.", type: "number", fallback: 3, min: 1, max: 20 },
      { key: "kiwi_return_dests", label: "Kiwi: airports per return search", help: "", type: "number", fallback: 25, min: 5, max: 40 },
      { key: "lease_minutes", label: "Task lease (minutes)", help: "After this long the tasks of a crashed worker are free again.", type: "number", fallback: 15, min: 13, max: 120 },
      { key: "breaker_threshold", label: "Stop a source after errors in a row", help: "", type: "number", fallback: 4, min: 1, max: 20 },
      { key: "disabled_sources", label: "Disabled sources", help: SOURCES.join(", "), type: "list", fallback: [] },
      { key: "horizon_days", label: "Days to look ahead", help: "", type: "number", fallback: 400, min: 30, max: 400 },
      { key: "tier1_days", label: "Every run: next days", help: "", type: "number", fallback: 60, min: 7, max: 120 },
      { key: "tier2_days", label: "Once a day: up to day", help: "Everything later is refreshed every 3 days.", type: "number", fallback: 180, min: 60, max: 400 },
      { key: "expensive_route_factor", label: "Route counts as expensive above max price ×", help: "Expensive routes are refreshed less often.", type: "number", fallback: 1.5, min: 1, max: 10 },
      { key: "expensive_route_slowdown", label: "Refresh expensive routes × less often", help: "", type: "number", fallback: 3, min: 1, max: 20 },
    ],
  },
  {
    title: "Neon database (free plan)",
    items: [
      { key: "neon_cu_hours", label: "Included CU-hours per month", help: "Neon suspends the database above this. 0 = no limit, no guard.", type: "number", fallback: 100, min: 0, max: 100000 },
      { key: "neon_compute_cu", label: "Compute size (CU)", help: "Must match the fixed size set in Neon.", type: "number", fallback: 0.25, min: 0.25, max: 8 },
      { key: "neon_idle_minutes", label: "Suspends after idle minutes", help: "", type: "number", fallback: 5, min: 1, max: 60 },
      { key: "neon_other_hours_day", label: "App visits: awake hours per day", help: "Flat allowance in the estimate.", type: "number", fallback: 1, min: 0, max: 24 },
      { key: "neon_warn_pct", label: "Warn at %", help: "", type: "number", fallback: 70, min: 10, max: 100 },
      { key: "neon_guard", label: "Skip runs near the limit", help: "Skips fetch runs while the estimate is above the next value.", type: "switch", fallback: true },
      { key: "neon_skip_pct", label: "Skip runs at %", help: "", type: "number", fallback: 90, min: 10, max: 100 },
      { key: "neon_transfer_gb", label: "Included transfer per month (GB)", help: "What the database may send per month (Neon free plan: 5). 0 = no limit, no guard.", type: "number", fallback: 5, min: 0, max: 100000 },
      { key: "egress_guard", label: "Save transfer near the limit", help: "Uses the projected transfer of the month, as the compute estimate does.", type: "switch", fallback: true },
      { key: "egress_tunisia_pct", label: "Only Tunisia from %", help: "Above this only Tunisia is fetched, rebuilt and reported.", type: "number", fallback: 80, min: 10, max: 100 },
      { key: "egress_skip_pct", label: "Skip runs at % of transfer", help: "", type: "number", fallback: 95, min: 10, max: 100 },
    ],
  },
  {
    title: "Other",
    items: [
      { key: "pax", label: "Travellers", help: "Reserved for later. All prices and limits are per adult.", type: "number", fallback: 1, min: 1, max: 9 },
      { key: "db_limit_mb", label: "Database limit (MB)", help: "Neon free plan; check the current limit.", type: "number", fallback: 512, min: 100, max: 100000 },
      { key: "db_warn_pct", label: "Database warning at %", help: "", type: "number", fallback: 70, min: 10, max: 100 },
      { key: "actions_minutes_limit", label: "Free Actions minutes per month", help: "0 = unlimited (public repo). A private repo on the free plan has 2000.", type: "number", fallback: 0, min: 0, max: 100000 },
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

export function settingOn(values: Record<string, unknown>, key: string): boolean {
  const value = values[key];
  return typeof value === "boolean" ? value : SETTINGS.find((s) => s.key === key)?.fallback === true;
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
  if (def.type === "switch") {
    if (value !== "true" && value !== "false") throw new Error(`${def.label}: choose on or off`);
    return value === "true";
  }
  if (def.type === "time") {
    if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(value)) throw new Error(`${def.label}: use HH:MM`);
    return value;
  }
  if (def.type === "list") {
    const items = value.split(/[\s,]+/).filter(Boolean);
    if (def.key === "tip_feeds") {
      const names = items.map((i) => i.toLowerCase());
      if (names.some((n) => !TIP_FEEDS.includes(n))) throw new Error(`${def.label}: only ${TIP_FEEDS.join(", ")}`);
      return names;
    }
    if (def.key === "unusual_regions") {
      const names = items.map((i) => i.toLowerCase());
      if (names.some((n) => !REGIONS.includes(n))) throw new Error(`${def.label}: only ${REGIONS.join(", ")}`);
      return names;
    }
    if (def.key === "hubs" || def.key === "priority_dests") {
      const codes = items.map((i) => i.toUpperCase());
      if (codes.some((c) => !/^[A-Z]{3}$/.test(c))) throw new Error(`${def.label}: use 3-letter airport codes`);
      return codes;
    }
    if (items.some((i) => !SOURCES.includes(i))) throw new Error(`${def.label}: only ${SOURCES.join(", ")}`);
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
    if (def.key === "deal_prior") {
      const shape = (def.fallback as Record<string, number[]>)[key];
      if (!Array.isArray(v) || v.length !== shape.length || !v.every((n) => typeof n === "number" && Number.isFinite(n))) throw bad;
      if (key === "borders_km" && !(v[0] > 0 && v[0] < v[1])) throw new Error(`${def.label}: the borders must grow`);
      continue;
    }
    const positive = (n: unknown) => typeof n === "number" && Number.isFinite(n) && n >= 0;
    if (def.key === "pacing_seconds") {
      if (!Array.isArray(v) || v.length !== 2 || !v.every(positive) || v[0] > v[1]) throw bad;
      if (v[0] < 1) throw new Error(`${def.label}: at least 1 second, please stay polite`);
    } else if (!positive(v)) throw bad;
  }
  return parsed;
}
