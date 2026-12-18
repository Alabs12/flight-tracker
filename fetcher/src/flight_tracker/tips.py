"""Deal sites as tips (docs/DECISIONS.md 86). Pure functions, no I/O.

Travel-Dealz (flights from Germany, Austria and Switzerland) and Fly4free (from all over Europe) publish cheap flights that
people found, mistake fares among them. Their feeds are read every few hours; the far places they name (2,500 km and more,
where Kiwi's "anywhere" search does not reach) join the places World's weekly sweeps ask for by name, for two weeks. A
message still needs a real Kiwi price from our airports under the fixed limits: a tip alone never sends anything.
"""

from __future__ import annotations

import html
import re
from collections.abc import Collection, Iterable
from dataclasses import dataclass

from .models import AirportInfo

FEEDS = {
    "travel-dealz": "https://travel-dealz.de/kategorie/economy-class/feed/",  # flights in economy only, from DACH
    "fly4free": "https://www.fly4free.com/feed/",
}
NAMES = {"travel-dealz": "Travel-Dealz", "fly4free": "Fly4free"}

# Fly4free is about all of Europe: only tips that may leave from near us
NEAR_US = re.compile(
    r"\b(basel|z[uü]rich|frankfurt|stuttgart|stra(?:ss|ß)burg|strasbourg|karlsruhe|mulhouse|freiburg|germany|switzerland|dach|"
    r"(?:several|many|various) european cities|from europe)\b",
    re.I,
)
# Words after which a place is where the flight starts, not where it goes
FROM = re.compile(r"\b(?i:von|vom|ab|aus|from)\s+(?:the\s+|dem\s+|der\s+)?((?:[A-ZÄÖÜ][\w'’.\-]*)(?:\s*(?:&|und|and|,)\s*[A-ZÄÖÜ][\w'’.\-]*)*)")
# Airline names that contain a place ("Singapore Airlines", "Air China", "Qatar Airways", "Oman Air")
AIRLINES = re.compile(
    r"\b(?:Air\s+[A-Z][\w-]*|[A-Z][\w-]*(?:\s+[A-Z][\w-]*)?\s+(?:Airlines|Airways|Air)|China\s+(?:Southern|Eastern)|"
    r"Royal\s+(?:Air\s+Maroc|Jordanian)|Saudia|Emirates|Etihad|Turkish|EgyptAir|Ethiopian|Kenya\s+Airways)\b"
)

# German (and a few English) names the airport table does not use
CITY_ALIASES = {
    "tokio": "tokyo", "peking": "beijing", "kairo": "cairo", "neu-delhi": "delhi", "new delhi": "delhi", "kapstadt": "cape town",
    "mexiko-stadt": "mexico city", "taschkent": "tashkent", "dschidda": "jeddah", "dschidda/jeddah": "jeddah", "maskat": "muscat",
    "teheran": "tehran", "hongkong": "hong kong", "singapur": "singapore", "havanna": "havana", "taipeh": "taipei", "seoul": "seoul",
    "bombay": "mumbai", "saigon": "ho chi minh city", "kathmandu": "kathmandu", "sansibar": "zanzibar", "jerusalem": "tel aviv",
}  # fmt: skip
COUNTRIES = {
    "japan": "JP", "thailand": "TH", "vietnam": "VN", "indonesien": "ID", "indonesia": "ID", "philippinen": "PH", "philippines": "PH",
    "malaysia": "MY", "singapore": "SG", "südkorea": "KR", "south korea": "KR", "korea": "KR", "china": "CN", "taiwan": "TW",
    "indien": "IN", "india": "IN", "sri lanka": "LK", "malediven": "MV", "maldives": "MV", "nepal": "NP", "usbekistan": "UZ",
    "uzbekistan": "UZ", "kasachstan": "KZ", "kazakhstan": "KZ", "kirgisistan": "KG", "kyrgyzstan": "KG", "oman": "OM", "katar": "QA",
    "qatar": "QA", "bahrain": "BH", "kuwait": "KW", "jordanien": "JO", "jordan": "JO", "saudi-arabien": "SA", "saudi arabia": "SA",
    "vae": "AE", "vereinigte arabische emirate": "AE", "uae": "AE", "ägypten": "EG", "egypt": "EG", "marokko": "MA", "morocco": "MA",
    "kenia": "KE", "kenya": "KE", "tansania": "TZ", "tanzania": "TZ", "südafrika": "ZA", "south africa": "ZA", "namibia": "NA",
    "mauritius": "MU", "seychellen": "SC", "seychelles": "SC", "madagaskar": "MG", "madagascar": "MG", "kapverden": "CV",
    "cape verde": "CV", "senegal": "SN", "ghana": "GH", "äthiopien": "ET", "ethiopia": "ET", "mexiko": "MX", "mexico": "MX",
    "kuba": "CU", "cuba": "CU", "dominikanische republik": "DO", "dominican republic": "DO", "brasilien": "BR", "brazil": "BR",
    "kolumbien": "CO", "colombia": "CO", "peru": "PE", "argentinien": "AR", "argentina": "AR", "chile": "CL", "costa rica": "CR",
    "panama": "PA", "usa": "US", "kanada": "CA", "canada": "CA", "australien": "AU", "australia": "AU", "neuseeland": "NZ",
    "new zealand": "NZ", "georgien": "GE", "georgia": "GE", "armenien": "AM", "armenia": "AM", "aserbaidschan": "AZ",
    "azerbaijan": "AZ", "island": "IS", "iceland": "IS",
}  # fmt: skip
PER_COUNTRY = 3  # a country stands for its main airports (those World asks for by name), at most this many


@dataclass(frozen=True)
class Item:
    source: str
    title: str
    link: str


def parse_feed(source: str, text: str) -> list[Item]:
    """RSS items, read leniently: one site's feed is not always well-formed XML."""
    out = []
    for raw in re.findall(r"<item>(.*?)</item>", text, re.S):
        title = _tag(raw, "title")
        link = _tag(raw, "link").split("?utm_", 1)[0]
        categories = " ".join(_tags(raw, "category"))
        if title and link and (source != "fly4free" or NEAR_US.search(f"{title} {categories}")):
            out.append(Item(source, title, link))
    return out


def _tags(raw: str, name: str) -> list[str]:
    return [
        html.unescape(re.sub(r"^<!\[CDATA\[(.*)\]\]>$", r"\1", v.strip(), flags=re.S)).strip()
        for v in re.findall(rf"<{name}>(.*?)</{name}>", raw, re.S)
    ]


def _tag(raw: str, name: str) -> str:
    values = _tags(raw, name)
    return values[0] if values else ""


@dataclass
class Gazetteer:
    """Place names to airports: cities from the airport table, countries to their main airports."""

    pattern: re.Pattern[str]
    airports: dict[str, list[str]]

    @classmethod
    def build(cls, airports: dict[str, AirportInfo], main: Collection[str]) -> Gazetteer:
        index: dict[str, list[str]] = {}
        for a in airports.values():
            for city in {a.city, a.metro_city}:
                for part in (p.strip().lower() for p in city.split("/")):
                    if len(part) >= 3:
                        index.setdefault(part, []).append(a.iata)
        for alias, city in CITY_ALIASES.items():
            if city in index:
                index[alias] = index[city]
        by_country: dict[str, list[str]] = {}
        for a in sorted(airports.values(), key=lambda a: a.iata):
            if a.iata in main:
                by_country.setdefault(a.country_code, []).append(a.iata)
        for name, code in COUNTRIES.items():
            if by_country.get(code):
                index.setdefault(name, by_country[code][:PER_COUNTRY])
        names = sorted(index, key=len, reverse=True)  # "New York" before "York"
        pattern = re.compile(r"(?<![\w-])(" + "|".join(re.escape(n) for n in names) + r")(?![\w-])", re.I) if names else re.compile(r"(?!x)x")
        return cls(pattern, index)

    def places(self, title: str) -> list[str]:
        """Airports of the places a title names as destinations: where a flight starts ("von Wien") does not count."""
        dest = FROM.sub(" ", AIRLINES.sub(" ", title))
        found: list[str] = []
        for m in self.pattern.finditer(dest):
            if not m.group(1)[0].isupper():  # place names are written with a capital: "island" is no Iceland
                continue
            for iata in self.airports[m.group(1).lower()]:
                if iata not in found:
                    found.append(iata)
        return found


def tips(items: Iterable[Item], gazetteer: Gazetteer) -> list[tuple[str, Item]]:
    """(airport, item) for every place an item names."""
    return [(iata, item) for item in items for iata in gazetteer.places(item.title)]
