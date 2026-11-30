"use client";

import Link from "next/link";
import { useState } from "react";
import { euro } from "@/lib/format";

type Place = { code: string; city: string; price: number; n: number; at: [number, number]; href: string };

/** Cheapest trip per destination. The cheapest ones carry a price label, the rest show it on hover or focus. */
export function DestinationMap({ shapes, home, places }: { shapes: string[]; home: { code: string; at: [number, number] }[]; places: Place[] }) {
  const [focus, setFocus] = useState<Place | null>(null);
  const inside = places.filter((p) => p.at[0] > 0 && p.at[0] < 900 && p.at[1] > 0 && p.at[1] < 620);
  // Cheapest first; a label that would cover an earlier one is left to the hover text.
  const labelled = inside.reduce<Place[]>((kept, p) => {
    const clear = kept.every((k) => Math.abs(k.at[0] - p.at[0]) > 62 || Math.abs(k.at[1] - p.at[1]) > 18);
    return clear && kept.length < 12 ? [...kept, p] : kept;
  }, []);
  return (
    <section className="card overflow-hidden" aria-label="Map of destinations">
      <p className="min-h-9 px-4 pt-3 text-sm text-muted" aria-live="polite">
        {focus ? `${focus.city} (${focus.code}): from ${euro(focus.price)}, ${focus.n} trip${focus.n === 1 ? "" : "s"}` : `${places.length} destinations. Tap one to see its trips.`}
      </p>
      <svg viewBox="0 0 900 620" className="block w-full" role="group" aria-label="Destinations">
        <g fill="var(--sunken)" stroke="var(--line)" strokeWidth="1">{shapes.map((d, i) => <path key={i} d={d} />)}</g>
        {home.map((h) => <rect key={h.code} x={h.at[0] - 4} y={h.at[1] - 4} width="8" height="8" fill="var(--ink)" stroke="var(--surface)" strokeWidth="2" />)}
        {inside.toReversed().map((p) => (
          <Link key={p.code} href={p.href} scroll={false} prefetch={false} aria-label={`${p.city}, from ${euro(p.price)}`}
            onMouseEnter={() => setFocus(p)} onMouseLeave={() => setFocus(null)} onFocus={() => setFocus(p)} onBlur={() => setFocus(null)}>
            <circle cx={p.at[0]} cy={p.at[1]} r="18" fill="transparent" />
            <circle cx={p.at[0]} cy={p.at[1]} r={focus?.code === p.code ? 8 : 6} fill="var(--series-1)" stroke="var(--surface)" strokeWidth="2" />
          </Link>
        ))}
        {labelled.map((p) => (
          <text key={p.code} x={p.at[0] + 10} y={p.at[1] + 5} fontSize="15" fontWeight="600" fill="var(--ink)" stroke="var(--surface)" strokeWidth="4" paintOrder="stroke" pointerEvents="none">
            {euro(Math.round(p.price))}
          </text>
        ))}
      </svg>
    </section>
  );
}
