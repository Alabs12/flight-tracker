"use client";

import { useState, type ReactNode } from "react";
import { DAY_MINUTES, type Filters, type TimeRange } from "@/lib/filters";
import { airline, count, euroShort, minuteClock } from "@/lib/format";
import type { Facets, Option } from "@/lib/search";
import { RangeSlider, Slider } from "../ui";
import { toggle, type SearchData, type Set } from "./common";

const STOPS = ["Direct", "1 stop", "2+ stops"];
const SHORT_LIST = 7;

function Group({ title, value, children }: { title: string; value?: string; children: ReactNode }) {
  return (
    <fieldset className="border-t border-line py-4 first:border-t-0">
      <legend className="float-left flex w-full items-baseline justify-between gap-3">
        <span className="text-[0.9375rem] font-semibold">{title}</span>
        {value && <span className="text-[0.8125rem] text-muted">{value}</span>}
      </legend>
      <div className="clear-left pt-2">{children}</div>
    </fieldset>
  );
}

function CheckRow({ label, option, checked, onChange }: { label: string; option: Option<unknown> | undefined; checked: boolean; onChange: () => void }) {
  return (
    <label className={`-mx-2 flex min-h-11 cursor-pointer items-center gap-3 rounded-lg px-2 hover:bg-raised ${!option && !checked ? "opacity-45" : ""}`}>
      <input type="checkbox" className="check" checked={checked} disabled={!option && !checked} onChange={onChange} />
      <span className="min-w-0 flex-1 truncate text-sm">{label}</span>
      <span className="text-[0.8125rem] text-muted">{option ? euroShort(option.price) : "none"}</span>
    </label>
  );
}

/** Long lists start short; chosen entries stay in sight. */
function Checks({ options, chosen, name, onChange }: { options: Option<string>[]; chosen: string[]; name: (key: string) => string; onChange: (next: string[]) => void }) {
  const [all, setAll] = useState(false);
  const gone = chosen.filter((key) => !options.some((o) => o.key === key));
  const shown = all ? options : options.filter((o, i) => i < SHORT_LIST || chosen.includes(o.key));
  return (
    <>
      {[...shown.map((o) => o.key), ...gone].map((key) => (
        <CheckRow key={key} label={name(key)} option={options.find((o) => o.key === key)} checked={chosen.includes(key)} onChange={() => onChange(toggle(chosen, key))} />
      ))}
      {options.length > SHORT_LIST && <button type="button" className="link" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${options.length}`}</button>}
    </>
  );
}

function Times({ title, value, onChange }: { title: string; value: TimeRange | null; onChange: (v: TimeRange | null) => void }) {
  const range = value ?? [0, DAY_MINUTES];
  return (
    <Group title={title} value={value ? `${minuteClock(range[0])} – ${minuteClock(range[1])}` : "Any time"}>
      <RangeSlider label={title} value={range as [number, number]} max={DAY_MINUTES} step={30} format={minuteClock} onChange={(v) => onChange(v[0] === 0 && v[1] === DAY_MINUTES ? null : v)} />
    </Group>
  );
}

export function PriceGroup({ f, limit: own, ceiling, set }: { f: Filters; limit: number | null; ceiling: number; set: Set }) {
  const limit = own ?? ceiling; // World: no limit
  const max = Math.max(ceiling, limit);
  const shown = f.maxPrice ?? limit;
  return (
    <div className="flex items-center gap-3">
      <div className="min-w-0 flex-1"><Slider label="Max price" value={Math.min(shown, max)} min={10} max={max} step={5} text={euroShort(shown)} onChange={(v) => set({ maxPrice: v })} /></div>
      <PriceInput key={f.maxPrice ?? "limit"} value={f.maxPrice} limit={own} set={set} />
    </div>
  );
}

function PriceInput({ value, limit, set }: { value: number | null; limit: number | null; set: Set }) {
  const [text, setText] = useState(value === null ? "" : String(value));
  const apply = () => {
    const n = Number(text.replace(",", "."));
    set({ maxPrice: text.trim() !== "" && Number.isFinite(n) && n > 0 ? n : null });
  };
  return (
    <span className="flex items-center gap-1.5 text-muted">
      <input className="input !min-h-10 !w-20 text-right" inputMode="decimal" aria-label="Max price in euros" value={text} placeholder={limit === null ? "any" : String(limit)} onChange={(e) => setText(e.target.value)} onBlur={apply} onKeyDown={(e) => e.key === "Enter" && apply()} />
      €
    </span>
  );
}

/** Left column on wide screens, bottom sheet on the phone. */
export function FilterPanel({ f, facets, mode, limit, ceiling, countryName, set }: { f: Filters; facets: Facets; mode: SearchData["mode"]; limit: number | null; ceiling: number; countryName: (cc: string) => string; set: Set }) {
  const vacation = [...new Set([...facets.vacation.map((o) => o.key), ...(f.maxVacation === null ? [] : [f.maxVacation])])].sort((a, b) => a - b);
  const days = vacation.length > 8 ? vacation.filter((v) => Number.isInteger(v) || v === f.maxVacation) : vacation; // World: a chip per whole day is enough
  return (
    <div>
      <Group title="Stops">
        {STOPS.map((label, i) => (
          <CheckRow key={label} label={label} option={facets.stops.find((o) => o.key === i)} checked={f.stops.includes(i)} onChange={() => set({ stops: toggle(f.stops, i).sort() })} />
        ))}
      </Group>
      <Group title="Max price" value={f.maxPrice === null ? (limit === null ? "no limit" : "watch limit") : `up to ${euroShort(f.maxPrice)}`}>
        <PriceGroup f={f} limit={limit} ceiling={ceiling} set={set} />
      </Group>
      <Times title="Departure time" value={f.departure} onChange={(departure) => set({ departure })} />
      <Times title="Return time" value={f.return} onChange={(v) => set({ return: v })} />
      <Group title="Vacation days">
        <div className="flex flex-wrap gap-2 pt-1">
          {[null, ...days].map((v) => (
            <button key={String(v)} type="button" className="chip !min-h-10 !px-3" aria-pressed={f.maxVacation === v} aria-label={v === null ? "Any vacation days" : `At most ${v} vacation days`} onClick={() => set({ maxVacation: f.maxVacation === v ? null : v })}>
              {v === null ? "Any" : v === 0 ? "0" : `≤ ${v}`}
            </button>
          ))}
        </div>
      </Group>
      <Group title="Airlines">
        {facets.airlines.length || f.airlines.length ? <Checks options={facets.airlines} chosen={f.airlines} name={airline} onChange={(airlines) => set({ airlines })} /> : <p className="text-sm text-muted">None in these results.</p>}
      </Group>
      {mode !== "tunisia" && (
        <Group title="Country">
          {facets.countries.length || f.countries.length ? <Checks options={facets.countries} chosen={f.countries} name={countryName} onChange={(countries) => set({ countries })} /> : <p className="text-sm text-muted">None in these results.</p>}
        </Group>
      )}
      <Group title="Self-transfer">
        <label className="flex min-h-11 cursor-pointer items-center justify-between gap-3">
          <span className="text-sm">Show separate tickets<span className="block text-[0.8125rem] text-muted">{facets.separate ? `${count(facets.separate)} trip${facets.separate === 1 ? "" : "s"}, no protection if delayed` : "None in these results"}</span></span>
          <input type="checkbox" role="switch" className="switch" aria-label="Self-transfer" checked={f.selfTransfer} onChange={(e) => set({ selfTransfer: e.target.checked })} />
        </label>
      </Group>
    </div>
  );
}
