export function Chips({ legend, name, options, selected }: { legend: string; name: string; options: { value: string; label: string }[]; selected: string[] }) {
  if (!options.length) return null;
  return (
    <fieldset className="px-4 py-3">
      <legend className="float-left mb-2 w-full text-[0.9375rem]">{legend}</legend>
      <div className="clear-left flex flex-wrap gap-2">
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
    <div className="row">
      <label className="row-label" htmlFor={`f-${name}`}>{label}</label>
      <input id={`f-${name}`} className="input" type="number" min={0} step={step} name={name} defaultValue={value ?? ""} placeholder={placeholder} inputMode="decimal" />
    </div>
  );
}

export function SelectField({ label, name, value, options }: { label: string; name: string; value: string | number; options: { value: string | number; label: string }[] }) {
  return (
    <div className="row">
      <label className="row-label" htmlFor={`f-${name}`}>{label}</label>
      <select id={`f-${name}`} name={name} className="input" defaultValue={value}>
        {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </select>
    </div>
  );
}

export function SwitchField({ label, name, value, checked }: { label: string; name: string; value: string; checked: boolean }) {
  return (
    <label className="row cursor-pointer">
      <span className="row-label">{label}</span>
      <input type="checkbox" role="switch" className="switch" name={name} value={value} defaultChecked={checked} />
    </label>
  );
}

export function WatchPicker({ watches, current }: { watches: { id: number; name: string }[]; current: number }) {
  if (watches.length < 2) return null;
  return <SelectField label="Watch" name="watch" value={current} options={watches.map((w) => ({ value: w.id, label: w.name }))} />;
}
