import type { Fare } from "./types";

const DAY = new Intl.DateTimeFormat("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });
const DAY_YEAR = new Intl.DateTimeFormat("en-GB", { weekday: "short", day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
const MONTH = new Intl.DateTimeFormat("en-GB", { month: "long", year: "numeric", timeZone: "UTC" });
const STAMP = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "Europe/Berlin" });

export const utc = (iso: string) => new Date(`${iso.slice(0, 10)}T00:00:00Z`);
export const day = (iso: string) => DAY.format(utc(iso));
export const dayYear = (iso: string) => DAY_YEAR.format(utc(iso));
export const monthName = (iso: string) => MONTH.format(utc(iso));
export const stamp = (value: Date | string | number) => STAMP.format(new Date(value));

// German money: 1.234,56 € (the space is a no-break space)
const EURO = new Intl.NumberFormat("de-DE", { style: "currency", currency: "EUR" });
const EURO_0 = new Intl.NumberFormat("de-DE", { style: "currency", currency: "EUR", maximumFractionDigits: 0 });
const COUNT = new Intl.NumberFormat("de-DE");
export const euro = (value: number) => EURO.format(value);
/** Whole euros for pills, the calendar and small stats. */
export const euroShort = (value: number) => EURO_0.format(value);
export const count = (value: number) => COUNT.format(value);

/** Bytes as the fetcher writes them (powers of 1000, as Neon counts its 5 GB): "640 kB", "1.2 MB", "3.40 GB". */
export function bytes(value: number): string {
  if (value < 1000) return `${Math.round(value)} B`;
  if (value < 1e6) return `${(value / 1e3).toFixed(0)} kB`;
  if (value < 1e9) return `${(value / 1e6).toFixed(1)} MB`;
  return `${(value / 1e9).toFixed(2)} GB`;
}

export type Change = { text: string; tone: "good" | "bad" };

/** "−12 € · −14 %". Cheaper is good. */
export function priceChange(now: number, before: number): Change | null {
  const diff = Math.round((now - before) * 100) / 100;
  if (!diff || before <= 0) return null;
  const sign = diff < 0 ? "−" : "+";
  const abs = Math.abs(diff);
  const money = abs >= 1 ? euroShort(abs) : euro(abs);
  const pct = (100 * abs) / before;
  return { text: `${sign}${money} · ${pct < 1 ? "<1" : sign + count(Math.round(pct))}\u00a0%`, tone: diff < 0 ? "good" : "bad" };
}

const CLOCK = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: "Europe/Berlin" });
const BERLIN_DAY = new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Berlin" });
/** "15:08" today, "29 Nov, 15:08" otherwise. */
export const asOf = (value: Date | string | number, now = new Date()) =>
  BERLIN_DAY.format(new Date(value)) === BERLIN_DAY.format(now) ? CLOCK.format(new Date(value)) : stamp(value);
export const clock = (value: string | null) => (value ? value.slice(0, 5) : "");

export function vacation(days: number, estimated = false): string {
  const text = days === 0 ? "0 days" : days === 1 ? "1 day" : `${days} days`;
  return estimated ? `≤ ${text}` : text;
}

export function ago(value: Date | string | number, now = Date.now()): string {
  const minutes = Math.max(0, Math.round((now - new Date(value).getTime()) / 60_000));
  if (minutes < 60) return `${minutes} min ago`;
  if (minutes < 48 * 60) return `${Math.round(minutes / 60)} h ago`;
  return `${Math.round(minutes / 1440)} days ago`;
}

export const AIRLINES: Record<string, string> = {
  FR: "Ryanair", W6: "Wizz Air", U2: "easyJet", VY: "Vueling", V7: "Volotea", TU: "Tunisair", BJ: "Nouvelair",
  EW: "Eurowings", LH: "Lufthansa", LX: "SWISS", AF: "Air France", KL: "KLM", IB: "Iberia", BA: "British Airways",
  PC: "Pegasus", TK: "Turkish", TO: "Transavia", AT: "Royal Air Maroc", A3: "Aegean", DY: "Norwegian", XC: "Corendon",
  EK: "Emirates", QR: "Qatar Airways", EY: "Etihad", TP: "TAP", SK: "SAS", AY: "Finnair", LO: "LOT", OS: "Austrian", SV: "Saudia", MS: "EgyptAir", ET: "Ethiopian",
  UA: "United", AA: "American", DL: "Delta", AC: "Air Canada", VS: "Virgin Atlantic", CX: "Cathay Pacific", SQ: "Singapore Airlines", TG: "Thai", CA: "Air China",
  MU: "China Eastern", CZ: "China Southern", NH: "ANA", JL: "Japan Airlines", KE: "Korean Air", AI: "Air India", UX: "Air Europa", GF: "Gulf Air",
};
export const airline = (code: string) => AIRLINES[code] ?? (code || "Airline on booking page");

export const SOURCE_NAMES: Record<string, string> = { kiwi: "Kiwi.com", google: "Google Flights", tunisair: "Tunisair", volotea: "Volotea", ryanair: "Ryanair", wizz: "Wizz Air" };
export const sourceName = (source: string) => SOURCE_NAMES[source] ?? source;

/** "Google Flights €32, Kiwi.com €47" when several sources list the flight. */
export function sourceList(sources: { source: string; price: number }[]): string {
  return sources.length > 1 ? sources.map((s) => `${sourceName(s.source)} ${euro(s.price)}`).join(", ") : sources.map((s) => sourceName(s.source)).join("");
}

export function legTime(f: Pick<Fare, "dep_time" | "arr_time" | "arr_estimated" | "dep_not_before"> | undefined): string {
  if (!f) return "";
  if (f.dep_time) return `${clock(f.dep_time)}${f.arr_time ? `–${f.arr_estimated ? "~" : ""}${clock(f.arr_time)}` : ""}`;
  return f.dep_not_before ? `after ${clock(f.dep_not_before)}` : "time on booking page";
}

/** "4 h 35 min", with "~" when a part of it is estimated. */
export function duration(minutes: number | null, estimated = false): string {
  if (minutes === null) return "";
  const h = Math.floor(minutes / 60);
  const m = Math.round(minutes % 60);
  return `${estimated ? "~" : ""}${[h && `${h} h`, (m || !h) && `${m} min`].filter(Boolean).join(" ").replaceAll(" ", "\u00a0")}`;
}

/** "~900 €": an estimate, so rounded. */
export const usually = (value: number) => {
  const step = value < 300 ? 5 : 10;
  return `~${euroShort(Math.round(value / step) * step)}`;
};
/** "−45 %". Nothing when it is not cheaper than usual. */
export const dealText = (pct: number | null) => (pct !== null && Math.round(pct) >= 1 ? `−${Math.round(pct)}\u00a0%` : "");
export const DEAL_LABELS = { "": "", deal: "deal", mistake: "possible mistake fare" } as const;

/** "0.5 day off", "No day off". */
export function daysOff(days: number, estimated = false): string {
  if (days === 0) return "No day off";
  return `${estimated ? "≤ " : ""}${days} ${days <= 1 ? "day" : "days"} off`;
}

const DAY_ONLY = new Intl.DateTimeFormat("en-GB", { day: "numeric", timeZone: "UTC" });
const DAY_MONTH = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
const WEEKDAY = new Intl.DateTimeFormat("en-GB", { weekday: "short", timeZone: "UTC" });
const MONTH_SHORT = new Intl.DateTimeFormat("en-GB", { month: "short", timeZone: "UTC" });
export const dayMonth = (iso: string) => DAY_MONTH.format(utc(iso));
export const weekdayName = (iso: string) => WEEKDAY.format(utc(iso));
export const monthShort = (iso: string) => MONTH_SHORT.format(utc(iso));
/** "5–7 Feb", "30 Jan – 1 Feb". */
export const dayRange = (from: string, to: string) =>
  from.slice(0, 7) === to.slice(0, 7) ? `${DAY_ONLY.format(utc(from))}–${dayMonth(to)}` : `${dayMonth(from)} – ${dayMonth(to)}`;
/** "Fri 5 – Sun 7 Feb". */
export const tripDates = (from: string, to: string) =>
  `${weekdayName(from)} ${from.slice(0, 7) === to.slice(0, 7) ? DAY_ONLY.format(utc(from)) : dayMonth(from)} – ${weekdayName(to)} ${dayMonth(to)}`;
/** 1110 → "18:30". */
export const minuteClock = (minutes: number) => `${String(Math.floor(minutes / 60)).padStart(2, "0")}:${String(minutes % 60).padStart(2, "0")}`;
