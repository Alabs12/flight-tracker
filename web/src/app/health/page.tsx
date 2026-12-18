import { Chevron, Warning } from "@/components/icons";
import { PageHead, Section, Stat } from "@/components/page-parts";
import { PricesAsOf } from "@/components/refresh-button";
import { requireUser } from "@/lib/auth";
import { ago, asOf, bytes, count, sourceName, stamp } from "@/lib/format";
import { monthEstimate } from "@/lib/minutes";
import { getAppSettings, getDbStats, getEgress, getMonthRuns, getNeonEstimate, getRuns, getSourceHealth, getWorkers, type Run, type WorkerRow } from "@/lib/queries";
import { settingNumber, settingOn } from "@/lib/settings";

export const metadata = { title: "Health" };

function Status({ value }: { value: string }) {
  const tone = value === "ok" || value === "on" ? "text-good" : value === "failed" ? "text-bad" : "text-muted";
  return <span className={`inline-flex items-center gap-1.5 text-[0.8125rem] font-medium ${tone}`}><span className="size-2 rounded-full bg-current" aria-hidden />{value}</span>;
}

const seconds = (r: Run) => (r.finished_at ? Math.round((r.finished_at.getTime() - r.started_at.getTime()) / 1000) : null);
const length = (s: number | null) => (s === null ? "" : s < 90 ? `${s} s` : `${Math.floor(s / 60)} min ${s % 60} s`);

/** Workers report at the start and end of a run only, so "on" allows one interval plus a run. GitHub may be late. */
const isOnline = (w: WorkerRow, now: number) => now - new Date(w.last_seen).getTime() < ((w.interval_min ?? 120) + 20) * 60_000;

export default async function HealthPage() {
  await requireUser();
  const settings = await getAppSettings();
  const cu = settingNumber(settings, "neon_compute_cu");
  const limit = settingNumber(settings, "actions_minutes_limit");
  const [runs, month, health, stats, workers, neon, egress] = await Promise.all([
    getRuns(15), limit > 0 ? getMonthRuns() : [], getSourceHealth(), getDbStats(), getWorkers(),
    getNeonEstimate(cu, settingNumber(settings, "neon_idle_minutes"), settingNumber(settings, "neon_other_hours_day")), getEgress(),
  ]);
  const transferGb = settingNumber(settings, "neon_transfer_gb");
  const transferPct = transferGb > 0 ? Math.round((100 * egress.used) / (transferGb * 1e9)) : 0;
  const transferProjectedPct = transferGb > 0 ? Math.round((100 * egress.projected) / (transferGb * 1e9)) : 0;
  const guard = settingOn(settings, "egress_guard");
  const transferWarn =
    guard && transferProjectedPct >= settingNumber(settings, "egress_skip_pct") ? "Fetch runs are skipped until the estimate falls"
    : guard && transferProjectedPct >= settingNumber(settings, "egress_tunisia_pct") ? "Only Tunisia is fetched and reported until the estimate falls"
    : undefined;
  const cuLimit = settingNumber(settings, "neon_cu_hours");
  const neonPct = cuLimit > 0 ? Math.round((100 * neon.projected) / cuLimit) : 0;
  const neonSkips = settingOn(settings, "neon_guard") && neonPct >= settingNumber(settings, "neon_skip_pct");
  const overhead = settingNumber(settings, "run_overhead_seconds");
  const warn = settingNumber(settings, "actions_minutes_warn");
  const minutes = monthEstimate(month, overhead, new Date());
  const dbLimit = settingNumber(settings, "db_limit_mb");
  const dbPct = Math.round((100 * stats.mb) / dbLimit);
  const now = new Date().getTime();
  const groups = Map.groupBy(runs, (r) => r.run_group);

  const last = runs.find((r) => r.source === "total");
  return (
    <>
      <PageHead title="Health" detail={`${count(stats.history)} price changes stored, ${stats.activeRoutes} of ${stats.routes} routes active`}>
        <PricesAsOf text={last?.finished_at ? asOf(last.finished_at) : null} />
      </PageHead>
      <div className="grid grid-cols-2 gap-3 min-[900px]:grid-cols-4">
        <Stat label="Current fares" value={count(stats.fares)} />
        <Stat label="Last check" value={last?.finished_at ? asOf(last.finished_at) : "–"} />
        <Stat label="Status" value={last?.status ?? "–"} tone={last?.status === "ok" ? "good" : last?.status === "failed" ? "bad" : undefined} />
        <Stat label="Messages" value={String(last?.alerts ?? "–")} note="in the last run" />
      </div>

      <Section title="Limits">
        <div className="grid gap-3 min-[900px]:grid-cols-2 min-[1200px]:grid-cols-4">
          {limit > 0 ? (
            <Meter label="Actions minutes this month" value={`${count(minutes.used)} of ${count(limit)}`} note={`about ${count(minutes.projected)} projected`} warn={minutes.projected > warn ? `Projected above ${warn}: lower the budget in Settings` : undefined} />
          ) : (
            <Meter label="Actions minutes" value="unlimited" note="public repo" />
          )}
          {cuLimit > 0 && (
            <Meter
              label="Neon compute this month"
              value={`${neon.used.toFixed(0)} CU-h`}
              note={`estimate, about ${neon.projected.toFixed(0)} projected of ${cuLimit} (${neonPct} %)`}
              warn={neonSkips ? "Fetch runs are skipped until the estimate falls" : neonPct >= settingNumber(settings, "neon_warn_pct") ? "Lower the fetch time per run or the worker's frequency" : undefined}
            />
          )}
          {transferGb > 0 && (
            <Meter
              label="Neon transfer this month"
              value={`${transferPct} % of ${transferGb} GB`}
              note={`${bytes(egress.used)} read (app ${bytes(egress.app)}), about ${bytes(egress.projected)} projected (${transferProjectedPct} %)`}
              warn={transferWarn}
            />
          )}
          <Meter label="Database" value={`${stats.mb.toFixed(0)} MB`} note={`${dbPct} % of ${dbLimit} MB`} warn={dbPct >= settingNumber(settings, "db_warn_pct") ? "Run the cleanup workflow" : undefined} />
        </div>
      </Section>

      <Section title="Workers">
        {workers.length === 0 && <p className="text-sm text-muted">No run yet.</p>}
        <ul className="grid gap-3 min-[720px]:grid-cols-2 min-[1024px]:grid-cols-3">
          {workers.map((w) => (
            <li key={w.name} className="card p-4">
              <div className="flex items-center justify-between gap-3"><span className="font-medium">{w.name}</span><Status value={isOnline(w, now) ? "on" : "off"} /></div>
              <p className="text-[0.8125rem] text-muted">
                seen {ago(w.last_seen)}{w.last_run && `, last run ${ago(w.last_run)} (${w.last_status})`}, {w.interval_min ? `every ${w.interval_min} min` : "started by GitHub"}
              </p>
              <p className="text-[0.8125rem] text-muted">{w.sources.map(sourceName).join(", ")}</p>
            </li>
          ))}
        </ul>
      </Section>

      <Section title="Sources">
        {health.length === 0 && <p className="text-sm text-muted">No run yet.</p>}
        <ul className="grid gap-3 min-[720px]:grid-cols-2 min-[1024px]:grid-cols-3">
          {health.map((h) => (
            <li key={h.source} className="card p-4">
              <div className="flex items-center justify-between gap-3"><span className="font-medium">{sourceName(h.source)}</span><Status value={h.fail_streak === 0 ? "ok" : "failed"} /></div>
              <p className="text-[0.8125rem] text-muted">{h.last_ok_at ? `last success ${ago(h.last_ok_at)}` : "never succeeded"}{h.fail_streak > 0 && `, ${h.fail_streak} failed run${h.fail_streak === 1 ? "" : "s"} in a row`}</p>
              {h.fail_streak > 0 && <p className="mt-1 break-words text-xs text-muted">{h.last_error}</p>}
            </li>
          ))}
        </ul>
      </Section>

      <Section title="Last runs">
        {runs.length === 0 && <p className="text-sm text-muted">No run yet. Start one with the refresh icon, or from the Actions tab on GitHub.</p>}
        <div className="group-list">
          {[...groups.values()].map((rows) => {
            const total = rows.find((r) => r.source === "total");
            if (!total) return null;
            const parts = rows.filter((r) => r.source !== "total");
            return (
              <details key={total.run_group}>
                <summary className="flex items-center gap-3 px-4 py-3">
                  <span className="min-w-0 flex-1">
                    <span className="block font-medium">{stamp(total.started_at)}</span>
                    <span className="block text-[0.8125rem] text-muted">
                      {total.kind === "recompute" ? "recompute" : `${total.requests} requests, ${total.fares_changed} price changes`}, {total.alerts} messages, {bytes(total.egress_bytes)} read, {length(seconds(total))}, {total.trigger === "worker" ? total.worker : total.trigger}
                    </span>
                  </span>
                  <Status value={total.status} />
                  <Chevron className="chevron" />
                </summary>
                <div className="px-4 pb-4">
                  {total.notes && <p className="mb-2 text-[0.8125rem] text-muted">{total.notes}</p>}
                  {parts.map((r) => (
                    <div key={r.id} className="border-t border-line py-2 text-[0.8125rem]">
                      <div className="flex justify-between gap-3"><span>{sourceName(r.source)}</span><Status value={r.status} /></div>
                      <p className="text-muted">{r.tasks_done} of {r.tasks_due} tasks, {r.requests} requests, {r.errors} errors, {r.fares_seen} fares ({r.fares_changed} changed), {length(seconds(r))}</p>
                      {r.notes && <p className="break-words text-xs text-muted">{r.notes}</p>}
                    </div>
                  ))}
                </div>
              </details>
            );
          })}
        </div>
      </Section>
    </>
  );
}

function Meter({ label, value, note, warn }: { label: string; value: string; note: string; warn?: string }) {
  return (
    <div className="card p-4">
      <p className="field-label">{label}</p>
      <p className="mt-1 text-xl font-bold tracking-tight">{value}</p>
      <p className="mt-0.5 text-[0.8125rem] text-muted">{note}</p>
      {warn && <p className="note mt-2"><Warning className="mt-0.5 flex-none text-bad" />{warn}</p>}
    </div>
  );
}
