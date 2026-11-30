import type { Point } from "@/lib/history";
import type { Airport, Fare, Trip } from "@/lib/types";
import { TripRow } from "./trip-row";

/** One row per trip, cheapest first. */
export function TripList({ trips, fares, points, airports, now }: { trips: Trip[]; fares: Record<number, Fare>; points: Record<string, Point[]>; airports: Record<string, Airport>; now: number }) {
  const pick = (ids: number[]) => ids.map((id) => fares[id]).filter(Boolean);
  return (
    <div className="group-list">
      {trips.map((t) => {
        const id = `${t.trip_key}/${t.vacation_days}`;
        const a = airports[t.dest_in];
        return <TripRow key={id} trip={t} out={pick(t.out_ids)} ret={pick(t.ret_ids)} points={points[id] ?? []} cities={a ? { [t.dest_in]: { city: a.city, country: a.country } } : {}} now={now} />;
      })}
    </div>
  );
}
