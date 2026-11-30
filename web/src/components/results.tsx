import Link from "next/link";
import { asOf, count, day, euro, euroShort, priceChange, vacation } from "@/lib/format";
import { withParams, type Search } from "@/lib/filters";
import type { Point } from "@/lib/history";
import type { Airport, Trip } from "@/lib/types";
import { Hero } from "./hero";
import { PricesAsOf } from "./refresh-button";

/** Cheapest trip as the number of the page. */
export function TripHero({ trip, points, total, lastRun, airports }: { trip: Trip | null; points: Point[]; total: number; lastRun: Date | null; airports: Record<string, Airport> }) {
  const checked = lastRun ? asOf(lastRun) : null;
  const before = points.length > 1 ? points[points.length - 2].price : null;
  return (
    <Hero
      label="Cheapest trip"
      value={trip ? euro(trip.total) : "–"}
      detail={trip && `${trip.origin} → ${airports[trip.dest_in]?.city ?? trip.dest_in}, ${day(trip.out_date)} – ${day(trip.ret_date)}`}
      change={trip && before !== null ? priceChange(trip.total, before) : null}
      stats={[
        { label: "Max price", value: trip ? euroShort(trip.max_allowed) : "–", tone: trip ? (trip.total <= trip.max_allowed ? "good" : "bad") : undefined },
        { label: "Trips", value: count(total) },
        { label: "Vacation", value: trip ? vacation(trip.vacation_days, trip.vacation_estimated) : "–" },
      ]}
    >
      <PricesAsOf text={checked} />
    </Hero>
  );
}

/** What the list below is narrowed to, with a way back. */
export function Narrowed({ search, date, place, airports }: { search: Search; date: string | null; place: string | null; airports: Record<string, Airport> }) {
  if (!date && !place) return null;
  return (
    <span className="flex items-center gap-3 text-[0.8125rem] text-muted">
      {[place && (airports[place]?.city ?? place), date && `leaving ${day(date)}`].filter(Boolean).join(", ")}
      <Link className="link" scroll={false} replace href={withParams(search, { date: null, place: null })}>Show all</Link>
    </span>
  );
}
