/**
 * Public holidays of Baden-Württemberg, 2026 to 2028, as the fetcher's vacation math knows them (Python package
 * "holidays", English names). Checked against kalenderpedia.de and schulferien.eu on 2026-12-03; the fetcher's
 * tests/test_bridges.py checks that both lists agree. Add 2029 before the end of 2027.
 */
export const BW_HOLIDAYS: Record<string, string> = {
  "2026-01-01": "New Year's Day",
  "2026-01-06": "Epiphany",
  "2026-04-03": "Good Friday",
  "2026-04-06": "Easter Monday",
  "2026-05-01": "Labor Day",
  "2026-05-14": "Ascension Day",
  "2026-05-25": "Pentecost Monday",
  "2026-06-04": "Corpus Christi",
  "2026-10-03": "German Unity Day",
  "2026-11-01": "All Saints' Day",
  "2026-12-25": "Christmas Day",
  "2026-12-26": "Second Day of Christmas",
  "2027-01-01": "New Year's Day",
  "2027-01-06": "Epiphany",
  "2027-03-26": "Good Friday",
  "2027-03-29": "Easter Monday",
  "2027-05-01": "Labor Day",
  "2027-05-06": "Ascension Day",
  "2027-05-17": "Pentecost Monday",
  "2027-05-27": "Corpus Christi",
  "2027-10-03": "German Unity Day",
  "2027-11-01": "All Saints' Day",
  "2027-12-25": "Christmas Day",
  "2027-12-26": "Second Day of Christmas",
  "2028-01-01": "New Year's Day",
  "2028-01-06": "Epiphany",
  "2028-04-14": "Good Friday",
  "2028-04-17": "Easter Monday",
  "2028-05-01": "Labor Day",
  "2028-05-25": "Ascension Day",
  "2028-06-05": "Pentecost Monday",
  "2028-06-15": "Corpus Christi",
  "2028-10-03": "German Unity Day",
  "2028-11-01": "All Saints' Day",
  "2028-12-25": "Christmas Day",
  "2028-12-26": "Second Day of Christmas",
};

/** The holiday on this day, if any (weekends included: the calendar shows them all). */
export const holidayOn = (date: string): string | undefined => BW_HOLIDAYS[date];

/** Holidays from `from` to `to` (both included, ISO dates). */
export const holidaysBetween = (from: string, to: string): [string, string][] => Object.entries(BW_HOLIDAYS).filter(([d]) => d >= from && d <= to);

/** "Bridge: Ascension Day + 1 vacation day" (the Telegram message says the same). */
export const bridgeText = (holiday: string, days: number): string => `Bridge: ${holiday} + ${days} vacation day${days <= 1 && days !== 0 ? "" : "s"}`;

/** Holidays that matter for a price-strip cell: the day itself, or a weekend from Thursday to Monday (`date` is its Friday). */
export function cellHolidays(date: string, by: "day" | "week"): string[] {
  if (by === "day") return BW_HOLIDAYS[date] ? [BW_HOLIDAYS[date]] : [];
  const shift = (days: number) => new Date(Date.parse(`${date}T12:00:00Z`) + days * 86_400_000).toISOString().slice(0, 10);
  return [...new Set(holidaysBetween(shift(-1), shift(3)).map(([, name]) => name))];
}
