"use client";

import { useRouter } from "next/navigation";
import { useRef, useState, useTransition, type ReactNode } from "react";
import { Chevron } from "./icons";

/** GET form that applies itself on change; works without JavaScript through the Apply button. */
export function FilterForm({ action, children, keep, summary }: { action: string; children: ReactNode; keep: Record<string, string>; summary: string }) {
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
      className="mt-6"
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
      <details className="group-list">
        <summary className="row">
          <span className="row-label">Filters</span>
          <span className="flex min-w-0 items-center gap-2 text-sm text-muted">
            <span className="truncate" role="status">{pending ? "Updating…" : summary}</span>
            <Chevron className="chevron" />
          </span>
        </summary>
        {children}
        <noscript><div className="row"><button className="btn">Apply</button></div></noscript>
      </details>
    </form>
  );
}

/** Slider and number field for the same value. */
export function PriceLimit({ name, value, max, fallback }: { name: string; value: number | null; max: number; fallback: number }) {
  const [text, setText] = useState(value === null ? "" : String(value));
  const shown = Number(text.replace(",", ".")) || fallback;
  return (
    <div className="px-4 py-1">
      <div className="flex items-center justify-between gap-4">
        <span className="row-label">Max price</span>
        <span className="flex items-center gap-1">
          <input
            name={name} inputMode="decimal" pattern="[0-9]*([.,][0-9]+)?" value={text} placeholder={String(fallback)}
            onChange={(e) => setText(e.target.value)} aria-label="Max price" className="input !w-20"
          />
          <span className="text-muted">€</span>
        </span>
      </div>
      <input
        type="range" min={10} max={max} step={5} value={Math.min(shown, max)} onChange={(e) => setText(e.target.value)}
        aria-label="Max price slider" className="h-11 w-full"
      />
    </div>
  );
}
