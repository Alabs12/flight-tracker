"use client";

import { useState, useTransition } from "react";
import { deleteWatch, saveWatch } from "@/lib/actions";
import type { WatchInput } from "@/lib/watch-schema";

type Origin = { iata: string; city: string; origin_group: string };
type PatternInput = WatchInput["patterns"][number];
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

const codes = (text: string) => [...new Set(text.toUpperCase().split(/[^A-Z]+/).filter(Boolean))];

function Num({ label, value, onChange, step = 1, hint, nullable }: { label: string; value: number | null | undefined; onChange: (v: number | null) => void; step?: number; hint?: string; nullable?: boolean }) {
  const [text, setText] = useState(value == null ? "" : String(value));
  return (
    <label className="block">
      <span className="label">{label}</span>
      <input
        className="field" inputMode="decimal" value={text} placeholder={nullable ? "no limit" : undefined}
        onChange={(e) => {
          const raw = e.target.value;
          setText(raw);
          const n = Number(raw.replace(",", "."));
          if (raw.trim() === "") onChange(nullable ? null : 0);
          else if (Number.isFinite(n)) onChange(n);
        }}
        data-step={step}
      />
      {hint && <span className="mt-1 block text-xs text-muted">{hint}</span>}
    </label>
  );
}

function Check({ label, checked, onChange }: { label: string; checked: boolean; onChange: (v: boolean) => void }) {
  return (
    <label className="chip">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      {label}
    </label>
  );
}

function Days({ legend, value, onChange }: { legend: string; value: number[]; onChange: (v: number[]) => void }) {
  return (
    <fieldset>
      <legend className="label">{legend}{value.length === 0 && " (any day)"}</legend>
      <div className="flex flex-wrap gap-1">
        {DAYS.map((name, i) => (
          <Check key={name} label={name} checked={value.includes(i + 1)} onChange={(on) => onChange(on ? [...value, i + 1].sort() : value.filter((d) => d !== i + 1))} />
        ))}
      </div>
    </fieldset>
  );
}

export function WatchEditor({ id, initial, origins }: { id: number | null; initial: WatchInput; origins: Origin[] }) {
  const [w, setW] = useState(initial);
  const [dests, setDests] = useState((initial.dests ?? []).join(", "));
  const [interesting, setInteresting] = useState(initial.interesting_dests.join(", "));
  const [result, setResult] = useState<{ ok: boolean; message: string } | null>(null);
  const [sure, setSure] = useState(false);
  const [pending, start] = useTransition();
  const tunisia = w.mode === "tunisia";
  const set = (changes: Partial<WatchInput>) => {
    setResult(null);
    setW((old) => ({ ...old, ...changes }));
  };
  const pattern = (i: number, changes: Partial<PatternInput>) => set({ patterns: w.patterns.map((p, j) => (j === i ? { ...p, ...changes } : p)) });

  const submit = () =>
    start(async () => {
      const list = codes(dests);
      const payload = { ...w, dests: tunisia ? list : list.length ? list : null, interesting_dests: codes(interesting) };
      setResult(await saveWatch(id, payload));
    });

  return (
    <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); submit(); }}>
      <section className="card space-y-4 p-4">
        <label className="block">
          <span className="label">Name</span>
          <input className="field" value={w.name} onChange={(e) => set({ name: e.target.value })} required maxLength={60} />
        </label>
        <div className="flex flex-wrap gap-1.5">
          <Check label="Active" checked={w.active} onChange={(active) => set({ active })} />
          <Check label="Telegram alerts" checked={w.alerts_enabled} onChange={(alerts_enabled) => set({ alerts_enabled })} />
        </div>
      </section>

      <section className="card space-y-4 p-4">
        <h2 className="font-semibold">Airports</h2>
        <fieldset>
          <legend className="label">From, and back to any of these</legend>
          <div className="flex flex-wrap gap-1.5">
            {origins.map((o) => (
              <Check
                key={o.iata} label={`${o.iata} ${o.city}${o.origin_group === "only_if_cheap" ? " (only if cheap)" : ""}`} checked={w.origins.includes(o.iata)}
                onChange={(on) => set({ origins: on ? [...w.origins, o.iata] : w.origins.filter((x) => x !== o.iata) })}
              />
            ))}
          </div>
        </fieldset>
        {tunisia ? (
          <fieldset>
            <legend className="label">Tunisian airports</legend>
            <div className="flex flex-wrap gap-1.5">
              {["TUN", "NBE", "MIR"].map((d) => (
                <Check key={d} label={d} checked={codes(dests).includes(d)} onChange={(on) => { setResult(null); setDests((on ? [...codes(dests), d] : codes(dests).filter((x) => x !== d)).join(", ")); }} />
              ))}
            </div>
          </fieldset>
        ) : (
          <label className="block">
            <span className="label">Only these destinations (airport codes; empty = anywhere)</span>
            <input className="field" value={dests} onChange={(e) => { setResult(null); setDests(e.target.value); }} placeholder="anywhere" autoCapitalize="characters" />
          </label>
        )}
      </section>

      <section className="card space-y-4 p-4">
        <h2 className="font-semibold">Price</h2>
        <div className="grid gap-4 sm:grid-cols-3">
          <Num label="Max price per trip (€)" value={w.max_price_eur} onChange={(v) => set({ max_price_eur: v ?? 0 })} />
        </div>
        <fieldset>
          <legend className="label">Own limit for trips touching an airport (€, empty = the limit above)</legend>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-6">
            {w.origins.map((o) => (
              <Num
                key={o} label={o} nullable value={w.max_price_by_origin[o] ?? null}
                onChange={(v) => {
                  const next = { ...w.max_price_by_origin };
                  if (v) next[o] = v;
                  else delete next[o];
                  set({ max_price_by_origin: next });
                }}
              />
            ))}
          </div>
        </fieldset>
      </section>

      <section className="card space-y-4 p-4">
        <h2 className="font-semibold">When</h2>
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-5">
          <Num label="Nights from" value={w.nights_min} onChange={(v) => set({ nights_min: v ?? 0 })} />
          <Num label="Nights to" value={w.nights_max} onChange={(v) => set({ nights_max: v ?? 0 })} />
          <Num label="Max vacation days" nullable step={0.5} value={w.max_vacation_days} onChange={(v) => set({ max_vacation_days: v })} hint="Half days allowed" />
          <label className="block"><span className="label">Earliest departure</span><input type="date" className="field" value={w.date_from ?? ""} onChange={(e) => set({ date_from: e.target.value || null })} /></label>
          <label className="block"><span className="label">Latest departure</span><input type="date" className="field" value={w.date_to ?? ""} onChange={(e) => set({ date_to: e.target.value || null })} /></label>
        </div>
      </section>

      {!tunisia && (
        <section className="card space-y-4 p-4">
          <h2 className="font-semibold">Day patterns</h2>
          <p className="text-sm text-muted">A trip must fit one enabled pattern. Without any, the nights range above applies to every day.</p>
          {w.patterns.map((p, i) => (
            <div key={i} className="space-y-3 rounded-lg border border-line p-3">
              <div className="flex flex-wrap items-center gap-2">
                <input className="field !w-48" aria-label="Pattern name" value={p.name} onChange={(e) => pattern(i, { name: e.target.value })} maxLength={40} />
                <Check label="Enabled" checked={p.enabled} onChange={(enabled) => pattern(i, { enabled })} />
                <button type="button" className="btn ml-auto" onClick={() => set({ patterns: w.patterns.filter((_, j) => j !== i) })}>Remove</button>
              </div>
              <div className="grid gap-3 md:grid-cols-2">
                <Days legend="Leave on" value={p.out_dow} onChange={(out_dow) => pattern(i, { out_dow })} />
                <Days legend="Return on" value={p.ret_dow} onChange={(ret_dow) => pattern(i, { ret_dow })} />
              </div>
              <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                <label className="block">
                  <span className="label">Leave</span>
                  <select className="field" value={p.depart} onChange={(e) => pattern(i, { depart: e.target.value as PatternInput["depart"] })}>
                    <option value="after_work">after work</option>
                    <option value="half_day">after a half day</option>
                    <option value="any">any time</option>
                  </select>
                </label>
                <Num label="Nights from" nullable value={p.nights_min} onChange={(v) => pattern(i, { nights_min: v })} />
                <Num label="Nights to" nullable value={p.nights_max} onChange={(v) => pattern(i, { nights_max: v })} />
                <Num label="Max vacation days" nullable step={0.5} value={p.max_vacation_days} onChange={(v) => pattern(i, { max_vacation_days: v })} />
              </div>
            </div>
          ))}
          <button
            type="button" className="btn" disabled={w.patterns.length >= 12}
            onClick={() => set({ patterns: [...w.patterns, { name: "Custom", out_dow: [], ret_dow: [], depart: "any", nights_min: 2, nights_max: 4, max_vacation_days: 2, enabled: true }] })}
          >
            Add pattern
          </button>
        </section>
      )}

      {!tunisia && (
        <section className="card space-y-4 p-4">
          <h2 className="font-semibold">Stops</h2>
          <Check label="Allow stops and self-transfer" checked={w.max_stops > 0} onChange={(on) => set({ max_stops: on ? 1 : 0 })} />
          {w.max_stops > 0 && (
            <div className="grid gap-4 sm:grid-cols-2">
              <Num label="Longest stopover (hours)" value={w.max_stopover_hours} onChange={(v) => set({ max_stopover_hours: v ?? 48 })} />
              <label className="block">
                <span className="label">Also check connecting flights to (max 5 airports)</span>
                <input className="field" value={interesting} onChange={(e) => { setResult(null); setInteresting(e.target.value); }} placeholder="e.g. LIS, TFS" autoCapitalize="characters" />
              </label>
              <p className="rounded-lg bg-warn-bg px-3 py-2 text-sm text-warn-ink sm:col-span-2">⚠ Self-transfer trips are separate tickets. If the first flight is late, the second one is lost.</p>
            </div>
          )}
        </section>
      )}

      <div className="sticky bottom-0 -mx-4 flex flex-wrap items-center gap-3 border-t border-line bg-page/95 px-4 py-3 pb-[calc(0.75rem+env(safe-area-inset-bottom))] backdrop-blur">
        <button className="btn btn-primary" disabled={pending}>{pending ? "Saving…" : "Save watch"}</button>
        {result && <span role="status" className={`text-sm ${result.ok ? "text-good" : "text-bad"}`}>{result.message}</span>}
        {id !== null && (
          <span className="ml-auto">
            {sure ? (
              <span className="flex items-center gap-2 text-sm">
                Delete this watch?
                <button type="button" className="btn text-bad" disabled={pending} onClick={() => start(() => deleteWatch(id))}>Delete</button>
                <button type="button" className="btn" onClick={() => setSure(false)}>Keep</button>
              </span>
            ) : (
              <button type="button" className="btn" onClick={() => setSure(true)}>Delete…</button>
            )}
          </span>
        )}
      </div>
    </form>
  );
}
