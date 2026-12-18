"use client";

import { useState, useTransition, type ReactNode } from "react";
import { deleteWatch, saveWatch } from "@/lib/actions";
import { Note } from "./search/journey";
import { bandNights, type WatchInput } from "@/lib/watch-schema";

type Origin = { iata: string; city: string; origin_group: string };
type PatternInput = WatchInput["patterns"][number];
type BandInput = WatchInput["bands"][number];
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

const codes = (text: string) => [...new Set(text.toUpperCase().split(/[^A-Z]+/).filter(Boolean))];

function Num({ label, value, onChange, step = 1, hint, nullable, none = "no limit" }: { label: string; value: number | null | undefined; onChange: (v: number | null) => void; step?: number; hint?: string; nullable?: boolean; none?: string }) {
  const [text, setText] = useState(value == null ? "" : String(value));
  return (
    <label className="row">
      <span className="row-label">{label}{hint && <span className="block text-xs text-muted">{hint}</span>}</span>
      <input
        className="input" inputMode="decimal" value={text} placeholder={nullable ? none : undefined}
        onChange={(e) => {
          const raw = e.target.value;
          setText(raw);
          const n = Number(raw.replace(",", "."));
          if (raw.trim() === "") onChange(nullable ? null : 0);
          else if (Number.isFinite(n)) onChange(n);
        }}
        data-step={step}
      />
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

function Switch({ label, checked, onChange }: { label: string; checked: boolean; onChange: (v: boolean) => void }) {
  return (
    <label className="row cursor-pointer">
      <span className="row-label">{label}</span>
      <input type="checkbox" role="switch" className="switch" checked={checked} onChange={(e) => onChange(e.target.checked)} />
    </label>
  );
}

function Group({ title, note, children }: { title: string; note?: string; children: ReactNode }) {
  return (
    <section className="break-inside-avoid pt-6">
      <h2 className="section-title mb-2">{title}</h2>
      {note && <p className="mb-3 text-[0.8125rem] text-muted">{note}</p>}
      <div className="group-list">{children}</div>
    </section>
  );
}

function Days({ legend, value, onChange }: { legend: string; value: number[]; onChange: (v: number[]) => void }) {
  return (
    <fieldset className="px-4 py-3">
      <legend className="float-left mb-2 w-full text-[0.9375rem]">{legend}{value.length === 0 && <span className="text-muted"> any day</span>}</legend>
      <div className="clear-left grid grid-cols-7 gap-1 [&_.chip]:justify-center [&_.chip]:px-0 [&_.chip]:text-[0.8125rem]">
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
  const world = w.mode === "world";
  const extra = origins.filter((o) => !w.origins.includes(o.iata));
  const band = (i: number, changes: Partial<BandInput>) => set({ bands: w.bands.map((b, j) => (j === i ? { ...b, ...changes } : b)) });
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
    <form onSubmit={(e) => { e.preventDefault(); submit(); }}>
      <div className="gap-6 min-[900px]:columns-2">
      <Group title="Watch">
        <label className="row"><span className="row-label">Name</span><input className="input" value={w.name} onChange={(e) => set({ name: e.target.value })} required maxLength={60} /></label>
        <Switch label="Active" checked={w.active} onChange={(active) => set({ active })} />
        <Switch label="Telegram alerts" checked={w.alerts_enabled} onChange={(alerts_enabled) => set({ alerts_enabled })} />
      </Group>

      <Group title="Airports">
        <fieldset className="px-4 py-3">
          <legend className="float-left mb-2 w-full text-[0.9375rem]">From, and back to any of these</legend>
          <div className="clear-left flex flex-wrap gap-2">
            {origins.map((o) => (
              <Check
                key={o.iata} label={`${o.iata} ${o.city}${o.origin_group === "only_if_cheap" ? " (only if cheap)" : ""}`} checked={w.origins.includes(o.iata)}
                onChange={(on) => set({ origins: on ? [...w.origins, o.iata] : w.origins.filter((x) => x !== o.iata) })}
              />
            ))}
          </div>
        </fieldset>
        {world && extra.length > 0 && (
          <fieldset className="px-4 py-3">
            <legend className="float-left mb-2 w-full text-[0.9375rem]">Beyond Europe also from</legend>
            <div className="clear-left flex flex-wrap gap-2">
              {extra.map((o) => (
                <Check key={o.iata} label={`${o.iata} ${o.city}`} checked={w.far_origins.includes(o.iata)} onChange={(on) => set({ far_origins: on ? [...w.far_origins, o.iata] : w.far_origins.filter((x) => x !== o.iata) })} />
              ))}
            </div>
          </fieldset>
        )}
        {tunisia ? (
          <fieldset className="px-4 py-3">
            <legend className="float-left mb-2 w-full text-[0.9375rem]">Tunisian airports</legend>
            <div className="clear-left flex flex-wrap gap-2">
              {["TUN", "NBE", "MIR"].map((d) => (
                <Check key={d} label={d} checked={codes(dests).includes(d)} onChange={(on) => { setResult(null); setDests((on ? [...codes(dests), d] : codes(dests).filter((x) => x !== d)).join(", ")); }} />
              ))}
            </div>
          </fieldset>
        ) : (
          <label className="row">
            <span className="row-label">Only to<span className="block text-xs text-muted">airport codes</span></span>
            <input className="input" value={dests} onChange={(e) => { setResult(null); setDests(e.target.value); }} placeholder="anywhere" autoCapitalize="characters" />
          </label>
        )}
      </Group>

      <Group title="Price" note={world ? "Trips are judged by how far they are below the usual price." : "Own limits apply to trips touching that airport. Empty = the max price."}>
        {tunisia && <Num label="Message cap, €" nullable none="formula only" value={w.alert_below_eur} onChange={(v) => set({ alert_below_eur: v })} hint="Optional: never a message above this. The deal price itself comes from the formula in Settings" />}
        {world ? (
          <Num label="Max price per trip, €" nullable value={w.max_price_eur >= 10_000 ? null : w.max_price_eur} onChange={(v) => set({ max_price_eur: v ?? 10_000 })} />
        ) : (
          <Num label="Max price per trip, €" value={w.max_price_eur} onChange={(v) => set({ max_price_eur: v ?? 0 })} />
        )}
        {!world && w.origins.map((o) => (
          <Num
            key={o} label={`Own limit ${o}, €`} nullable value={w.max_price_by_origin[o] ?? null}
            onChange={(v) => {
              const next = { ...w.max_price_by_origin };
              if (v) next[o] = v;
              else delete next[o];
              set({ max_price_by_origin: next });
            }}
          />
        ))}
      </Group>

      {world && (
        <section className="break-inside-avoid pt-6">
          <h2 className="section-title mb-2">Distance bands</h2>
          <p className="mb-3 text-[0.8125rem] text-muted">The next 12 months are always searched. Distances are measured from the airport you leave from.</p>
          <div className="space-y-4">
            {w.bands.map((b, i) => {
              const from = i ? w.bands[i - 1].to_km : 0;
              const [low, high] = bandNights(b);
              const last = i === w.bands.length - 1;
              return (
                <div key={b.name} className="group-list" role="group" aria-label={`Band ${b.name}`}>
                  <div className="row"><span className="font-medium">{last ? `Over ${from} km` : `${from} to ${b.to_km} km`}</span><span className="text-sm text-muted">{low === high ? low : `${low} to ${high}`} nights</span></div>
                  {!last && <Num label="Up to, km" value={b.to_km} onChange={(v) => band(i, { to_km: v })} />}
                  <Num label="Vacation days from" nullable step={0.5} none="any" value={b.vac_min} onChange={(v) => band(i, { vac_min: v })} />
                  <Num label="Vacation days to" nullable step={0.5} none="any" value={b.vac_max} onChange={(v) => band(i, { vac_max: v })} hint="Trips outside the range are not shown" />
                  <Num label="Nights from" nullable none={b.vac_min ? "follows" : "any"} value={b.nights_min} onChange={(v) => band(i, { nights_min: v })} />
                  <Num label="Nights to" nullable none={b.vac_max ? "follows" : "any"} value={b.nights_max} onChange={(v) => band(i, { nights_max: v })} hint="Empty: follows from the vacation days and the weekends around them" />
                  <Num label="Most stops per direction" value={b.max_stops} onChange={(v) => band(i, { max_stops: v ?? 0 })} />
                  <Switch label="Vacation days cost points" checked={b.penalise} onChange={(penalise) => band(i, { penalise })} />
                  <Switch label="Must contain a Saturday" checked={b.weekend} onChange={(weekend) => band(i, { weekend })} />
                </div>
              );
            })}
          </div>
        </section>
      )}

      {!world && <Group title="When">
        <Num label="Nights from" value={w.nights_min} onChange={(v) => set({ nights_min: v ?? 0 })} />
        <Num label="Nights to" value={w.nights_max} onChange={(v) => set({ nights_max: v ?? 0 })} />
        <Num label="Max vacation days" nullable step={0.5} value={w.max_vacation_days} onChange={(v) => set({ max_vacation_days: v })} hint="Half days allowed" />
        <label className="row"><span className="row-label">Earliest departure</span><input type="date" className="input" value={w.date_from ?? ""} onChange={(e) => set({ date_from: e.target.value || null })} /></label>
        <label className="row"><span className="row-label">Latest departure</span><input type="date" className="input" value={w.date_to ?? ""} onChange={(e) => set({ date_to: e.target.value || null })} /></label>
      </Group>}

      {!tunisia && !world && (
        <section className="break-inside-avoid pt-6">
          <h2 className="section-title mb-2">Day patterns</h2>
          <p className="mb-3 text-[0.8125rem] text-muted">A trip must fit one enabled pattern. Without any, the nights range above applies to every day.</p>
          <div className="space-y-4">
            {w.patterns.map((p, i) => (
              <div key={i} className="group-list">
                <div className="row">
                  <input className="input font-medium" aria-label="Pattern name" value={p.name} onChange={(e) => pattern(i, { name: e.target.value })} maxLength={40} />
                  <label className="flex min-h-11 items-center"><input type="checkbox" role="switch" className="switch" aria-label={`${p.name} enabled`} checked={p.enabled} onChange={(e) => pattern(i, { enabled: e.target.checked })} /></label>
                </div>
                <Days legend="Leave on" value={p.out_dow} onChange={(out_dow) => pattern(i, { out_dow })} />
                <Days legend="Return on" value={p.ret_dow} onChange={(ret_dow) => pattern(i, { ret_dow })} />
                <label className="row">
                  <span className="row-label">Leave</span>
                  <select className="input" value={p.depart} onChange={(e) => pattern(i, { depart: e.target.value as PatternInput["depart"] })}>
                    <option value="after_work">after work</option>
                    <option value="half_day">after a half day</option>
                    <option value="any">any time</option>
                  </select>
                </label>
                <Num label="Nights from" nullable value={p.nights_min} onChange={(v) => pattern(i, { nights_min: v })} />
                <Num label="Nights to" nullable value={p.nights_max} onChange={(v) => pattern(i, { nights_max: v })} />
                <Num label="Max vacation days" nullable step={0.5} value={p.max_vacation_days} onChange={(v) => pattern(i, { max_vacation_days: v })} />
                <button type="button" className="row w-full text-left text-[0.9375rem] text-bad hover:bg-raised" onClick={() => set({ patterns: w.patterns.filter((_, j) => j !== i) })}>Remove pattern</button>
              </div>
            ))}
          </div>
          <button
            type="button" className="btn mt-4" disabled={w.patterns.length >= 12}
            onClick={() => set({ patterns: [...w.patterns, { name: "Custom", out_dow: [], ret_dow: [], depart: "any", nights_min: 2, nights_max: 4, max_vacation_days: 2, enabled: true }] })}
          >
            Add pattern
          </button>
        </section>
      )}

      {!tunisia && !world && (
        <Group title="Stops">
          <Switch label="Allow stops and self-transfer" checked={w.max_stops > 0} onChange={(on) => set({ max_stops: on ? 1 : 0 })} />
          {w.max_stops > 0 && (
            <>
              <Num label="Longest stopover, hours" value={w.max_stopover_hours} onChange={(v) => set({ max_stopover_hours: v ?? 48 })} />
              <label className="row">
                <span className="row-label">Also connecting to<span className="block text-xs text-muted">max 5 airports</span></span>
                <input className="input" value={interesting} onChange={(e) => { setResult(null); setInteresting(e.target.value); }} placeholder="LIS, TFS" autoCapitalize="characters" />
              </label>
              <div className="px-4 py-3"><Note>Self-transfer trips are separate tickets. If the first flight is late, the second one is lost.</Note></div>
            </>
          )}
        </Group>
      )}

      </div>
      <div className="mt-8 flex flex-wrap items-center gap-3">
        <button className="btn btn-primary" disabled={pending}>{pending ? "Saving…" : "Save watch"}</button>
        {id !== null &&
          (sure ? (
            <>
              <button type="button" className="btn !text-bad" disabled={pending} onClick={() => start(() => deleteWatch(id))}>Delete this watch</button>
              <button type="button" className="btn" onClick={() => setSure(false)}>Keep</button>
            </>
          ) : (
            <button type="button" className="btn" onClick={() => setSure(true)}>Delete…</button>
          ))}
        {result && <span role="status" className={`text-sm ${result.ok ? "text-good" : "text-bad"}`}>{result.message}</span>}
      </div>
    </form>
  );
}
