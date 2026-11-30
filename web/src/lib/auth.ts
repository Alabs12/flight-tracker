import "server-only";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { cache } from "react";
import { sql } from "./db";
import { COOKIE, readToken } from "./session";

export type User = { id: number; name: string; isOwner: boolean; telegramChatId: string | null };

/** Checked against the database, so deactivating a friend ends the session at once. */
export const currentUser = cache(async (): Promise<User | null> => {
  const session = readToken((await cookies()).get(COOKIE)?.value);
  if (!session) return null;
  const [row] = await sql()`
    SELECT id, name, is_owner, telegram_chat_id FROM users WHERE id = ${session.userId} AND active`;
  return row ? { id: row.id, name: row.name, isOwner: row.is_owner, telegramChatId: row.telegram_chat_id } : null;
});

export async function requireUser(): Promise<User> {
  const user = await currentUser();
  if (!user) redirect("/login");
  return user;
}

export async function requireOwner(): Promise<User> {
  const user = await requireUser();
  if (!user.isOwner) redirect("/");
  return user;
}
