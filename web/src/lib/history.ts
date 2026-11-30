export type Point = { t: number; price: number };

export type Series = { points: Point[]; end: number | null };

/** One flight, several sources: the cheapest price that was offered at each moment. `end` = no longer offered. */
export function mergeSeries(parts: Series[]): Point[] {
  if (parts.length === 1) return parts[0].points;
  const moments = [...new Set(parts.flatMap((p) => [...p.points.map((x) => x.t), ...(p.end === null ? [] : [p.end])]))].sort((a, b) => a - b);
  const out: Point[] = [];
  for (const t of moments) {
    const prices = parts.flatMap((p) => (p.end === null || t < p.end ? (p.points.findLast((x) => x.t <= t)?.price ?? []) : []));
    if (prices.length && out.at(-1)?.price !== Math.min(...prices)) out.push({ t, price: Math.min(...prices) });
  }
  return out.length ? out : parts.flatMap((p) => p.points).sort((a, b) => a.t - b.t);
}

/** Adds up the step functions of all legs. The trip exists from the moment every leg has a price. */
export function combine(legs: Point[][]): Point[] {
  if (!legs.length || legs.some((l) => !l.length)) return [];
  const start = Math.max(...legs.map((l) => l[0].t));
  const times = [...new Set([start, ...legs.flat().map((p) => p.t)])].filter((t) => t >= start).sort((a, b) => a - b);
  const out: Point[] = [];
  for (const t of times) {
    const price = legs.reduce((sum, leg) => sum + (leg.findLast((p) => p.t <= t)?.price ?? 0), 0);
    const rounded = Math.round(price * 100) / 100;
    if (out.at(-1)?.price !== rounded) out.push({ t, price: rounded });
  }
  return out;
}

export type Bucket = { limit: number; className: string };

/** Five heat steps by rank, so one very expensive date does not flatten the rest. */
export function heatStep(price: number, sorted: number[]): number {
  if (sorted.length < 2 || sorted[0] === sorted.at(-1)) return 4;
  const below = sorted.filter((p) => p < price).length / (sorted.length - 1);
  return 4 - Math.min(4, Math.floor(below * 5));
}
