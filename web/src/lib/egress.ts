import "server-only";
import { after } from "next/server";
import { sql } from "./db";
import { estimateBytes } from "./wire";

/**
 * What the app reads from the database, added up per request and written once after the response
 * (`egress_daily`, reader 'web'). Neon's free plan counts it with the fetcher's in its 5 GB a month.
 */
let pending = { bytes: 0, queries: 0 };
let scheduled = false;

async function flush(): Promise<void> {
  scheduled = false;
  const { bytes, queries } = pending;
  pending = { bytes: 0, queries: 0 };
  if (!queries) return;
  await sql()`
    INSERT INTO egress_daily (day, reader, bytes, queries) VALUES ((now() AT TIME ZONE 'UTC')::date, 'web', ${bytes}, ${queries})
    ON CONFLICT (day, reader) DO UPDATE SET bytes = egress_daily.bytes + EXCLUDED.bytes, queries = egress_daily.queries + EXCLUDED.queries`.catch(() => {
    // the count is an estimate: a lost one must never break a page
  });
}

/** Counts a query's rows and gives them back. */
export function metered<T>(rows: T): T {
  pending.bytes += estimateBytes(rows);
  pending.queries += 1;
  if (!scheduled) {
    scheduled = true;
    try {
      after(flush);
    } catch {
      void flush(); // outside a request (build): write at once
    }
  }
  return rows;
}
