"use server";

import { revalidatePath } from "next/cache";
import { cookies, headers } from "next/headers";
import { redirect } from "next/navigation";
import type postgres from "postgres";
import { requireOwner, requireUser } from "./auth";
import { sql } from "./db";
import { dispatchFetch } from "./github";
import { COOKIE, createToken, hashPassword, safeEqual, SESSION_DAYS, verifyPassword } from "./session";
import { parseSetting, SETTINGS } from "./settings";
import { watchSchema } from "./watch-schema";

export type Result = { ok: boolean; message: string } | null;

const MAX_ATTEMPTS = 10;
const text = (form: FormData, key: string) => String(form.get(key) ?? "").trim();

// --- login -------------------------------------------------------------------------------------------

export async function login(_prev: Result, form: FormData): Promise<Result> {
  const password = String(form.get("password") ?? "");
  const h = await headers();
  const ip = h.get("x-real-ip") ?? h.get("x-forwarded-for")?.split(",").at(-1)?.trim() ?? "unknown";
  const s = sql();
  await s`DELETE FROM login_attempts WHERE attempted_at < now() - interval '1 day'`;
  // Record first, then count: parallel guesses cannot slip through together.
  await s`INSERT INTO login_attempts (ip) VALUES (${ip})`;
  const [{ n }] = await s`SELECT count(*)::int AS n FROM login_attempts WHERE ip = ${ip} AND attempted_at > now() - interval '15 minutes'`;
  if (n > MAX_ATTEMPTS) return { ok: false, message: "Too many attempts. Wait 15 minutes." };

  const userId = await matchUser(password);
  if (userId === null) return { ok: false, message: "Wrong password." };
  await s`DELETE FROM login_attempts WHERE ip = ${ip}`;
  (await cookies()).set(COOKIE, createToken(userId), {
    httpOnly: true,
    secure: process.env.NODE_ENV === "production" && process.env.INSECURE_COOKIE !== "1",
    sameSite: "lax",
    path: "/",
    maxAge: SESSION_DAYS * 86_400,
  });
  redirect("/");
}

/** APP_PASSWORD is the owner; a friend is whoever's own password matches. */
async function matchUser(password: string): Promise<number | null> {
  const main = process.env.APP_PASSWORD ?? "";
  if (!password || password.length > 200) return null;
  if (main && safeEqual(password, main)) {
    const [owner] = await sql()`SELECT id FROM users WHERE is_owner AND active ORDER BY id LIMIT 1`;
    return owner?.id ?? null;
  }
  const friends = await sql()`SELECT id, password_hash FROM users WHERE active AND NOT is_owner AND password_hash IS NOT NULL`;
  return friends.find((f) => verifyPassword(password, f.password_hash))?.id ?? null;
}

export async function logout(): Promise<void> {
  (await cookies()).delete(COOKIE);
  redirect("/login");
}

// --- refresh -----------------------------------------------------------------------------------------

export async function refreshNow(mode: "fetch" | "recompute"): Promise<{ ok: boolean; message: string }> {
  const user = await requireUser();
  if (mode !== "fetch" && mode !== "recompute") return { ok: false, message: "Unknown mode." };
  const s = sql();
  const minutes = mode === "fetch" ? 30 : 3;
  const [recent] = await s`
    SELECT created_at FROM dispatch_log WHERE workflow = ${mode} AND created_at > now() - make_interval(mins => ${minutes}) LIMIT 1`;
  if (recent) return { ok: false, message: `Already started less than ${minutes} minutes ago.` };
  const [running] = await s`
    SELECT 1 FROM runs WHERE source = 'total' AND status = 'running' AND started_at > now() - interval '14 minutes' LIMIT 1`;
  if (running) return { ok: false, message: "A run is in progress right now." };
  const result = await dispatchFetch(mode);
  if (result.ok) await s`INSERT INTO dispatch_log (user_id, workflow) VALUES (${user.id}, ${mode})`;
  return result;
}

// --- watches -----------------------------------------------------------------------------------------

export async function saveWatch(id: number | null, input: unknown): Promise<{ ok: boolean; message: string }> {
  const user = await requireUser();
  const parsed = watchSchema.safeParse(input);
  if (!parsed.success) return { ok: false, message: parsed.error.issues[0]?.message ?? "Please check the form." };
  const w = parsed.data;
  const s = sql();
  const codes = [...new Set([...w.origins, ...(w.dests ?? []), ...w.interesting_dests, ...w.far_origins])];
  const known = new Set((await s`SELECT iata FROM airports WHERE iata = ANY(${codes})`).map((r) => r.iata));
  const unknown = codes.filter((c) => !known.has(c));
  if (unknown.length) return { ok: false, message: `Unknown airport: ${unknown.join(", ")}` };
  const origins = new Set((await s`SELECT iata FROM origin_settings`).map((r) => r.iata));
  const noTimes = [...w.origins, ...w.far_origins].filter((o) => !origins.has(o));
  if (noTimes.length) return { ok: false, message: `Not an origin: ${noTimes.join(", ")}. Add it under Settings first.` };

  const row = {
    name: w.name, mode: w.mode, origins: w.origins, dests: w.dests, date_from: w.date_from, date_to: w.date_to,
    nights_min: w.nights_min, nights_max: w.nights_max, patterns: s.json(w.patterns as unknown as postgres.JSONValue), max_vacation_days: w.max_vacation_days,
    max_price_eur: w.max_price_eur, max_price_by_origin: s.json(w.max_price_by_origin), max_stops: w.max_stops,
    max_stopover_hours: w.max_stopover_hours, interesting_dests: w.interesting_dests, bands: s.json(w.bands as unknown as postgres.JSONValue), far_origins: w.mode === "world" ? w.far_origins : [],
    alert_below_eur: w.alert_below_eur, alerts_enabled: w.alerts_enabled, active: w.active,
  };
  if (id === null) {
    const [created] = await s`INSERT INTO watches ${s({ owner: user.id, ...row })} RETURNING id`;
    revalidatePath("/", "layout");
    redirect(`/watches/${created.id}?saved=1`);
  }
  const updated = await s`UPDATE watches SET ${s(row)}, updated_at = now() WHERE id = ${id} AND owner = ${user.id} RETURNING id`;
  if (!updated.length) return { ok: false, message: "This watch does not exist any more." };
  revalidatePath("/", "layout");
  return { ok: true, message: "Saved. Results change with the next run, or press Recompute." };
}

export async function deleteWatch(id: number): Promise<void> {
  const user = await requireUser();
  await sql()`DELETE FROM watches WHERE id = ${id} AND owner = ${user.id}`;
  revalidatePath("/", "layout");
  redirect("/watches");
}

// --- settings (shared by everyone, so owner only) ----------------------------------------------------

export async function saveOrigins(_prev: Result, form: FormData): Promise<Result> {
  await requireOwner();
  const s = sql();
  const rows = await s`SELECT iata FROM origin_settings`;
  const updates: { iata: string; after: string; half: string }[] = [];
  for (const { iata } of rows) {
    const after = text(form, `after_${iata}`);
    const half = text(form, `half_${iata}`);
    if (![after, half].every((t) => /^([01]\d|2[0-3]):[0-5]\d$/.test(t))) return { ok: false, message: `${iata}: use HH:MM` };
    if (half > after) return { ok: false, message: `${iata}: the half-day time must not be later than the after-work time` };
    updates.push({ iata, after, half });
  }
  await s.begin(async (tx) => {
    for (const u of updates) await tx`UPDATE origin_settings SET after_work_dep = ${u.after}, half_day_dep = ${u.half} WHERE iata = ${u.iata}`;
  });
  revalidatePath("/settings");
  return { ok: true, message: "Saved." };
}

export async function addOrigin(_prev: Result, form: FormData): Promise<Result> {
  await requireOwner();
  const iata = text(form, "iata").toUpperCase();
  const group = text(form, "group") === "only_if_cheap" ? "only_if_cheap" : "core";
  const s = sql();
  const [airport] = await s`SELECT iata FROM airports WHERE iata = ${iata}`;
  if (!airport) return { ok: false, message: "Unknown airport code." };
  await s`UPDATE airports SET is_origin = true, origin_group = ${group} WHERE iata = ${iata}`;
  await s`INSERT INTO origin_settings (iata, after_work_dep, half_day_dep) VALUES (${iata}, '19:30', '15:30') ON CONFLICT DO NOTHING`;
  revalidatePath("/settings");
  return { ok: true, message: `${iata} added. Tick it in a watch to use it.` };
}

export async function saveSettings(_prev: Result, form: FormData): Promise<Result> {
  await requireOwner();
  const s = sql();
  const changes: { key: string; value: unknown }[] = [];
  try {
    for (const def of SETTINGS) if (form.has(def.key)) changes.push({ key: def.key, value: parseSetting(def, text(form, def.key)) });
  } catch (error) {
    return { ok: false, message: error instanceof Error ? error.message : "Please check the values." };
  }
  await s.begin(async (tx) => {
    for (const { key, value } of changes) {
      const isDefault = JSON.stringify(value) === JSON.stringify(SETTINGS.find((d) => d.key === key)?.fallback);
      if (isDefault) await tx`DELETE FROM app_settings WHERE key = ${key}`;
      else
        await tx`INSERT INTO app_settings (key, value) VALUES (${key}, ${tx.json(value as postgres.JSONValue)})
                 ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()`;
    }
  });
  revalidatePath("/settings");
  return { ok: true, message: "Saved. Used from the next run on." };
}

// --- users -------------------------------------------------------------------------------------------

export async function saveUser(_prev: Result, form: FormData): Promise<Result> {
  const me = await requireOwner();
  const s = sql();
  const id = Number(text(form, "id")) || null;
  const name = text(form, "name");
  const chat = text(form, "chat") || null;
  const password = String(form.get("password") ?? "");
  const active = form.get("active") === "on";
  if (!name || name.length > 40) return { ok: false, message: "Please enter a name." };
  if (chat && !/^-?\d{3,20}$/.test(chat)) return { ok: false, message: "The Telegram chat id is a number." };
  if (password && password.length < 10) return { ok: false, message: "Use at least 10 characters for the password." };
  if (password && safeEqual(password, process.env.APP_PASSWORD ?? "")) return { ok: false, message: "Choose a password different from your own." };
  const hash = password ? hashPassword(password) : null;
  const [clash] = await s`SELECT 1 FROM users WHERE name = ${name} AND id IS DISTINCT FROM ${id}`;
  if (clash) return { ok: false, message: "This name is already in use." };
  if (id === null) {
    if (!hash) return { ok: false, message: "A friend needs a password." };
    await s`INSERT INTO users (name, telegram_chat_id, password_hash) VALUES (${name}, ${chat}, ${hash})`;
  } else {
    // The owner always logs in with APP_PASSWORD and cannot lock themself out.
    await s`UPDATE users SET name = ${name}, telegram_chat_id = ${chat},
              active = CASE WHEN is_owner THEN true ELSE ${active} END,
              password_hash = CASE WHEN is_owner THEN NULL ELSE COALESCE(${hash}, password_hash) END
            WHERE id = ${id}`;
  }
  revalidatePath("/settings");
  return { ok: true, message: id === me.id ? "Saved." : `Saved ${name}.` };
}

// --- visited places ----------------------------------------------------------------------------------

/** Marks places (metro keys such as "ro:bucharest") as visited, or not any more. Keys no airport has are ignored. */
export async function setVisited(metros: string[], on: boolean): Promise<Result> {
  const user = await requireUser();
  const keys = [...new Set(Array.isArray(metros) ? metros.filter((m) => typeof m === "string" && m.length > 3 && m.length <= 120) : [])].slice(0, 3000);
  if (!keys.length || typeof on !== "boolean") return { ok: false, message: "Nothing to change." };
  const s = sql();
  if (on)
    await s`INSERT INTO visited (owner, metro) SELECT ${user.id}, metro FROM airports WHERE metro = ANY(${keys}::text[]) GROUP BY metro ON CONFLICT DO NOTHING`;
  else await s`DELETE FROM visited WHERE owner = ${user.id} AND metro = ANY(${keys}::text[])`;
  revalidatePath("/explore");
  revalidatePath("/settings/visited");
  return { ok: true, message: `${keys.length === 1 ? "1 place" : `${keys.length} places`} ${on ? "marked as visited" : "removed"}.` };
}
