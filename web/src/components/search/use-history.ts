"use client";

import { useEffect, useState } from "react";
import type { Point } from "@/lib/history";

const known = new Map<number, Point[]>();
const CHUNK = 300;
const WAIT_MS = 250; // while filters move, nothing is asked

/** Price history of the fares on screen. Every fare is asked once. undefined = not here (yet). */
export function useHistory(ids: number[]): (id: number) => Point[] | undefined {
  const [, bump] = useState(0);
  const key = [...new Set(ids.filter((id) => id > 0))].sort((a, b) => a - b).join();
  useEffect(() => {
    const missing = key ? key.split(",").map(Number).filter((id) => !known.has(id)) : [];
    if (!missing.length) return;
    const abort = new AbortController();
    const timer = setTimeout(async () => {
      for (let i = 0; i < missing.length; i += CHUNK) {
        const part = missing.slice(i, i + CHUNK);
        try {
          const response = await fetch(`/history?ids=${part.join()}`, { signal: abort.signal });
          if (!response.ok) return;
          const found: Record<number, Point[]> = await response.json();
          for (const id of part) known.set(id, found[id] ?? []);
          bump((n) => n + 1);
        } catch {
          return; // the cards work without it
        }
      }
    }, WAIT_MS);
    return () => {
      clearTimeout(timer);
      abort.abort();
    };
  }, [key]);
  return (id) => (id > 0 ? known.get(id) : []); // a sweep price has no flight history
}
