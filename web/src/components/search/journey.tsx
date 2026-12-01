import { airline, clock, day, duration } from "@/lib/format";
import type { Journey, Stop } from "@/lib/search";
import { Plane, Warning } from "../icons";

/** A circle with the airline's code. Not a logo on purpose. */
export function AirlineBadge({ code }: { code: string }) {
  return <span className="badge" title={airline(code)}>{code || <Plane size={14} className="text-muted" />}</span>;
}

export const stopsText = (stops: Stop[]) => (stops.length === 0 ? "Direct" : `${stops.length} stop${stops.length === 1 ? "" : "s"} ${stops.map((s) => s.code).join(", ")}`);

function Point({ time, code, plus, estimated, notBefore, right }: { time: string | null; code: string; plus?: number; estimated?: boolean; notBefore?: string | null; right?: boolean }) {
  return (
    <div className={`min-w-[3.25rem] flex-none min-[720px]:min-w-[3.75rem] ${right ? "mr-3" : "text-right"}`}>
      <p className="relative inline-block whitespace-nowrap text-lg font-semibold leading-6 min-[720px]:text-xl">
        {time ? `${estimated ? "~" : ""}${clock(time)}` : notBefore ? <span className="text-sm font-medium">after {clock(notBefore)}</span> : <span className="text-muted" title="Time on the booking page">–:–</span>}
        {Boolean(plus) && <sup className="absolute -top-1 left-full pl-0.5 text-[0.6875rem] font-semibold text-accent" title={`Arrives ${plus} day${plus === 1 ? "" : "s"} later`}>+{plus}</sup>}
      </p>
      <p className="text-[0.8125rem] text-muted">{code}</p>
    </div>
  );
}

/** One direction: badge, departure, line with stops, arrival. */
export function JourneyRow({ journey: j, word, otherAirport }: { journey: Journey | null; word: "Out" | "Back"; otherAirport?: boolean }) {
  if (!j) return <p className="py-4 text-sm text-muted">{word}: this flight is no longer stored.</p>;
  const names = j.carriers.map(airline).join(" + ") || "Airline on the booking page";
  return (
    <div className="py-2.5">
      <p className="mb-1.5 flex flex-wrap gap-x-2 text-[0.8125rem] text-muted">
        <span><span className="font-medium text-ink">{word}</span> {day(j.dep.date)}</span>
        <span className="truncate">{names}{otherAirport && `, to ${j.arr.code}`}</span>
      </p>
      <div className="flex items-center gap-2 min-[720px]:gap-4">
        <span className="flex flex-none">{(j.carriers.length ? j.carriers.slice(0, 2) : [""]).map((c) => <AirlineBadge key={c} code={c} />)}</span>
        <Point time={j.dep.time} code={j.dep.code} notBefore={j.dep.notBefore} />
        <div className="min-w-0 flex-1 text-center" aria-label={j.unknown ? "Flights and stops on Kiwi.com" : [duration(j.minutes, j.estimated), stopsText(j.stops)].filter(Boolean).join(", ")}>
          <p className="truncate text-[0.8125rem] text-muted">{duration(j.minutes, j.estimated) || " "}</p>
          <div className="relative my-1 flex h-2 items-center" aria-hidden>
            <span className="h-px w-full bg-[#4a5872]" />
            <span className="absolute inset-x-0 flex justify-evenly">
              {j.stops.map((s, i) => <span key={i} data-stop={s.code} className={`size-2 rounded-full ring-2 ring-surface ${s.transfer ? "border-2 border-ink bg-surface" : "bg-ink"}`} />)}
            </span>
          </div>
          <p className={`truncate text-[0.8125rem] ${j.stops.length ? "text-ink" : "text-muted"}`}>{j.unknown ? "flights on Kiwi.com" : stopsText(j.stops)}</p>
        </div>
        <Point time={j.arr.time} code={j.arr.code} estimated={j.arr.estimated} plus={j.arr.plusDays} right />
      </div>
    </div>
  );
}

export function Note({ children }: { children: React.ReactNode }) {
  return <p className="note"><Warning className="mt-0.5 flex-none" />{children}</p>;
}
