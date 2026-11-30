import type { Filters } from "@/lib/filters";
import type { SearchAirport, SearchData } from "@/lib/load-search";

export type Set = (changes: Partial<Filters>) => void;
export type Airports = Record<string, SearchAirport>;
export const cityOf = (airports: Airports, code: string) => airports[code]?.city ?? code;
export const toggle = <T,>(list: T[], value: T): T[] => (list.includes(value) ? list.filter((x) => x !== value) : [...list, value]);
export type { SearchData };
