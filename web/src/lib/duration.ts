/** Flight lengths. Departure and arrival are local to their airports, so the zones are needed. */

type Zoned = { lat: number; lon: number; tz: string };
type Timed = { origin: string; dest: string; dep_date: string; dep_time: string | null; arr_date: string | null; arr_time: string | null; arr_estimated: boolean; via: string[]; duration_min?: number | null };

const formats = new Map<string, Intl.DateTimeFormat>();

/** Minutes a zone is ahead of UTC at that moment. */
function offset(tz: string, at: number): number {
  let format = formats.get(tz);
  if (!format) formats.set(tz, (format = new Intl.DateTimeFormat("en-GB", { timeZone: tz, hourCycle: "h23", year: "numeric", month: "numeric", day: "numeric", hour: "numeric", minute: "numeric" })));
  const p = Object.fromEntries(format.formatToParts(at).map((x) => [x.type, Number(x.value)]));
  return Math.round((Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute) - at) / 60_000);
}

export function toUtc(date: string, time: string, tz: string): number {
  const wall = Date.parse(`${date}T${time.slice(0, 5)}:00Z`);
  const guess = wall - offset(tz, wall) * 60_000;
  return wall - offset(tz, guess) * 60_000; // second look: the first guess may lie across a clock change
}

export function distanceKm(a: { lat: number; lon: number }, b: { lat: number; lon: number }): number {
  const r = Math.PI / 180;
  const h = Math.sin(((b.lat - a.lat) * r) / 2) ** 2 + Math.cos(a.lat * r) * Math.cos(b.lat * r) * Math.sin(((b.lon - a.lon) * r) / 2) ** 2;
  return 12742 * Math.asin(Math.sqrt(h));
}

const CHANGE_MINUTES = 120;

/** Same rule as the fetcher (geo.py), plus two hours per stop. */
export function estimateMinutes(path: { lat: number; lon: number }[]): number {
  const flying = path.slice(1).reduce((sum, b, i) => sum + 45 + distanceKm(path[i], b) / 12, 0);
  return Math.round(flying + Math.max(0, path.length - 2) * CHANGE_MINUTES);
}

/** Length of one fare in minutes, with stops. null when an airport is unknown. */
export function flightMinutes(f: Timed, airports: Record<string, Zoned | undefined>): { minutes: number | null; estimated: boolean } {
  if (f.duration_min) return { minutes: f.duration_min, estimated: false };
  const a = airports[f.origin];
  const b = airports[f.dest];
  if (a && b && f.dep_time && f.arr_time && f.arr_date) {
    const minutes = Math.round((toUtc(f.arr_date, f.arr_time, b.tz) - toUtc(f.dep_date, f.dep_time, a.tz)) / 60_000);
    if (minutes > 0) return { minutes, estimated: f.arr_estimated };
  }
  const path = [f.origin, ...f.via, f.dest].map((code) => airports[code]);
  return path.every((x) => x !== undefined) ? { minutes: estimateMinutes(path), estimated: true } : { minutes: null, estimated: true };
}
