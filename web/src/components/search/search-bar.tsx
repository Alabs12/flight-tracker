"use client";

import { useState, type ReactNode } from "react";
import type { Filters } from "@/lib/filters";
import { day, dayRange, euroShort } from "@/lib/format";
import { addDays } from "@/lib/dates";
import type { Destination } from "@/lib/search";
import { CloseSmall, SearchIcon } from "../icons";
import { Sheet, useDismiss } from "../ui";
import { cityOf, limitOf, toggle, type SearchData, type Set } from "./common";
import { PriceGroup } from "./filter-panel";

type Props = { f: Filters; data: SearchData; patterns: string[]; /** every stored destination, whatever the filters */ places: Destination[]; ceiling: number; set: Set; onWatch: (id: number) => void; onSearch: () => void };

const join = (parts: (string | false | null | undefined)[], otherwise: string) => parts.filter(Boolean).join(", ") || otherwise;

function nightsText(f: Filters, data: SearchData): string {
  if (f.nightsMin === null && f.nightsMax === null) return "";
  const [a, b] = [f.nightsMin ?? data.watch.nights_min, f.nightsMax ?? data.watch.nights_max];
  return a === b ? `${a} night${a === 1 ? "" : "s"}` : `${a}–${b} nights`;
}

/** What each field says when closed. */
export function fieldTexts(f: Filters, data: SearchData) {
  const explore = data.mode !== "tunisia";
  const limit = limitOf(data);
  const when = f.date ? day(f.date) : f.week ? dayRange(f.week, addDays(f.week, 2)) : "";
  return {
    from: f.origins.length === 1 ? `${cityOf(data.airports, f.origins[0])} (${f.origins[0]})` : join(f.origins, data.watch.origins.length > 3 ? `Any of ${data.watch.origins.length} airports` : data.watch.origins.join(", ")),
    to: explore ? (f.place ? `${cityOf(data.airports, f.place)} (${f.place})` : join(f.dests, "Anywhere")) : join(f.dests.length ? f.dests : f.place ? [f.place] : [], "All Tunisia"),
    dates: join([when, ...f.patterns, nightsText(f, data)], data.mode === "world" ? "Any date, 12 months" : explore ? "Any weekend" : `${data.watch.nights_min}–${data.watch.nights_max} nights, any date`),
    price: f.maxPrice !== null ? euroShort(f.maxPrice) : limit === null ? "No limit" : euroShort(limit),
  };
}

function Check({ code, name, on, onChange }: { code: string; name: string; on: boolean; onChange: () => void }) {
  return (
    <label className="-mx-2 flex min-h-11 cursor-pointer items-center gap-3 rounded-lg px-2 hover:bg-hover">
      <input type="checkbox" className="check" checked={on} onChange={onChange} />
      <span className="min-w-0 flex-1 truncate text-[0.9375rem]">{name}</span>
      <span className="text-sm text-muted">{code}</span>
    </label>
  );
}

function FromField({ f, data, set }: Props) {
  return (
    <>
      <p className="pb-1 text-[0.8125rem] text-muted">Out and back may use different airports of this choice. None means any.</p>
      {data.watch.origins.map((o) => <Check key={o} code={o} name={cityOf(data.airports, o)} on={f.origins.includes(o)} onChange={() => set({ origins: toggle(f.origins, o) })} />)}
    </>
  );
}

function ToField({ f, data, places, set }: Props) {
  const [text, setText] = useState("");
  if (data.mode === "tunisia") return <>{(data.watch.dests ?? []).map((d) => <Check key={d} code={d} name={cityOf(data.airports, d)} on={f.dests.includes(d)} onChange={() => set({ dests: toggle(f.dests, d), place: null })} />)}</>;
  const wanted = text.trim().toLowerCase();
  const found = places.filter((p) => !wanted || [p.code, data.airports[p.code]?.city, data.airports[p.code]?.country].some((x) => x?.toLowerCase().includes(wanted)));
  const item = "-mx-2 flex min-h-11 w-[calc(100%+1rem)] items-center gap-3 rounded-lg px-2 text-left hover:bg-hover";
  return (
    <>
      <input className="input mb-2" type="search" value={text} onChange={(e) => setText(e.target.value)} placeholder="City, country or code" aria-label="Find a destination" />
      <div className="max-h-72 overflow-y-auto px-2">
        {!wanted && <button type="button" className={`${item} font-medium ${f.place ? "" : "text-accent"}`} onClick={() => set({ place: null, dests: [], view: "everywhere" })}>Anywhere</button>}
        {found.map((p) => (
          <button key={p.code} type="button" aria-pressed={f.place === p.code} className={`${item} ${f.place === p.code ? "text-accent" : ""}`} onClick={() => set({ place: p.code, dests: [] })}>
            <span className="min-w-0 flex-1 truncate text-[0.9375rem]">{cityOf(data.airports, p.code)}, <span className="text-muted">{data.airports[p.code]?.country}</span></span>
            <span className={`text-sm font-semibold ${p.under ? "text-good" : "text-muted"}`}>{euroShort(p.best.trip.total)}</span>
          </button>
        ))}
        {!found.length && <p className="py-3 text-sm text-muted">No stored trips to “{text}”.</p>}
      </div>
    </>
  );
}

function Nights({ label, value, placeholder, onChange }: { label: string; value: number | null; placeholder: number; onChange: (v: number | null) => void }) {
  return (
    <label className="block flex-1">
      <span className="field-label mb-1 block">{label}</span>
      <input className="input" type="number" min={0} max={60} inputMode="numeric" value={value ?? ""} placeholder={String(placeholder)} onChange={(e) => onChange(e.target.value === "" ? null : Math.min(60, Math.max(0, Math.round(Number(e.target.value)))))} />
    </label>
  );
}

function DatesField({ f, data, patterns, set }: Props) {
  return (
    <div className="space-y-4">
      {patterns.length > 0 && (
        <fieldset>
          <legend className="field-label mb-2">{data.mode === "world" ? "Distance" : "Day pattern"}</legend>
          <div className="flex flex-wrap gap-2">
            {patterns.map((p) => <button key={p} type="button" className="chip" aria-pressed={f.patterns.includes(p)} onClick={() => set({ patterns: toggle(f.patterns, p) })}>{p}</button>)}
          </div>
        </fieldset>
      )}
      <div className="flex gap-3">
        <Nights label="Nights from" value={f.nightsMin} placeholder={data.watch.nights_min} onChange={(nightsMin) => set({ nightsMin })} />
        <Nights label="Nights to" value={f.nightsMax} placeholder={data.watch.nights_max} onChange={(nightsMax) => set({ nightsMax })} />
      </div>
      <label className="block">
        <span className="field-label mb-1 block">Leave on</span>
        <input className="input" type="date" min={data.today} value={f.date ?? ""} onChange={(e) => set({ date: e.target.value || null, week: null })} />
      </label>
      {(f.date || f.week || f.patterns.length > 0 || f.nightsMin !== null || f.nightsMax !== null) && (
        <button type="button" className="link" onClick={() => set({ date: null, week: null, patterns: [], nightsMin: null, nightsMax: null })}>Any date</button>
      )}
    </div>
  );
}

function PriceField({ f, data, ceiling, set }: Props) {
  return (
    <>
      <PriceGroup f={f} limit={limitOf(data)} ceiling={ceiling} set={set} />
      <p className="text-[0.8125rem] text-muted">{f.maxPrice === null ? (limitOf(data) === null ? "World has no price limit: the deal % counts." : "Now the limits of the watch apply, also the stricter ones per airport.") : "Per trip, out and back, 1 adult."}</p>
      {f.maxPrice !== null && <button type="button" className="link" onClick={() => set({ maxPrice: null })}>{limitOf(data) === null ? "No limit" : "Use the watch limit"}</button>}
    </>
  );
}

const FIELDS: { key: "from" | "to" | "dates" | "price"; label: string; Body: (p: Props) => ReactNode }[] = [
  { key: "from", label: "From", Body: FromField },
  { key: "to", label: "To", Body: ToField },
  { key: "dates", label: "Dates", Body: DatesField },
  { key: "price", label: "Max price", Body: PriceField },
];

function Field({ label, text, body, width, right }: { label: string; text: string; body: ReactNode; width: string; right?: boolean }) {
  const [open, setOpen] = useState(false);
  const box = useDismiss(open, () => setOpen(false));
  return (
    <div ref={box} className="relative min-w-0">
      <button type="button" className="field" aria-expanded={open} aria-haspopup="dialog" onClick={() => setOpen(!open)}>
        <span className="field-label">{label}</span>
        <span className="w-full truncate text-[0.9375rem] font-semibold">{text}</span>
      </button>
      {open && <div role="dialog" aria-label={label} className={`menu absolute top-[calc(100%+0.5rem)] z-40 p-4 ${width} ${right ? "right-0" : "left-0"}`}>{body}</div>}
    </div>
  );
}

const Travellers = () => (
  <div className="field" title="Prices are for 1 adult">
    <span className="field-label">Travellers</span>
    <span className="truncate text-[0.9375rem] font-semibold">1 adult</span>
  </div>
);

/** A flight search form over the stored trips: every edit filters at once, nothing is fetched. */
export function SearchBar(p: Props) {
  const [open, setOpen] = useState(false);
  const texts = fieldTexts(p.f, p.data);
  const watch = p.data.watches.length > 1 && (
    <select className="input !min-h-10 !w-auto max-w-full text-sm" aria-label="Watch" value={p.data.watch.id} onChange={(e) => p.onWatch(Number(e.target.value))}>
      {p.data.watches.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
    </select>
  );
  return (
    <section aria-label="Search flights">
      {watch && <div className="mb-3">{watch}</div>}
      <div className="card hidden grid-cols-[1.15fr_1.15fr_1.35fr_0.7fr_0.75fr_auto] items-center gap-1 p-2 min-[1024px]:grid">
        {FIELDS.slice(0, 3).map(({ key, label, Body }) => <Field key={key} label={label} text={texts[key]} width={key === "to" ? "w-[22rem]" : "w-80"} body={<Body {...p} />} />)}
        <Travellers />
        <Field label="Max price" text={texts.price} width="w-80" right body={<PriceField {...p} />} />
        <button type="button" className="btn btn-primary ml-2 !min-h-[3.75rem] !px-6" onClick={p.onSearch}><SearchIcon />Search</button>
      </div>

      <button type="button" className="card flex w-full items-center gap-3 p-3.5 text-left min-[1024px]:hidden" aria-haspopup="dialog" onClick={() => setOpen(true)}>
        <span className="flex size-10 flex-none items-center justify-center rounded-xl bg-accent text-accent-ink"><SearchIcon /></span>
        <span className="min-w-0 flex-1">
          <span className="block truncate font-semibold">{texts.from} → {texts.to}</span>
          <span className="block truncate text-[0.8125rem] text-muted">{texts.dates} · 1 adult · {texts.price === "No limit" ? "any price" : `max ${texts.price}`}</span>
        </span>
      </button>
      <Sheet
        title="Search" open={open} onClose={() => setOpen(false)}
        footer={<button type="button" className="btn btn-primary w-full" onClick={() => { setOpen(false); p.onSearch(); }}><SearchIcon />Search</button>}
      >
        {FIELDS.map(({ key, label, Body }) => (
          <section key={key} className="border-b border-line py-4 last:border-0">
            <h3 className="mb-2 font-semibold">{label}</h3>
            <Body {...p} />
          </section>
        ))}
        <p className="pb-4 text-sm text-muted">1 adult. Prices are per person.</p>
      </Sheet>
    </section>
  );
}

/** Dates and the place in use, each with a way back. */
export function ActiveChips({ f, data, set }: { f: Filters; data: SearchData; set: Set }) {
  const chips: [string, string, Partial<Filters>][] = [];
  if (f.date) chips.push(["date", `Leaving ${day(f.date)}`, { date: null }]);
  if (f.week) chips.push(["week", dayRange(f.week, addDays(f.week, 2)), { week: null }]);
  if (f.place) chips.push(["place", cityOf(data.airports, f.place), { place: null }]);
  if (!chips.length) return null;
  return (
    <>
      {chips.map(([key, label, changes]) => (
        <button key={key} type="button" className="chip !min-h-9" aria-label={`Remove ${label}`} onClick={() => set(changes)}>{label}<CloseSmall className="text-muted" /></button>
      ))}
    </>
  );
}
