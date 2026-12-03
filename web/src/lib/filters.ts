export type Search = Record<string, string | string[] | undefined>;
export type Sort = "cheapest" | "best" | "fastest" | "deal";
export const SORTS: Sort[] = ["cheapest", "best", "fastest", "deal"];
/** Explore: weekends, or anywhere in the world. */
export type TripLength = "weekend" | "world";
export const defaultSort = (trip: TripLength): Sort => (trip === "world" ? "deal" : "cheapest");
/** Minutes after midnight. */
export type TimeRange = [number, number];
export const DAY_MINUTES = 1440;

export type Filters = {
  trip: TripLength;
  watch: number | null;
  origins: string[];
  dests: string[];
  countries: string[];
  patterns: string[];
  nightsMin: number | null;
  nightsMax: number | null;
  maxVacation: number | null;
  maxPrice: number | null;
  /** One departure day. */
  date: string | null;
  /** The Friday of one departure weekend. */
  week: string | null;
  /** 0, 1 or 2 (= 2 and more). Empty = any. */
  stops: number[];
  airlines: string[];
  departure: TimeRange | null;
  return: TimeRange | null;
  selfTransfer: boolean;
  /** Explore hides places already visited unless this is on (they are dimmed then). */
  showVisited: boolean;
  group: boolean;
  view: "everywhere" | "trips";
  /** null = where there is room for it. */
  map: boolean | null;
  calendar: boolean;
  /** Destination chosen on the map, in the grid or in the search bar. */
  place: string | null;
  sort: Sort;
};

const one = (value: string | string[] | undefined) => [value ?? ""].flat()[0] ?? "";

const list = (value: string | string[] | undefined, pattern: RegExp): string[] =>
  [...new Set([value ?? []].flat().flatMap((v) => v.split(",")).map((v) => v.trim()).filter((v) => pattern.test(v)))];

const num = (value: string | string[] | undefined, min: number, max: number): number | null => {
  const text = one(value);
  if (text === "") return null;
  const n = Number(text.replace(",", "."));
  return Number.isFinite(n) && n >= min && n <= max ? n : null;
};

const date = (value: string | string[] | undefined): string | null => {
  const text = one(value);
  return /^\d{4}-\d{2}-\d{2}$/.test(text) && !Number.isNaN(Date.parse(text)) ? text : null;
};

const times = (value: string | string[] | undefined): TimeRange | null => {
  const found = /^(\d{1,4})-(\d{1,4})$/.exec(one(value));
  if (!found) return null;
  const range: TimeRange = [Number(found[1]), Number(found[2])];
  return range[0] <= range[1] && range[1] <= DAY_MINUTES && (range[0] > 0 || range[1] < DAY_MINUTES) ? range : null;
};

export function parseFilters(search: Search): Filters {
  const sort = one(search.sort) as Sort;
  const trip: TripLength = one(search.trip) === "world" ? "world" : "weekend";
  return {
    trip,
    watch: num(search.watch, 1, 1e9),
    origins: list(search.origin, /^[A-Z]{3}$/),
    dests: list(search.dest, /^[A-Z]{3}$/),
    countries: list(search.country, /^[A-Z]{2}$/),
    patterns: [search.pattern ?? []].flat().filter(Boolean),
    nightsMin: num(search.nmin, 0, 60),
    nightsMax: num(search.nmax, 0, 60),
    maxVacation: num(search.vac, 0, 60),
    maxPrice: num(search.max, 0, 100_000),
    date: date(search.date),
    week: date(search.week),
    stops: one(search.stops) === "direct" ? [0] : list(search.stops, /^[012]$/).map(Number),
    airlines: list(search.air, /^[A-Z0-9]{2}$/),
    departure: times(search.dep),
    return: times(search.ret),
    selfTransfer: one(search.self) !== "0",
    showVisited: one(search.visited) === "show",
    group: one(search.group) === "1",
    view: ["trips", "list", "map"].includes(one(search.view)) ? "trips" : "everywhere",
    map: one(search.map) === "1" || one(search.view) === "map" ? true : one(search.map) === "0" ? false : null,
    calendar: one(search.cal) === "1",
    place: list(search.place, /^[A-Z]{3}$/)[0] ?? null,
    sort: SORTS.includes(sort) ? sort : defaultSort(trip),
  };
}

/** The address of a filter state; parseFilters reads it back. */
export function filterQuery(f: Filters): string {
  const p = new URLSearchParams();
  const all = (key: string, values: (string | number)[]) => values.forEach((v) => p.append(key, String(v)));
  const some = (key: string, value: string | number | null) => value !== null && p.set(key, String(value));
  if (f.trip === "world") p.set("trip", "world");
  some("watch", f.watch);
  all("origin", f.origins);
  all("dest", f.dests);
  some("place", f.place);
  all("country", f.countries);
  all("pattern", f.patterns);
  some("nmin", f.nightsMin);
  some("nmax", f.nightsMax);
  some("vac", f.maxVacation);
  some("max", f.maxPrice);
  some("date", f.date);
  some("week", f.week);
  all("stops", f.stops);
  all("air", f.airlines);
  some("dep", f.departure && f.departure.join("-"));
  some("ret", f.return && f.return.join("-"));
  if (!f.selfTransfer) p.set("self", "0");
  if (f.showVisited) p.set("visited", "show");
  if (f.group) p.set("group", "1");
  if (f.view === "trips") p.set("view", "trips");
  if (f.map !== null) p.set("map", f.map ? "1" : "0");
  if (f.calendar) p.set("cal", "1");
  if (f.sort !== defaultSort(f.trip)) p.set("sort", f.sort);
  const text = p.toString();
  return text && `?${text}`;
}

/** Everything that narrows the results; trip length, view, map, calendar, sort and grouping stay. */
export const CLEARED: Partial<Filters> = {
  origins: [], dests: [], countries: [], patterns: [], nightsMin: null, nightsMax: null, maxVacation: null, maxPrice: null, date: null, week: null,
  stops: [], airlines: [], departure: null, return: null, selfTransfer: true, place: null,
};

/** How many groups of the sidebar are in use. */
export const sidebarCount = (f: Filters): number =>
  [f.stops.length, f.airlines.length, f.departure, f.return, f.maxPrice !== null, f.maxVacation !== null, !f.selfTransfer, f.countries.length].filter(Boolean).length;
