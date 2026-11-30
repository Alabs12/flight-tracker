export type Point = { t: number; price: number };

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
