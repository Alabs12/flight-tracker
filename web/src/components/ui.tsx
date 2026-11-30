"use client";

import { useEffect, useRef, type ReactNode } from "react";
import { Close } from "./icons";

/** One thumb. */
export function Slider({ label, value, min, max, step, onChange, text }: { label: string; value: number; min: number; max: number; step: number; onChange: (v: number) => void; text?: string }) {
  const share = max > min ? (100 * (value - min)) / (max - min) : 100;
  return (
    <div className="slider" style={{ "--to": `${share}%` } as React.CSSProperties}>
      <input type="range" aria-label={label} aria-valuetext={text} min={min} max={max} step={step} value={value} onChange={(e) => onChange(Number(e.target.value))} />
    </div>
  );
}

/** Two thumbs on one track. */
export function RangeSlider({ label, value, max, step, format, onChange }: { label: string; value: [number, number]; max: number; step: number; format: (v: number) => string; onChange: (v: [number, number]) => void }) {
  const [a, b] = value;
  return (
    <div className="slider" data-dual style={{ "--from": `${(100 * a) / max}%`, "--to": `${(100 * b) / max}%` } as React.CSSProperties}>
      {/* The lower thumb comes to the front at the far right, where both would lie on each other. */}
      <input type="range" aria-label={`${label}, from`} aria-valuetext={format(a)} min={0} max={max} step={step} value={a} style={a > max / 2 ? { zIndex: 2 } : undefined} onChange={(e) => onChange([Math.min(Number(e.target.value), b), b])} />
      <input type="range" aria-label={`${label}, to`} aria-valuetext={format(b)} min={0} max={max} step={step} value={b} onChange={(e) => onChange([a, Math.max(Number(e.target.value), a)])} />
    </div>
  );
}

/** From the bottom of the screen on the phone. The browser keeps the focus inside and closes it on Escape. */
export function Sheet({ title, open, onClose, footer, children }: { title: string; open: boolean; onClose: () => void; footer?: ReactNode; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el || !open) return;
    el.showModal?.();
    const overflow = document.documentElement.style.overflow;
    document.documentElement.style.overflow = "hidden";
    return () => {
      document.documentElement.style.overflow = overflow;
      el.close?.();
    };
  }, [open]);
  if (!open) return null;
  return (
    <dialog ref={ref} className="sheet" aria-label={title} onCancel={(e) => { e.preventDefault(); onClose(); }} onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div className="flex min-h-14 flex-none items-center justify-between border-b border-line pl-4 pr-1.5">
        <h2 className="font-semibold">{title}</h2>
        <button type="button" className="icon-btn" aria-label="Close" onClick={onClose}><Close /></button>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-4">{children}</div>
      {footer && <div className="flex flex-none gap-3 border-t border-line bg-surface px-4 pb-[calc(0.75rem+env(safe-area-inset-bottom))] pt-3">{footer}</div>}
    </dialog>
  );
}

/** Closes on a click outside and on Escape. */
export function useDismiss(open: boolean, close: () => void) {
  const ref = useRef<HTMLDivElement>(null);
  const latest = useRef(close);
  useEffect(() => {
    latest.current = close;
  });
  useEffect(() => {
    if (!open) return;
    const down = (e: PointerEvent) => !ref.current?.contains(e.target as Node) && latest.current();
    const key = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      latest.current();
      ref.current?.querySelector<HTMLElement>("[aria-expanded]")?.focus();
    };
    document.addEventListener("pointerdown", down);
    document.addEventListener("keydown", key);
    return () => {
      document.removeEventListener("pointerdown", down);
      document.removeEventListener("keydown", key);
    };
  }, [open]);
  return ref;
}
