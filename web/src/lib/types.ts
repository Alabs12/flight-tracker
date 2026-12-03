export type Pattern = {
  name: string;
  out_dow: number[];
  ret_dow: number[];
  depart: "after_work" | "half_day" | "any";
  nights_min?: number | null;
  nights_max?: number | null;
  max_vacation_days?: number | null;
  enabled: boolean;
};

/** A distance band of a World watch. null: no limit (km, vacation days), or "follows from the vacation days" (nights). */
export type Band = {
  name: string;
  to_km: number | null;
  nights_min: number | null;
  nights_max: number | null;
  vac_min: number | null;
  vac_max: number | null;
  penalise: boolean;
  max_stops: number;
  weekend: boolean;
};

export type Watch = {
  id: number;
  name: string;
  mode: "tunisia" | "explore" | "world";
  origins: string[];
  dests: string[] | null;
  date_from: string | null;
  date_to: string | null;
  nights_min: number;
  nights_max: number;
  patterns: Pattern[];
  max_vacation_days: number | null;
  max_price_eur: number;
  max_price_by_origin: Record<string, number>;
  max_stops: number;
  max_stopover_hours: number;
  interesting_dests: string[];
  bands: Band[];
  far_origins: string[];
  /** Tunisia: message when price plus vacation-day cost is at most this. */
  alert_below_eur: number | null;
  alerts_enabled: boolean;
  active: boolean;
};

export type Fare = {
  id: number;
  origin: string;
  dest: string;
  dep_date: string;
  dep_time: string | null;
  dep_not_before: string | null;
  arr_date: string | null;
  arr_time: string | null;
  arr_estimated: boolean;
  carrier: string;
  flight_no: string;
  stops: number;
  via: string[];
  separate_tickets: boolean;
  price: number;
  bag_label: string;
  /** Half of a return ticket: only sold together with the other direction. */
  bundle: boolean;
  duration_min: number | null;
  source: string;
  sources: { source: string; price: number }[];
  booking_url: string;
  last_seen: Date;
};

export type DealLabel = "" | "deal" | "mistake";
/** One direction of a sweep price: date and departure, flight not known. */
export type OfferLeg = { origin: string; dest: string; dep_date: string; dep_time: string | null; arr_date: string | null; arr_time: string | null; price: number; booking_url: string };

export type Trip = {
  watch_id: number;
  trip_key: string;
  vacation_days: number;
  vacation_estimated: boolean;
  origin: string;
  dest_in: string;
  dest_out: string;
  return_to: string;
  out_date: string;
  ret_date: string;
  nights: number;
  pattern: string;
  total: number;
  max_allowed: number;
  open_jaw: boolean;
  self_transfer: boolean;
  stops: number;
  out_ids: number[];
  ret_ids: number[];
  warnings: string[];
  /** legs: two prices; bundle: a return ticket; offer: the price of a city and week, flights not known yet. */
  kind: "legs" | "bundle" | "offer";
  band: string;
  offer: [OfferLeg, OfferLeg] | null;
  /** "usually" */
  expected: number | null;
  /** % below usually */
  deal_pct: number | null;
  /** the same after penalties */
  deal_score: number | null;
  deal_label: DealLabel;
  /** Holiday name(s) when the trip bridges a weekday holiday with 0.5 to 2 vacation days, else "". */
  bridge: string;
};

/** `metro`: airports of one city share it ("ro:bucharest"); visited places are stored by it. */
export type Airport = { iata: string; city: string; country: string; country_code: string; lat: number; lon: number; tz: string; metro: string };

/** A city (metro area) for the Visited page. */
export type Place = { metro: string; city: string; country: string; cc: string; lat: number; lon: number; airports: string[] };
