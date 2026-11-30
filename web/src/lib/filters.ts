export type Search = Record<string, string | string[] | undefined>;

export type Filters = {
  watch: number | null;
  origins: string[];
  dests: string[];
  countries: string[];
  patterns: string[];
  nightsMin: number | null;
  nightsMax: number | null;
  maxVacation: number | null;
  maxPrice: number | null;
  date: string | null;
  stops: "any" | "direct";
  group: boolean;
  view: "list" | "map";
  /** Destination chosen on the map. */
  place: string | null;
};

const list = (value: string | string[] | undefined, pattern: RegExp): string[] =>
  [value ?? []].flat().flatMap((v) => v.split(",")).map((v) => v.trim()).filter((v) => pattern.test(v));

const num = (value: string | string[] | undefined, min: number, max: number): number | null => {
  const text = [value ?? ""].flat()[0];
  if (text === "") return null;
  const n = Number(text.replace(",", "."));
  return Number.isFinite(n) && n >= min && n <= max ? n : null;
};

export function parseFilters(search: Search): Filters {
  const date = [search.date ?? ""].flat()[0];
  return {
    watch: num(search.watch, 1, 1e9),
    origins: list(search.origin, /^[A-Z]{3}$/),
    dests: list(search.dest, /^[A-Z]{3}$/),
    countries: list(search.country, /^[A-Z]{2}$/),
    patterns: [search.pattern ?? []].flat().filter(Boolean),
    nightsMin: num(search.nmin, 0, 60),
    nightsMax: num(search.nmax, 0, 60),
    maxVacation: num(search.vac, 0, 60),
    maxPrice: num(search.max, 0, 100_000),
    date: /^\d{4}-\d{2}-\d{2}$/.test(date) && !Number.isNaN(Date.parse(date)) ? date : null,
    stops: search.stops === "direct" ? "direct" : "any",
    group: search.group === "1",
    view: search.view === "map" ? "map" : "list",
    place: list(search.place, /^[A-Z]{3}$/)[0] ?? null,
  };
}

/** Current query string with some keys replaced (null removes a key). */
export function withParams(search: Search, changes: Record<string, string | null>): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(search)) {
    if (key in changes) continue;
    for (const v of [value ?? []].flat()) if (v) params.append(key, v);
  }
  for (const [key, value] of Object.entries(changes)) if (value !== null) params.set(key, value);
  const text = params.toString();
  return text ? `?${text}` : "?";
}

/** One line for the closed filter group. */
export function filterSummary(f: Filters, watch: { max_price_eur: number }): string {
  const parts = [
    `max ${f.maxPrice ?? watch.max_price_eur} €`,
    f.origins.join(" "),
    f.dests.join(" "),
    f.countries.join(" "),
    f.patterns.join(", "),
    f.nightsMin !== null || f.nightsMax !== null ? `${f.nightsMin ?? ""}–${f.nightsMax ?? ""} nights` : "",
    f.maxVacation !== null ? `${f.maxVacation} days off` : "",
    f.stops === "direct" ? "direct" : "",
  ];
  return parts.filter(Boolean).join(" · ");
}
