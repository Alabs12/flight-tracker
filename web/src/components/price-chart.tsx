"use client";

import { useEffect, useRef, useState } from "react";
import { euro, stamp } from "@/lib/format";
import type { Point } from "@/lib/history";

const H = 180;
const PAD = { top: 12, right: 56, bottom: 24, left: 44 };

/** Step line of one price over time, with crosshair, tooltip and a table view. */
export function PriceChart({ title, points, now, limit }: { title: string; points: Point[]; now: number; limit?: number }) {
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(600);
  const [hover, setHover] = useState<number | null>(null);

  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const observer = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width));
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  if (!points.length) return <p className="text-sm text-muted">No price history yet.</p>;

  const start = points[0].t;
  const end = Math.max(now, start + 60_000);
  const prices = points.map((p) => p.price);
  const marks = limit !== undefined && limit < Math.max(...prices) * 1.5 ? [...prices, limit] : prices;
  const middle = (Math.max(...marks) + Math.min(...marks)) / 2;
  const reach = Math.max((Math.max(...marks) - Math.min(...marks)) * 0.65, middle * 0.12, 5); // flat prices stay calm
  const low = Math.max(0, middle - reach);
  const high = middle + reach;
  const x = (t: number) => PAD.left + ((t - start) / (end - start)) * Math.max(1, width - PAD.left - PAD.right);
  const y = (p: number) => PAD.top + (1 - (p - low) / (high - low)) * (H - PAD.top - PAD.bottom);
  const last = points[points.length - 1];
  const path = points.map((p, i) => (i ? `H${x(p.t)}V${y(p.price)}` : `M${x(p.t)},${y(p.price)}`)).join("") + `H${x(end)}`;
  const ticks = niceTicks(low, high);
  const at = hover === null ? null : points.findLast((p) => p.t <= hover) ?? points[0];
  const minimum = Math.min(...prices);

  const move = (clientX: number) => {
    const rect = box.current!.getBoundingClientRect();
    const ratio = (clientX - rect.left - PAD.left) / Math.max(1, width - PAD.left - PAD.right);
    setHover(start + Math.min(1, Math.max(0, ratio)) * (end - start));
  };

  return (
    <figure>
      <figcaption className="mb-1 flex flex-wrap items-baseline justify-between gap-2 text-sm">
        <span className="font-medium">{title}</span>
        <span className="text-muted">now {euro(last.price)} · lowest {euro(minimum)}</span>
      </figcaption>
      <div
        ref={box}
        className="relative touch-pan-y"
        onPointerMove={(e) => move(e.clientX)}
        onPointerDown={(e) => move(e.clientX)}
        onPointerLeave={() => setHover(null)}
      >
        <svg width={width} height={H} role="img" aria-label={`${title}: now ${euro(last.price)}, lowest ${euro(minimum)}`} className="block">
          {ticks.map((t) => (
            <g key={t}>
              <line x1={PAD.left} x2={width - PAD.right} y1={y(t)} y2={y(t)} stroke="var(--grid)" />
              <text x={PAD.left - 8} y={y(t)} dy="0.32em" textAnchor="end" fontSize="11" fill="var(--muted)">€{t}</text>
            </g>
          ))}
          {limit !== undefined && marks.includes(limit) && limit > low && limit < high && (
            <g>
              <line x1={PAD.left} x2={width - PAD.right} y1={y(limit)} y2={y(limit)} stroke="var(--muted)" strokeDasharray="3 3" />
              <text x={width - PAD.right + 6} y={y(limit)} dy="0.32em" fontSize="11" fill="var(--muted)">max €{Math.round(limit)}</text>
            </g>
          )}
          <path d={path} fill="none" stroke="var(--series-1)" strokeWidth="2" strokeLinejoin="round" />
          <circle cx={x(end)} cy={y(last.price)} r="4" fill="var(--series-1)" stroke="var(--surface)" strokeWidth="2" />
          <text x={PAD.left} y={H - 6} fontSize="11" fill="var(--muted)">{stamp(start)}</text>
          <text x={width - PAD.right} y={H - 6} fontSize="11" textAnchor="end" fill="var(--muted)">{stamp(end)}</text>
          {at && hover !== null && (
            <g>
              <line x1={x(hover)} x2={x(hover)} y1={PAD.top} y2={H - PAD.bottom} stroke="var(--muted)" />
              <circle cx={x(hover)} cy={y(at.price)} r="4" fill="var(--series-1)" stroke="var(--surface)" strokeWidth="2" />
            </g>
          )}
        </svg>
        {at && hover !== null && (
          <div className="pointer-events-none absolute top-0 rounded-md border border-line bg-surface px-2 py-1 text-xs shadow-sm" style={{ left: Math.min(Math.max(x(hover) - 55, 0), Math.max(0, width - 120)) }}>
            <div className="font-semibold">{euro(at.price)}</div>
            <div className="text-muted">{stamp(hover)}</div>
          </div>
        )}
      </div>
      <details className="mt-1 text-sm">
        <summary className="text-muted">Show as table</summary>
        <table className="mt-2 w-full max-w-sm text-left">
          <thead><tr className="text-muted"><th className="font-normal">Since</th><th className="font-normal">Price</th></tr></thead>
          <tbody>{points.toReversed().slice(0, 60).map((p) => <tr key={p.t}><td>{stamp(p.t)}</td><td>{euro(p.price)}</td></tr>)}</tbody>
        </table>
      </details>
    </figure>
  );
}

function niceTicks(low: number, high: number): number[] {
  const raw = (high - low) / 4;
  const base = 10 ** Math.floor(Math.log10(raw));
  const step = Math.max(1, [1, 2, 5, 10].map((m) => m * base).find((s) => s >= raw) ?? raw);
  const out = [];
  for (let t = Math.ceil(low / step) * step; t <= high; t += step) out.push(Math.round(t));
  return [...new Set(out)];
}
