"use client";

import { useEffect, useState, useTransition } from "react";
import { refreshNow } from "@/lib/actions";

export function RefreshButton({ mode = "fetch", label = "Refresh now", className = "btn" }: { mode?: "fetch" | "recompute"; label?: string; className?: string }) {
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
        {pending ? "Starting…" : label}
      </button>
      {result && (
        <div role="status" className={`fixed inset-x-4 bottom-[calc(1rem+env(safe-area-inset-bottom))] z-30 mx-auto max-w-md rounded-lg border border-line p-3 text-sm shadow-lg ${result.ok ? "bg-surface" : "bg-bad-bg text-bad"}`}>
          {result.message}
        </div>
      )}
    </>
  );
}
