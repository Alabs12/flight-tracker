import { z } from "zod";

const iata = z.string().regex(/^[A-Z]{3}$/, "Use 3-letter airport codes");
const dow = z.number().int().min(1).max(7);
const half = z.number().min(0).max(60).multipleOf(0.5, "Vacation days go in half days");
const date = z.string().regex(/^\d{4}-\d{2}-\d{2}$/).nullable();

export const patternSchema = z.object({
  name: z.string().trim().min(1, "Every pattern needs a name").max(40),
  out_dow: z.array(dow).max(7),
  ret_dow: z.array(dow).max(7),
  depart: z.enum(["after_work", "half_day", "any"]),
  nights_min: z.number().int().min(0).max(60).nullish(),
  nights_max: z.number().int().min(0).max(60).nullish(),
  max_vacation_days: half.nullish(),
  enabled: z.boolean(),
});

const nights = z.number().int().min(1, "Nights start at 1").max(60).nullable();

export const bandSchema = z
  .object({
    name: z.string().trim().min(1).max(20),
    to_km: z.number().positive("The distance must be above 0").max(21_000).nullable(),
    nights_min: nights,
    nights_max: nights,
    vac_min: half.nullable(),
    vac_max: half.nullable(),
    penalise: z.boolean(),
    max_stops: z.number().int().min(0).max(3),
    weekend: z.boolean(),
  })
  .refine((b) => b.nights_min === null || b.nights_max === null || b.nights_min <= b.nights_max, "A band has more minimum than maximum nights")
  .refine((b) => b.vac_min === null || b.vac_max === null || b.vac_min <= b.vac_max, "A band has more minimum than maximum vacation days");

/** Nights a band allows; without own ones they follow from the vacation days (same rule as fetcher models.Band). */
export function bandNights(b: Pick<z.infer<typeof bandSchema>, "nights_min" | "nights_max" | "vac_min" | "vac_max">): [number, number] {
  const low = b.nights_min ?? (b.vac_min ? Math.floor(b.vac_min) + 2 : 1);
  const high = b.nights_max ?? (b.vac_max ? Math.floor(b.vac_max) + 2 * (Math.floor(Math.floor(b.vac_max) / 5) + 2) : 21);
  return [low, Math.max(low, high)];
}

export const watchSchema = z
  .object({
    name: z.string().trim().min(1, "The watch needs a name").max(60),
    mode: z.enum(["tunisia", "explore", "world"]),
    origins: z.array(iata).min(1, "Choose at least one origin"),
    dests: z.array(iata).nullable(),
    date_from: date,
    date_to: date,
    nights_min: z.number().int().min(0).max(60),
    nights_max: z.number().int().min(0).max(60),
    patterns: z.array(patternSchema).max(12),
    max_vacation_days: half.nullable(),
    max_price_eur: z.number().positive("Max price must be above 0").max(10_000),
    max_price_by_origin: z.record(iata, z.number().positive().max(10_000)),
    max_stops: z.number().int().min(0).max(2),
    max_stopover_hours: z.number().int().min(3).max(96),
    interesting_dests: z.array(iata).max(5, "At most 5: each one costs extra requests"),
    bands: z.array(bandSchema).max(6),
    far_origins: z.array(iata),
    alert_below_eur: z.number().positive("Alert below must be above 0").max(10_000).nullable(),
    alerts_enabled: z.boolean(),
    active: z.boolean(),
  })
  .refine((w) => w.nights_min <= w.nights_max, "Minimum nights must not exceed maximum nights")
  .refine((w) => w.patterns.every((p) => p.nights_min == null || p.nights_max == null || p.nights_min <= p.nights_max), "A pattern has more minimum than maximum nights")
  .refine((w) => !w.date_from || !w.date_to || w.date_from <= w.date_to, "The date range is reversed")
  .refine((w) => w.mode !== "tunisia" || (w.dests?.length ?? 0) > 0, "Tunisia mode needs at least one destination")
  .refine((w) => w.mode !== "tunisia" || (w.dests ?? []).every((d) => ["TUN", "NBE", "MIR"].includes(d)), "Tunisia mode covers TUN, NBE and MIR only")
  .refine((w) => w.mode !== "tunisia" || w.max_stops === 0, "Tunisia mode is direct only")
  .refine((w) => w.mode !== "world" || w.bands.length > 0, "A World watch needs at least one distance band")
  .refine((w) => w.mode !== "world" || w.bands.every((b, i) => (i < w.bands.length - 1 ? b.to_km !== null && (i === 0 || b.to_km > w.bands[i - 1].to_km!) : b.to_km === null)), "The distances must grow from band to band; the last one has no end")
  .refine((w) => new Set(w.bands.map((b) => b.name)).size === w.bands.length, "Every band needs its own name")
  .refine((w) => w.mode !== "world" || (w.date_from === null && w.date_to === null), "A World watch always searches the full 12 months");

export type WatchInput = z.infer<typeof watchSchema>;

export const DEFAULT_PATTERNS: WatchInput["patterns"] = [
  { name: "Fri→Sun", out_dow: [5], ret_dow: [7], depart: "after_work", enabled: true },
  { name: "Thu→Sun", out_dow: [4], ret_dow: [7], depart: "after_work", enabled: true },
  { name: "Fri→Mon", out_dow: [5], ret_dow: [1], depart: "after_work", enabled: true },
  { name: "Fri half day→Sun", out_dow: [5], ret_dow: [7], depart: "half_day", enabled: false },
];

export const DEFAULT_BANDS: WatchInput["bands"] = [
  { name: "near", to_km: 2500, nights_min: 2, nights_max: 4, vac_min: null, vac_max: null, penalise: true, max_stops: 1, weekend: true },
  { name: "mid", to_km: 6000, nights_min: 4, nights_max: 9, vac_min: null, vac_max: null, penalise: true, max_stops: 1, weekend: false },
  { name: "far", to_km: null, nights_min: null, nights_max: null, vac_min: 5, vac_max: 8, penalise: false, max_stops: 2, weekend: false },
];
export const MODE_NAMES = { tunisia: "Tunisia", explore: "Explore", world: "World" } as const;
/** Where the trips of a watch are shown. */
export const watchPath = (mode: WatchInput["mode"], id: number) => (mode === "tunisia" ? `/tunisia?watch=${id}` : `/explore?${mode === "world" ? "trip=world&" : ""}watch=${id}`);

export function newWatch(mode: WatchInput["mode"]): WatchInput {
  if (mode === "world")
    return {
      ...newWatch("explore"), name: "World", mode, patterns: [], nights_min: 2, nights_max: 14, max_vacation_days: null, max_price_eur: 10_000, max_stops: 2, bands: DEFAULT_BANDS,
    };
  return {
    name: mode === "tunisia" ? "Tunisia" : "Weekend anywhere",
    mode,
    origins: ["BSL", "SXB", "FKB"],
    dests: mode === "tunisia" ? ["TUN", "NBE", "MIR"] : null,
    date_from: null,
    date_to: null,
    nights_min: mode === "tunisia" ? 2 : 1,
    nights_max: mode === "tunisia" ? 5 : 4,
    patterns: mode === "tunisia" ? [] : DEFAULT_PATTERNS,
    max_vacation_days: mode === "tunisia" ? null : 1,
    max_price_eur: 120,
    max_price_by_origin: mode === "tunisia" ? { STR: 80, FRA: 80, ZRH: 80 } : {},
    max_stops: mode === "tunisia" ? 0 : 1,
    max_stopover_hours: 48,
    interesting_dests: [],
    bands: [],
    far_origins: [],
    alert_below_eur: mode === "tunisia" ? 100 : null,
    alerts_enabled: true,
    active: true,
  };
}
