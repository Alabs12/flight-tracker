import type { ReactNode } from "react";

export type Stat = { label: string; value: string; tone?: "good" | "bad" };

/** The number of the page, with small labelled stats underneath. */
export function Hero({ label, value, detail, change, stats, children }: { label: string; value: string; detail?: ReactNode; change?: { text: string; tone: "good" | "bad" } | null; stats: Stat[]; children?: ReactNode }) {
  return (
    <section className="pt-5 min-[860px]:pt-9">
      <p className="text-[0.8125rem] text-muted">{label}</p>
      <p className="text-[2.75rem] font-semibold leading-tight tracking-[-0.02em]">{value}</p>
      {(detail || change) && (
        <p className="text-sm text-muted">
          {detail}
          {change && <span className={`block ${change.tone === "good" ? "text-good" : "text-bad"}`}>{change.text}</span>}
        </p>
      )}
      <dl className="mt-5 grid grid-cols-3 gap-4">
        {stats.map((s) => (
          <div key={s.label} className="min-w-0">
            <dt className="stat-label">{s.label}</dt>
            <dd className={`mt-0.5 text-[0.9375rem] font-medium ${s.tone === "good" ? "text-good" : s.tone === "bad" ? "text-bad" : ""}`}>{s.value}</dd>
          </div>
        ))}
      </dl>
      {children && <div className="mt-4">{children}</div>}
    </section>
  );
}

export function Section({ title, action, children }: { title: string; action?: ReactNode; children: ReactNode }) {
  return (
    <section className="mt-9">
      <div className="mb-1 flex min-h-11 items-center justify-between gap-3">
        <h2 className="section-label">{title}</h2>
        {action}
      </div>
      {children}
    </section>
  );
}

export function Empty({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="py-8">
      <p className="font-medium">{title}</p>
      <p className="mt-1 text-sm text-muted">{children}</p>
    </div>
  );
}
