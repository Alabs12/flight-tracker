import { requireUser } from "@/lib/auth";
import { ago, sourceName, stamp } from "@/lib/format";
import { monthEstimate } from "@/lib/minutes";
import { getAppSettings, getDbStats, getMonthRuns, getNeonEstimate, getRuns, getSourceHealth, getWorkers, type Run, type WorkerRow } from "@/lib/queries";
import { settingNumber, settingOn } from "@/lib/settings";

export const metadata = { title: "Health" };

const ICON: Record<string, string> = { ok: "✓", partial: "!", failed: "✕", skipped: "–", running: "…" };

function Status({ value }: { value: string }) {
  const tone = value === "ok" ? "!text-good" : value === "failed" ? "!bg-bad-bg !text-bad" : value === "partial" ? "tag-warn" : "";
  return <span className={`tag ${tone}`}>{ICON[value] ?? ""} {value}</span>;
}

const seconds = (r: Run) => (r.finished_at ? Math.round((r.finished_at.getTime() - r.started_at.getTime()) / 1000) : null);
const length = (s: number | null) => (s === null ? "" : s < 90 ? `${s} s` : `${Math.floor(s / 60)} min ${s % 60} s`);

/** Workers report at the start and end of a run only, so "on" allows one interval plus a run. GitHub may be late. */
const isOnline = (w: WorkerRow, now: number) => now - new Date(w.last_seen).getTime() < ((w.interval_min ?? 120) + 20) * 60_000;

export default async function HealthPage() {
  await requireUser();
  const settings = await getAppSettings();
  const cu = settingNumber(settings, "neon_compute_cu");
  const [runs, month, health, stats, workers, neon] = await Promise.all([
    getRuns(15), getMonthRuns(), getSourceHealth(), getDbStats(), getWorkers(),
    getNeonEstimate(cu, settingNumber(settings, "neon_idle_minutes"), settingNumber(settings, "neon_other_hours_day")),
  ]);
  const cuLimit = settingNumber(settings, "neon_cu_hours");
  const neonPct = cuLimit > 0 ? Math.round((100 * neon.projected) / cuLimit) : 0;
  const neonSkips = settingOn(settings, "neon_guard") && neonPct >= settingNumber(settings, "neon_skip_pct");
  const overhead = settingNumber(settings, "run_overhead_seconds");
  const limit = settingNumber(settings, "actions_minutes_limit");
  const warn = settingNumber(settings, "actions_minutes_warn");
  const minutes = monthEstimate(month, overhead, new Date());
  const dbLimit = settingNumber(settings, "db_limit_mb");
  const dbPct = Math.round((100 * stats.mb) / dbLimit);
  const now = new Date().getTime();
  const groups = Map.groupBy(runs, (r) => r.run_group);

  return (
    <div className="space-y-6">
      <h1 className="text-xl font-semibold">Health</h1>

      <section className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
        {limit > 0 ? (
          <Tile label="Actions minutes this month" value={`${minutes.used}`} note={`about ${minutes.projected} projected, ${limit} free`} warn={minutes.projected > warn ? `Projected above ${warn}: lower the budget in Settings` : undefined} />
        ) : (
          <Tile label="Actions minutes this month" value={`${minutes.used}`} note="unlimited (public repo)" />
        )}
        {cuLimit > 0 && (
          <Tile
            label="Neon compute this month"
            value={`${neon.used.toFixed(0)} CU-h`}
            note={`estimate, about ${neon.projected.toFixed(0)} projected of ${cuLimit} (${neonPct}%)`}
            warn={neonSkips ? "Fetch runs are skipped until the estimate falls" : neonPct >= settingNumber(settings, "neon_warn_pct") ? "Lower the fetch time per run or the worker's frequency" : undefined}
          />
        )}
        <Tile label="Database" value={`${stats.mb.toFixed(0)} MB`} note={`${dbPct}% of ${dbLimit} MB`} warn={dbPct >= settingNumber(settings, "db_warn_pct") ? "Run the cleanup workflow" : undefined} />
        <Tile label="Current fares" value={stats.fares.toLocaleString("en")} note={`${stats.history.toLocaleString("en")} price changes stored`} />
        <Tile label="Active routes" value={String(stats.activeRoutes)} note={`${stats.routes} known`} />
      </section>

      <section className="card p-4">
        <h2 className="mb-2 font-semibold">Workers</h2>
        {workers.length === 0 ? (
          <p className="text-muted">No run yet.</p>
        ) : (
          <ul className="divide-y divide-line">
            {workers.map((w) => (
              <li key={w.name} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2">
                <span className="font-medium">{w.name}</span>
                <span className={`tag ${isOnline(w, now) ? "!text-good" : ""}`}>{isOnline(w, now) ? "✓ on" : "– off"}</span>
                <span className="text-sm text-muted">
                  seen {ago(w.last_seen)}{w.last_run && `, last run ${ago(w.last_run)} (${w.last_status})`}, {w.interval_min ? `every ${w.interval_min} min` : "started by GitHub"}
                </span>
                <span className="text-sm text-muted">{w.sources.map(sourceName).join(", ")}</span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="card p-4">
        <h2 className="mb-2 font-semibold">Sources</h2>
        {health.length === 0 ? (
          <p className="text-muted">No run yet.</p>
        ) : (
          <ul className="divide-y divide-line">
            {health.map((h) => (
              <li key={h.source} className="py-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-medium">{sourceName(h.source)}</span>
                  <Status value={h.fail_streak === 0 ? "ok" : "failed"} />
                  <span className="text-sm text-muted">{h.last_ok_at ? `last success ${ago(h.last_ok_at)}` : "never succeeded"}{h.fail_streak > 0 && `, ${h.fail_streak} failed runs in a row`}</span>
                </div>
                {h.fail_streak > 0 && <p className="mt-1 break-words font-mono text-xs text-muted">{h.last_error}</p>}
              </li>
            ))}
          </ul>
        )}
      </section>

      <section>
        <h2 className="mb-2 font-semibold">Last runs</h2>
        {runs.length === 0 && <p className="text-muted">No run yet. Start one with Refresh now, or from the Actions tab on GitHub.</p>}
        <div className="space-y-2">
          {[...groups.values()].map((rows) => {
            const total = rows.find((r) => r.source === "total");
            if (!total) return null;
            const parts = rows.filter((r) => r.source !== "total");
            return (
              <details key={total.run_group} className="card p-4">
                <summary className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  <span className="font-medium">{stamp(total.started_at)}</span>
                  <Status value={total.status} />
                  <span className="text-sm text-muted">{total.kind === "recompute" ? "recompute" : `${total.requests} requests, ${total.fares_changed} price changes`}, {total.alerts} messages, {length(seconds(total))}, {total.trigger === "worker" ? total.worker : total.trigger}</span>
                </summary>
                {total.notes && <p className="mt-2 text-sm">{total.notes}</p>}
                {parts.length > 0 && (
                  <div className="mt-3 overflow-x-auto">
                    <table className="w-full min-w-[40rem] text-left text-sm">
                      <thead className="text-muted"><tr>{["Source", "Status", "Tasks done / due", "Requests", "Errors", "Fares (changed)", "Time"].map((h) => <th key={h} className="pb-1 pr-4 font-normal">{h}</th>)}</tr></thead>
                      <tbody>
                        {parts.map((r) => (
                          <tr key={r.id} className="border-t border-line align-top">
                            <td className="py-1.5 pr-4 font-medium">{r.source}</td>
                            <td className="pr-4"><Status value={r.status} /></td>
                            <td className="pr-4">{r.tasks_done} / {r.tasks_due}</td>
                            <td className="pr-4">{r.requests}</td>
                            <td className="pr-4">{r.errors}</td>
                            <td className="pr-4">{r.fares_seen} ({r.fares_changed})</td>
                            <td>{length(seconds(r))}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                    {parts.filter((r) => r.notes).map((r) => <p key={r.id} className="mt-2 break-words font-mono text-xs text-muted">{r.source}: {r.notes}</p>)}
                  </div>
                )}
              </details>
            );
          })}
        </div>
      </section>
    </div>
  );
}

function Tile({ label, value, note, warn }: { label: string; value: string; note: string; warn?: string }) {
  return (
    <div className="card p-4">
      <div className="text-sm text-muted">{label}</div>
      <div className="mt-0.5 text-2xl font-semibold">{value}</div>
      <div className="text-sm text-muted">{note}</div>
      {warn && <div className="mt-2 rounded-md bg-warn-bg px-2 py-1 text-sm text-warn-ink">⚠ {warn}</div>}
    </div>
  );
}
