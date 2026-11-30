import type { ReactNode } from "react";

export function PageHead({ title, detail, children }: { title: string; detail?: ReactNode; children?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3 pb-6 pt-6 min-[720px]:pt-9">
      <div className="min-w-0">
        <h1 className="text-2xl font-semibold tracking-tight min-[720px]:text-[1.75rem]">{title}</h1>
        {detail && <p className="mt-1 text-sm text-muted">{detail}</p>}
      </div>
      {children && <div className="flex flex-wrap items-center gap-3">{children}</div>}
    </div>
  );
}

export function Section({ title, note, children, className = "mt-9" }: { title: string; note?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={className}>
      <h2 className="section-title">{title}</h2>
      {note && <p className="mt-1 text-sm text-muted">{note}</p>}
      <div className="mt-3">{children}</div>
    </section>
  );
}

/** Nothing to show, and what to do about it. */
export function Empty({ title, icon, children, action }: { title: string; icon?: ReactNode; children: ReactNode; action?: ReactNode }) {
  return (
    <div className="card flex flex-col items-center px-6 py-12 text-center">
      {icon && <span className="mb-4 flex size-12 items-center justify-center rounded-full bg-raised text-muted">{icon}</span>}
      <p className="text-lg font-semibold">{title}</p>
      <p className="mt-1 max-w-md text-sm text-muted">{children}</p>
      {action && <div className="mt-5 flex flex-wrap justify-center gap-3">{action}</div>}
    </div>
  );
}

export type Tone = "good" | "bad" | undefined;
export const toneClass = (tone: Tone) => (tone === "good" ? "text-good" : tone === "bad" ? "text-bad" : "");

export function Stat({ label, value, note, tone }: { label: string; value: ReactNode; note?: ReactNode; tone?: Tone }) {
  return (
    <div className="card p-4">
      <p className="field-label">{label}</p>
      <p className={`mt-1 text-2xl font-bold tracking-tight ${toneClass(tone)}`}>{value}</p>
      {note && <p className="mt-0.5 text-[0.8125rem] text-muted">{note}</p>}
    </div>
  );
}
