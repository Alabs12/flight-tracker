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
    <>
      <form action={action}>
        <div className="group-list">
          <div className="row !min-h-9 text-[0.8125rem] text-muted"><span>Airport</span><span className="grid grid-cols-2 gap-2"><span className="w-[7.5rem]">After work</span><span className="w-[7.5rem]">Half day</span></span></div>
          {origins.map((o) => (
            <fieldset key={o.iata} className="row">
              <legend className="sr-only">{o.iata}</legend>
              <span className="min-w-0 truncate text-[0.9375rem]">{o.iata} <span className="text-muted max-[559px]:hidden">{o.city}</span></span>
              <span className="grid flex-none grid-cols-2 gap-2">
                <input aria-label={`${o.iata} after work`} className="input !w-[7.5rem] flex-none" type="time" name={`after_${o.iata}`} defaultValue={o.after_work} required />
                <input aria-label={`${o.iata} half day`} className="input !w-[7.5rem] flex-none" type="time" name={`half_${o.iata}`} defaultValue={o.half_day} required />
              </span>
            </fieldset>
          ))}
        </div>
        <div className="mt-4 flex items-center gap-3"><button className="btn btn-primary" disabled={pending}>Save times</button><Status state={state} /></div>
      </form>
      <form action={add} className="mt-6">
        <div className="group-list">
          <label className="row"><span className="row-label">Add origin</span><input className="input" name="iata" maxLength={3} placeholder="MUC" autoCapitalize="characters" required /></label>
          <label className="row"><span className="row-label">Group</span><select className="input" name="group" defaultValue="only_if_cheap"><option value="core">core</option><option value="only_if_cheap">only if cheap</option></select></label>
        </div>
        <div className="mt-4 flex items-center gap-3"><button className="btn" disabled={adding}>Add</button><Status state={added} /></div>
      </form>
    </>
  );
}

type Person = { id: number; name: string; chat: string | null; isOwner: boolean; active: boolean; hasPassword: boolean };

export function UserForm({ user }: { user: Person | null }) {
  const [state, action, pending] = useActionState(saveUser, null);
  return (
    <form action={action}>
      <input type="hidden" name="id" value={user?.id ?? ""} />
      <div className="group-list">
        <label className="row"><span className="row-label">Name{user?.isOwner && " (owner)"}</span><input className="input" name="name" defaultValue={user?.name ?? ""} required maxLength={40} /></label>
        <label className="row"><span className="row-label">Telegram chat id</span><input className="input" name="chat" inputMode="numeric" defaultValue={user?.chat ?? ""} /></label>
        {!user?.isOwner && (
          <label className="row"><span className="row-label">{user?.hasPassword ? "New password" : "Password"}</span><input className="input" type="password" name="password" autoComplete="new-password" minLength={10} placeholder={user?.hasPassword ? "keep" : "10 characters"} /></label>
        )}
        {user && !user.isOwner && <label className="row cursor-pointer"><span className="row-label">Active</span><input type="checkbox" role="switch" className="switch" name="active" defaultChecked={user.active} /></label>}
      </div>
      <div className="mt-4 flex flex-wrap items-center gap-3">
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
    <form action={action}>
      <div className="gap-6 min-[1024px]:columns-2">
      {SETTING_GROUPS.map((g) => (
        <fieldset key={g.title} className="mb-6 break-inside-avoid">
          <legend className="mb-2 text-sm font-semibold">{g.title}</legend>
          <div className="group-list">
            {g.items.map((def) => {
              const id = `s-${def.key}`;
              const text = (
                <span className="min-w-0">
                  <label htmlFor={id} className="block text-[0.9375rem]">{def.label}</label>
                  {def.help && <span className="block text-xs text-muted">{def.help}</span>}
                </span>
              );
              const wide = def.type === "json" || def.type === "list";
              return (
                <div key={def.key} className={wide ? "space-y-2 px-4 py-3" : "row"}>
                  {text}
                  {def.type === "switch" ? (
                    <select id={id} className="input !w-24 flex-none" name={def.key} defaultValue={show(def, values[def.key])}><option value="true">on</option><option value="false">off</option></select>
                  ) : (
                    <input
                      id={id} className={`input ${wide ? "" : "!w-[7.5rem] flex-none"} ${def.type === "json" ? "!text-sm" : ""}`} type={def.type === "time" ? "time" : "text"}
                      inputMode={def.type === "number" ? "decimal" : undefined} name={def.key} defaultValue={show(def, values[def.key])}
                    />
                  )}
                </div>
              );
            })}
          </div>
        </fieldset>
      ))}
      </div>
      <div className="flex items-center gap-3"><button className="btn btn-primary" disabled={pending}>Save engine settings</button><Status state={state} /></div>
    </form>
  );
}
