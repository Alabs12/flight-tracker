import "server-only";
import postgres from "postgres";

type Sql = ReturnType<typeof postgres>;
const globalForDb = globalThis as unknown as { flightSql?: Sql };

/** Neon appends channel_binding, which postgres.js would forward as an unknown server setting. */
export function cleanUrl(raw: string): string {
  const url = new URL(raw);
  url.searchParams.delete("channel_binding");
  return url.toString();
}

/** Lazy, so that `next build` works without a database. One small pool per server instance. */
export function sql(): Sql {
  if (!globalForDb.flightSql) {
    const raw = process.env.DATABASE_URL;
    if (!raw) throw new Error("DATABASE_URL is not set");
    globalForDb.flightSql = postgres(cleanUrl(raw), {
      max: 3,
      idle_timeout: 20,
      connect_timeout: 15,
      prepare: false, // Neon's pooler
    });
  }
  return globalForDb.flightSql;
}
