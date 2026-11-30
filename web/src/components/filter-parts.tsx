export function Chips({ legend, name, options, selected }: { legend: string; name: string; options: { value: string; label: string }[]; selected: string[] }) {
  return (
    <fieldset>
      <legend className="label">{legend}</legend>
      <div className="flex flex-wrap gap-1.5">
        {options.map((o) => (
          <label key={o.value} className="chip">
            <input type="checkbox" name={name} value={o.value} defaultChecked={selected.includes(o.value)} />
            {o.label}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

export function NumberField({ label, name, value, placeholder, step = 1 }: { label: string; name: string; value: number | null; placeholder: string; step?: number }) {
  return (
    <div>
      <label className="label" htmlFor={`f-${name}`}>{label}</label>
      <input id={`f-${name}`} className="field" type="number" min={0} step={step} name={name} defaultValue={value ?? ""} placeholder={placeholder} inputMode="decimal" />
    </div>
  );
}

export function WatchPicker({ watches, current }: { watches: { id: number; name: string }[]; current: number }) {
  if (watches.length < 2) return null;
  return (
    <div>
      <label className="label" htmlFor="f-watch">Watch</label>
      <select id="f-watch" name="watch" className="field" defaultValue={current}>
        {watches.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
      </select>
    </div>
  );
}

export function Empty({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="card p-8 text-center">
      <h2 className="font-semibold">{title}</h2>
      <p className="mx-auto mt-1 max-w-md text-muted">{children}</p>
    </div>
  );
}
