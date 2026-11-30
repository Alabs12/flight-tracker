"use client";

import { useEffect, useState, useTransition, type ReactNode } from "react";
import { refreshNow } from "@/lib/actions";
import { Refresh } from "./icons";

export function RefreshButton({ mode = "fetch", className = "btn", label, children }: { mode?: "fetch" | "recompute"; className?: string; label?: string; children: ReactNode }) {
  const [pending, start] = useTransition();
  const [result, setResult] = useState<{ ok: boolean; message: string } | null>(null);

  useEffect(() => {
    if (!result) return;
    const timer = setTimeout(() => setResult(null), 8000);
    return () => clearTimeout(timer);
  }, [result]);

  return (
    <>
      <button
        type="button"
        className={className}
        aria-label={label}
        disabled={pending}
        onClick={() =>
          start(async () => {
            try {
              setResult(await refreshNow(mode));
            } catch {
              setResult({ ok: false, message: "Could not reach the server." });
            }
          })
        }
      >
        {pending ? "Starting…" : children}
      </button>
      {result && (
        <div role="status" className={`fixed inset-x-4 bottom-[calc(1.25rem+env(safe-area-inset-bottom))] z-50 mx-auto max-w-md rounded-xl border border-line bg-raised p-4 shadow-xl text-sm ${result.ok ? "text-ink" : "text-bad"}`}>
          {result.message}
        </div>
      )}
    </>
  );
}

/** "Prices as of 15:08" with a small refresh icon. */
export function PricesAsOf({ text }: { text: string | null }) {
  return (
    <RefreshButton className="inline-flex min-h-11 items-center gap-2 rounded-lg text-[0.8125rem] text-muted hover:text-ink" label={`${text ? `Prices as of ${text}` : "No prices yet"}. Refresh now`}>
      <Refresh />
      {text ? `Prices as of ${text}` : "No prices yet"}
    </RefreshButton>
  );
}
