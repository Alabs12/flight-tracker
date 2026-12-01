import type { Filters } from "@/lib/filters";
import type { SearchAirport, SearchData } from "@/lib/load-search";

export type Set = (changes: Partial<Filters>) => void;
export type Airports = Record<string, SearchAirport>;
export const cityOf = (airports: Airports, code: string) => airports[code]?.city ?? code;
export const toggle = <T,>(list: T[], value: T): T[] => (list.includes(value) ? list.filter((x) => x !== value) : [...list, value]);
/** The max price of a World watch that has none. */
export const NO_LIMIT = 10_000;
export const limitOf = (data: SearchData) => (data.watch.max_price_eur >= NO_LIMIT ? null : data.watch.max_price_eur);
export type { SearchData };
