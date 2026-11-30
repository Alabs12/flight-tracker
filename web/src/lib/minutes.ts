export type RunTime = { startedAt: Date; finishedAt: Date | null };

/** GitHub bills every job rounded up to the full minute; setup is not visible to the fetcher. */
export function billedMinutes(run: RunTime, overheadSeconds: number): number {
  const seconds = run.finishedAt ? (run.finishedAt.getTime() - run.startedAt.getTime()) / 1000 : 0;
  return Math.ceil((seconds + overheadSeconds) / 60);
}

export function monthEstimate(runs: RunTime[], overheadSeconds: number, now: Date): { used: number; projected: number } {
  const start = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), 1);
  const end = Date.UTC(now.getUTCFullYear(), now.getUTCMonth() + 1, 1);
  const inMonth = runs.filter((r) => r.startedAt.getTime() >= start && r.startedAt.getTime() < end);
  const used = inMonth.reduce((sum, r) => sum + billedMinutes(r, overheadSeconds), 0);
  if (!inMonth.length) return { used, projected: 0 };
  // Measure from the first run of the month, at least half a day, so that a first day does not explode the projection.
  const first = Math.min(...inMonth.map((r) => r.startedAt.getTime()));
  const elapsed = Math.max(now.getTime() - first, 43_200_000);
  return { used, projected: Math.round(used + (used / elapsed) * Math.max(0, end - now.getTime())) };
}
