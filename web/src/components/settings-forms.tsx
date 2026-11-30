"use client";

import { useActionState } from "react";
import { addOrigin, saveOrigins, saveSettings, saveUser, type Result } from "@/lib/actions";
import { SETTING_GROUPS, type SettingDef } from "@/lib/settings";

function Status({ state }: { state: Result }) {
  return state && <span role="status" className={`text-sm ${state.ok ? "text-good" : "text-bad"}`}>{state.message}</span>;
}

type Origin = { iata: string; city: string; origin_group: string; after_work: string; half_day: string };

export function OriginForms({ origins }: { origins: Origin[] }) {
  const [state, action, pending] = useActionState(saveOrigins, null);
  const [added, add, adding] = useActionState(addOrigin, null);
  return (
    <div className="card p-4">
      <form action={action}>
        <div className="grid gap-x-4 gap-y-3 sm:grid-cols-2">
          {origins.map((o) => (
            <fieldset key={o.iata} className="grid grid-cols-[1fr_7rem_7rem] items-end gap-2">
              <legend className="sr-only">{o.iata}</legend>
              <span className="pb-2 text-sm"><span className="font-medium">{o.iata}</span> <span className="text-muted">{o.city}</span></span>
              <label><span className="label">After work</span><input className="field" type="time" name={`after_${o.iata}`} defaultValue={o.after_work} required /></label>
              <label><span className="label">Half day</span><input className="field" type="time" name={`half_${o.iata}`} defaultValue={o.half_day} required /></label>
            </fieldset>
          ))}
        </div>
        <div className="mt-4 flex items-center gap-3"><button className="btn btn-primary" disabled={pending}>Save times</button><Status state={state} /></div>
      </form>
      <form action={add} className="mt-5 flex flex-wrap items-end gap-3 border-t border-line pt-4">
        <label><span className="label">Add origin</span><input className="field !w-24" name="iata" maxLength={3} placeholder="MUC" autoCapitalize="characters" required /></label>
        <label><span className="label">Group</span><select className="field" name="group" defaultValue="only_if_cheap"><option value="core">core</option><option value="only_if_cheap">only if cheap</option></select></label>
        <button className="btn" disabled={adding}>Add</button><Status state={added} />
      </form>
    </div>
  );
}

type Person = { id: number; name: string; chat: string | null; isOwner: boolean; active: boolean; hasPassword: boolean };

export function UserForm({ user }: { user: Person | null }) {
  const [state, action, pending] = useActionState(saveUser, null);
  return (
    <form action={action} className={user ? "card p-4" : ""}>
      <input type="hidden" name="id" value={user?.id ?? ""} />
      <div className="grid gap-3 sm:grid-cols-3">
        <label><span className="label">Name{user?.isOwner && " (owner)"}</span><input className="field" name="name" defaultValue={user?.name ?? ""} required maxLength={40} /></label>
        <label><span className="label">Telegram chat id</span><input className="field" name="chat" inputMode="numeric" defaultValue={user?.chat ?? ""} /></label>
        {!user?.isOwner && (
          <label><span className="label">{user?.hasPassword ? "New password (empty = keep)" : "Password"}</span><input className="field" type="password" name="password" autoComplete="new-password" minLength={10} /></label>
        )}
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-3">
        {user && !user.isOwner && <label className="chip"><input type="checkbox" name="active" defaultChecked={user.active} />Active</label>}
        <button className="btn" disabled={pending}>{user ? "Save" : "Add friend"}</button>
        <Status state={state} />
      </div>
    </form>
  );
}

const show = (def: SettingDef, value: unknown): string => {
  const v = value ?? def.fallback;
  if (def.type === "list") return Array.isArray(v) ? v.join(", ") : "";
  if (def.type === "json") return JSON.stringify(typeof v === "object" ? { ...(def.fallback as object), ...(v as object) } : def.fallback);
  return String(v);
};

export function SettingsForm({ values }: { values: Record<string, unknown> }) {
  const [state, action, pending] = useActionState(saveSettings, null);
  return (
    <form action={action} className="space-y-4">
      {SETTING_GROUPS.map((g) => (
        <fieldset key={g.title} className="card p-4">
          <legend className="sr-only">{g.title}</legend>
          <h3 className="mb-3 font-medium">{g.title}</h3>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {g.items.map((def) => (
              <label key={def.key} className={def.type === "json" ? "sm:col-span-2" : ""}>
                <span className="label">{def.label}</span>
                {def.type === "switch" ? (
                  <select className="field" name={def.key} defaultValue={show(def, values[def.key])}><option value="true">on</option><option value="false">off</option></select>
                ) : (
                <input className={`field ${def.type === "json" ? "font-mono !text-sm" : ""}`} type={def.type === "time" ? "time" : "text"} inputMode={def.type === "number" ? "decimal" : undefined} name={def.key} defaultValue={show(def, values[def.key])} />
                )}
                {def.help && <span className="mt-1 block text-xs text-muted">{def.help}</span>}
              </label>
            ))}
          </div>
        </fieldset>
      ))}
      <div className="flex items-center gap-3"><button className="btn btn-primary" disabled={pending}>Save engine settings</button><Status state={state} /></div>
    </form>
  );
}
