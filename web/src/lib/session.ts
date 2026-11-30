import { createHmac, randomBytes, scryptSync, timingSafeEqual } from "node:crypto";

export const COOKIE = "ft_session";
export const SESSION_DAYS = 60;

export type Session = { userId: number; exp: number };

function secret(): string {
  const value = process.env.AUTH_SECRET ?? "";
  if (value.length < 32) throw new Error("AUTH_SECRET must be at least 32 characters long");
  return value;
}

function sign(body: string): string {
  return createHmac("sha256", secret()).update(body).digest("base64url");
}

export function safeEqual(a: string, b: string): boolean {
  // Comparing MACs of equal length leaks neither content nor length.
  const key = randomBytes(16);
  const mac = (s: string) => createHmac("sha256", key).update(s).digest();
  return timingSafeEqual(mac(a), mac(b));
}

export function createToken(userId: number, now = Date.now()): string {
  const body = Buffer.from(JSON.stringify({ u: userId, e: now + SESSION_DAYS * 86_400_000 })).toString("base64url");
  return `${body}.${sign(body)}`;
}

export function readToken(token: string | undefined, now = Date.now()): Session | null {
  if (!token) return null;
  const [body, mac, extra] = token.split(".");
  if (!body || !mac || extra !== undefined || !safeEqual(mac, sign(body))) return null;
  try {
    const data = JSON.parse(Buffer.from(body, "base64url").toString()) as { u: unknown; e: unknown };
    if (typeof data.u !== "number" || typeof data.e !== "number" || data.e < now) return null;
    return { userId: data.u, exp: data.e };
  } catch {
    return null;
  }
}

export function hashPassword(password: string): string {
  const salt = randomBytes(16);
  return `scrypt$${salt.toString("base64url")}$${scryptSync(password, salt, 32).toString("base64url")}`;
}

export function verifyPassword(password: string, stored: string): boolean {
  const [kind, salt, hash] = stored.split("$");
  if (kind !== "scrypt" || !salt || !hash) return false;
  const expected = Buffer.from(hash, "base64url");
  const actual = scryptSync(password, Buffer.from(salt, "base64url"), expected.length);
  return timingSafeEqual(actual, expected);
}
