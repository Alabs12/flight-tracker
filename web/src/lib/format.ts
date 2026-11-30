const DAY = new Intl.DateTimeFormat("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });
const DAY_YEAR = new Intl.DateTimeFormat("en-GB", { weekday: "short", day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
const MONTH = new Intl.DateTimeFormat("en-GB", { month: "long", year: "numeric", timeZone: "UTC" });
const STAMP = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "Europe/Berlin" });

export const utc = (iso: string) => new Date(`${iso.slice(0, 10)}T00:00:00Z`);
export const day = (iso: string) => DAY.format(utc(iso));
export const dayYear = (iso: string) => DAY_YEAR.format(utc(iso));
export const monthName = (iso: string) => MONTH.format(utc(iso));
export const stamp = (value: Date | string | number) => STAMP.format(new Date(value));
export const euro = (value: number) => `€${value < 100 && value % 1 ? value.toFixed(2) : Math.round(value)}`;
export const clock = (value: string | null) => (value ? value.slice(0, 5) : "");

export function vacation(days: number, estimated = false): string {
  const text = days === 0 ? "0 days" : days === 1 ? "1 day" : `${days} days`;
  return estimated ? `≤ ${text}` : text;
}

export function ago(value: Date | string, now = Date.now()): string {
  const minutes = Math.max(0, Math.round((now - new Date(value).getTime()) / 60_000));
  if (minutes < 60) return `${minutes} min ago`;
  if (minutes < 48 * 60) return `${Math.round(minutes / 60)} h ago`;
  return `${Math.round(minutes / 1440)} days ago`;
}

export const AIRLINES: Record<string, string> = {
  FR: "Ryanair", W6: "Wizz Air", U2: "easyJet", VY: "Vueling", V7: "Volotea", TU: "Tunisair", BJ: "Nouvelair",
  EW: "Eurowings", LH: "Lufthansa", LX: "SWISS", AF: "Air France", KL: "KLM", IB: "Iberia", BA: "British Airways",
  PC: "Pegasus", TK: "Turkish", TO: "Transavia", AT: "Royal Air Maroc", A3: "Aegean", DY: "Norwegian", XC: "Corendon",
};
export const airline = (code: string) => AIRLINES[code] ?? (code || "Airline on booking page");

export const SOURCE_NAMES: Record<string, string> = { kiwi: "Kiwi.com", google: "Google Flights", tunisair: "Tunisair", volotea: "Volotea", ryanair: "Ryanair", wizz: "Wizz Air" };
export const sourceName = (source: string) => SOURCE_NAMES[source] ?? source;

/** "Google Flights €32, Kiwi.com €47" when several sources list the flight. */
export function sourceList(sources: { source: string; price: number }[]): string {
  return sources.length > 1 ? sources.map((s) => `${sourceName(s.source)} ${euro(s.price)}`).join(", ") : sources.map((s) => sourceName(s.source)).join("");
}
