"use client";

import { useEffect, useId, useRef, useState } from "react";
import { euro, stamp } from "@/lib/format";
import type { Point } from "@/lib/history";

const H = 132;
const PAD = 10;

/** Only the line, a soft flat fill and a scrub tooltip. Green when cheaper than at the start, red when dearer. */
export function PriceChart({ title, points, now }: { title: string; points: Point[]; now: number }) {
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(480);
  const [hover, setHover] = useState<number | null>(null);
  const label = useId();

  useEffect(() => {
    const el = box.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => entry.contentRect.width && setWidth(entry.contentRect.width));
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  if (!points.length) return <p className="text-sm text-muted">No price history yet.</p>;

  const start = points[0].t;
  const end = Math.max(now, points[points.length - 1].t, start + 60_000);
  const prices = points.map((p) => p.price);
  const minimum = Math.min(...prices);
  const maximum = Math.max(...prices);
  const reach = Math.max((maximum - minimum) * 0.6, ((maximum + minimum) / 2) * 0.08, 3); // flat prices stay calm
  const middle = (maximum + minimum) / 2;
  const x = (t: number) => ((t - start) / (end - start)) * (width - 4);
  const y = (p: number) => PAD + (1 - (p - (middle - reach)) / (2 * reach)) * (H - 2 * PAD);
  const last = points[points.length - 1];
  const color = last.price < points[0].price ? "var(--good)" : last.price > points[0].price ? "var(--bad)" : "var(--accent)";
  const line = points.map((p, i) => (i ? `H${x(p.t)}V${y(p.price)}` : `M${x(p.t)},${y(p.price)}`)).join("") + `H${x(end)}`;
  const at = hover === null ? null : (points.findLast((p) => p.t <= hover) ?? points[0]);

  const move = (clientX: number) => {
    const rect = box.current!.getBoundingClientRect();
    setHover(start + Math.min(1, Math.max(0, (clientX - rect.left) / Math.max(1, width - 4))) * (end - start));
  };

  return (
    <figure>
      <figcaption id={label} className="flex items-baseline justify-between gap-3 text-sm">
        <span className="text-muted">{title}</span>
        <span className="text-muted">lowest {euro(minimum)}</span>
      </figcaption>
      <div ref={box} className="relative touch-pan-y" onPointerMove={(e) => move(e.clientX)} onPointerDown={(e) => move(e.clientX)} onPointerLeave={() => setHover(null)}>
        <svg width={width} height={H} role="img" aria-label={`${title}: now ${euro(last.price)}, lowest ${euro(minimum)}`} className="block max-w-full">
          <path d={`${line}V${H}H0Z`} fill={color} opacity="0.1" />
          <path d={line} fill="none" stroke={color} strokeWidth="2" strokeLinejoin="round" />
          {at && hover !== null && (
            <g>
              <line x1={x(hover)} x2={x(hover)} y1={0} y2={H} stroke="var(--muted)" />
              <circle cx={x(hover)} cy={y(at.price)} r="4" fill={color} stroke="var(--surface)" strokeWidth="2" />
            </g>
          )}
        </svg>
        {at && hover !== null && (
          <div className="pointer-events-none absolute top-0 rounded-lg bg-raised px-2 py-1 text-xs" style={{ left: Math.min(Math.max(x(hover) - 50, 0), Math.max(0, width - 108)) }}>
            <div className="font-semibold">{euro(at.price)}</div>
            <div className="text-muted">{stamp(hover)}</div>
          </div>
        )}
      </div>
      {points.length > 1 && (
        <details className="text-sm">
          <summary className="link">As a table</summary>
          <table className="w-full max-w-sm text-left">
            <thead className="text-muted"><tr><th className="font-normal">Since</th><th className="font-normal">Price</th></tr></thead>
            <tbody>{points.toReversed().slice(0, 60).map((p) => <tr key={p.t}><td>{stamp(p.t)}</td><td>{euro(p.price)}</td></tr>)}</tbody>
          </table>
        </details>
      )}
    </figure>
  );
}
