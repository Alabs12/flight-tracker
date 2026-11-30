"use client";

import { useRouter } from "next/navigation";
import { useRef, useState, useTransition, type ReactNode } from "react";

/** GET form that applies itself on change; works without JavaScript through the Apply button. */
export function FilterForm({ action, children, keep }: { action: string; children: ReactNode; keep: Record<string, string> }) {
  const router = useRouter();
  const form = useRef<HTMLFormElement>(null);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const [pending, start] = useTransition();

  const apply = () => {
    if (!form.current) return;
    const params = new URLSearchParams();
    for (const [key, value] of new FormData(form.current)) if (typeof value === "string" && value !== "") params.append(key, value);
    start(() => router.replace(`${action}?${params}`, { scroll: false }));
  };

  return (
    <form
      ref={form}
      action={action}
      className="card relative space-y-4 p-4"
      onChange={() => {
        clearTimeout(timer.current);
        timer.current = setTimeout(apply, 350);
      }}
      onSubmit={(e) => {
        e.preventDefault();
        clearTimeout(timer.current);
        apply();
      }}
    >
      {Object.entries(keep).map(([k, v]) => <input key={k} type="hidden" name={k} value={v} />)}
      {children}
      <noscript><button className="btn">Apply</button></noscript>
      {pending && <span role="status" className="absolute right-4 top-2 text-xs text-muted">Updating…</span>}
    </form>
  );
}

/** Slider and number field for the same value. */
export function PriceLimit({ name, value, max, fallback }: { name: string; value: number | null; max: number; fallback: number }) {
  const [text, setText] = useState(value === null ? "" : String(value));
  const shown = Number(text) || fallback;
  return (
    <div className="flex items-center gap-3">
      <input
        type="range" min={10} max={max} step={5} value={Math.min(shown, max)} onChange={(e) => setText(e.target.value)}
        aria-label="Max price slider" className="min-w-0 flex-1 accent-[var(--accent)]"
      />
      <span className="relative">
        <span className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-muted">€</span>
        <input
          name={name} inputMode="decimal" pattern="[0-9]*([.,][0-9]+)?" value={text} placeholder={String(fallback)}
          onChange={(e) => setText(e.target.value)} aria-label="Max price" className="field !w-24 pl-6"
        />
      </span>
    </div>
  );
}
