import { utc } from "./format";

export const iso = (d: Date) => d.toISOString().slice(0, 10);
export const addDays = (value: string, days: number) => iso(new Date(utc(value).getTime() + days * 86_400_000));
/** ISO weekday, 1 = Monday. */
export const weekday = (value: string) => utc(value).getUTCDay() || 7;
export const todayBerlin = (now = new Date()) => new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Berlin" }).format(now);

/** The Friday of the weekend a departure belongs to (Thu and Sat count to the same weekend). */
export function weekendOf(value: string): string {
  const d = weekday(value);
  return addDays(value, d === 7 ? -2 : 5 - d);
}

export type MonthGrid = { month: string; cells: (string | null)[] };

/** Monday-first month grids from `from`'s month on; leading blanks are null. */
export function monthGrids(from: string, months: number): MonthGrid[] {
  const out: MonthGrid[] = [];
  const start = utc(from);
  for (let i = 0; i < months; i++) {
    const first = new Date(Date.UTC(start.getUTCFullYear(), start.getUTCMonth() + i, 1));
    const count = new Date(Date.UTC(first.getUTCFullYear(), first.getUTCMonth() + 1, 0)).getUTCDate();
    const cells: (string | null)[] = Array((first.getUTCDay() + 6) % 7).fill(null);
    for (let d = 1; d <= count; d++) cells.push(iso(new Date(Date.UTC(first.getUTCFullYear(), first.getUTCMonth(), d))));
    out.push({ month: iso(first), cells });
  }
  return out;
}
