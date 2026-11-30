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

export const watchSchema = z
  .object({
    name: z.string().trim().min(1, "The watch needs a name").max(60),
    mode: z.enum(["tunisia", "explore"]),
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
    alerts_enabled: z.boolean(),
    active: z.boolean(),
  })
  .refine((w) => w.nights_min <= w.nights_max, "Minimum nights must not exceed maximum nights")
  .refine((w) => w.patterns.every((p) => p.nights_min == null || p.nights_max == null || p.nights_min <= p.nights_max), "A pattern has more minimum than maximum nights")
  .refine((w) => !w.date_from || !w.date_to || w.date_from <= w.date_to, "The date range is reversed")
  .refine((w) => w.mode !== "tunisia" || (w.dests?.length ?? 0) > 0, "Tunisia mode needs at least one destination")
  .refine((w) => w.mode !== "tunisia" || (w.dests ?? []).every((d) => ["TUN", "NBE", "MIR"].includes(d)), "Tunisia mode covers TUN, NBE and MIR only")
  .refine((w) => w.mode !== "tunisia" || w.max_stops === 0, "Tunisia mode is direct only");

export type WatchInput = z.infer<typeof watchSchema>;

export const DEFAULT_PATTERNS: WatchInput["patterns"] = [
  { name: "Fri→Sun", out_dow: [5], ret_dow: [7], depart: "after_work", enabled: true },
  { name: "Thu→Sun", out_dow: [4], ret_dow: [7], depart: "after_work", enabled: true },
  { name: "Fri→Mon", out_dow: [5], ret_dow: [1], depart: "after_work", enabled: true },
  { name: "Fri half day→Sun", out_dow: [5], ret_dow: [7], depart: "half_day", enabled: false },
];

export function newWatch(mode: "tunisia" | "explore"): WatchInput {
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
    alerts_enabled: true,
    active: true,
  };
}
