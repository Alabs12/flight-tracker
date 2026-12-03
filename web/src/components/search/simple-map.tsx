"use client";

import { useEffect, useState } from "react";
import { euroShort } from "@/lib/format";
import type { MapData } from "@/lib/map-data";

/** Without tiles: country outlines from our own server. */
export function SimpleMap({ data, onSelect }: { data: MapData; onSelect: (code: string) => void }) {
  const [shapes, setShapes] = useState<string[]>([]);
  useEffect(() => {
    const abort = new AbortController();
    fetch(data.world ? "/map-shapes/world" : "/map-shapes", { signal: abort.signal }).then((r) => r.json()).then(setShapes).catch(() => {});
    return () => abort.abort();
  }, [data.world]);
  const inside = data.places.filter((p) => p.flat[0] > 0 && p.flat[0] < 900 && p.flat[1] > 0 && p.flat[1] < 620);
  // Cheapest first; a label that would cover an earlier one is left out (the dot stays).
  const labelled = inside
    .toSorted((a, b) => a.price - b.price)
    .reduce<MapData["places"]>((kept, p) => (kept.every((k) => Math.abs(k.flat[0] - p.flat[0]) > 78 || Math.abs(k.flat[1] - p.flat[1]) > 24) ? [...kept, p] : kept), []);
  return (
    <svg viewBox="0 0 900 620" className="absolute inset-0 size-full" role="group" aria-label="Destinations">
      <g fill="var(--map-land)" stroke="var(--line)" strokeWidth="1.5">{shapes.map((d, i) => <path key={i} d={d} />)}</g>
      {data.home.map((h) => <circle key={h.code} cx={h.flat[0]} cy={h.flat[1]} r="6" fill="var(--ink)" />)}
      {inside.map((p) => {
        const on = p.code === data.selected;
        return (
          <g key={p.code} role="button" tabIndex={0} aria-pressed={on} aria-label={`${p.city}, from ${euroShort(p.price)}${p.visited ? ", visited" : ""}`} className="cursor-pointer" opacity={p.visited && !on ? 0.5 : 1} onClick={() => onSelect(p.code)} onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && onSelect(p.code)}>
            <circle cx={p.flat[0]} cy={p.flat[1]} r="28" fill="transparent" />
            <circle cx={p.flat[0]} cy={p.flat[1]} r="8" fill={on ? "var(--accent)" : p.under ? "var(--good)" : "var(--muted)"} />
            {(on || labelled.includes(p)) && <text x={p.flat[0] + 13} y={p.flat[1] + 7} fontSize="20" fontWeight="600" fill={p.under ? "var(--good)" : "var(--muted)"}>{euroShort(p.price)}</text>}
          </g>
        );
      })}
    </svg>
  );
}
