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

export type Watch = {
  id: number;
  name: string;
  mode: "tunisia" | "explore";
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
  source: string;
  sources: { source: string; price: number }[];
  booking_url: string;
  last_seen: Date;
};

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
};

export type Airport = { iata: string; city: string; country: string; country_code: string; lat: number; lon: number; tz: string };
