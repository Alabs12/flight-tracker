"""Value objects shared by the adapters, the trip engine and the DB layer."""

from __future__ import annotations

from datetime import date, time
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

Scope = Literal["tunisia", "explore", "hub"]
Depart = Literal["after_work", "half_day", "any"]


class Fare(BaseModel):
    """The cheapest one-way price of one flight (or of one day, if the flight is not known yet)."""

    origin: str
    dest: str
    dep_date: date
    dep_time: time | None = None
    dep_not_before: time | None = None
    arr_date: date | None = None
    arr_time: time | None = None
    arr_estimated: bool = False
    carrier: str = ""
    flight_no: str = ""
    stops: int = 0
    via: list[str] = Field(default_factory=list)
    separate_tickets: bool = False
    price_eur: Decimal
    price_orig: Decimal | None = None
    currency_orig: str | None = None
    bag_label: str = ""
    source: str
    slot: str
    booking_url: str = ""
    only_flight: bool = False
    bundle: str | None = None  # two fares of one return ticket share it
    duration_min: int | None = None
    overnight_layover: bool = False

    @field_validator("price_eur")
    @classmethod
    def _positive(cls, value: Decimal) -> Decimal:
        if value <= 0:
            raise ValueError("price must be positive")
        return value.quantize(Decimal("0.01"))


class Route(BaseModel):
    origin: str
    dest: str
    source: str
    carrier: str = ""
    scope: Scope = "explore"
    status: Literal["candidate", "active", "inactive"] = "active"
    weekdays: list[int] = Field(default_factory=list)


class Station(BaseModel):
    """Airport facts reported by a source, used to add airports missing from the seed."""

    iata: str
    name: str
    city: str
    country: str
    country_code: str
    lat: float
    lon: float


class Pattern(BaseModel):
    """A day pattern. ISO weekdays (1 = Monday). Empty lists mean 'any day'."""

    name: str
    out_dow: list[int] = Field(default_factory=list)
    ret_dow: list[int] = Field(default_factory=list)
    depart: Depart = "after_work"
    nights_min: int | None = None
    nights_max: int | None = None
    max_vacation_days: float | None = None
    enabled: bool = True
    bridge: bool = False  # only trips around a weekday holiday; its vacation limit replaces the watch's


class Band(BaseModel):
    """A distance band of a World watch. None: no limit (km, vacation days) or "follows from the vacation days" (nights)."""

    name: str
    to_km: float | None = None
    nights_min: int | None = None
    nights_max: int | None = None
    vac_min: float | None = None
    vac_max: float | None = None
    penalise: bool = True  # vacation days cost points
    max_stops: int = 1
    weekend: bool = False  # the trip must contain a Saturday

    def nights(self) -> tuple[int, int]:
        """Allowed nights. Without own limits they follow from the vacation days plus the weekends around them."""
        low = self.nights_min
        if low is None:
            low = int(self.vac_min) + 2 if self.vac_min else 1
        high = self.nights_max
        if high is None:
            high = int(self.vac_max) + 2 * (int(self.vac_max) // 5 + 2) if self.vac_max else 21
        return low, max(low, high)

    def search_nights(self) -> tuple[int, int]:
        """What the sweeps ask for: nights that fit the vacation days from any weekday."""
        low, high = self.nights()
        if self.vac_max is not None and self.nights_max is None:
            high = min(high, int(self.vac_max) + 1)
        return low, max(low, high)

    def allows(self, nights: int, vacation: float) -> bool:
        low, high = self.nights()
        if not low <= nights <= high:
            return False
        return (self.vac_min is None or vacation >= self.vac_min) and (self.vac_max is None or vacation <= self.vac_max)


DEFAULT_BANDS = [
    Band(name="near", to_km=2500, nights_min=2, nights_max=4, weekend=True),
    Band(name="mid", to_km=6000, nights_min=4, nights_max=9),
    Band(name="far", vac_min=5, vac_max=8, penalise=False, max_stops=2),
]


class Offer(BaseModel):
    """Cheapest return trip to a city that a sweep found. Flights not known yet."""

    task_key: str
    origin: str
    dest: str
    dep_date: date
    dep_time: time | None = None
    ret_date: date
    ret_time: time | None = None
    nights: int
    price_eur: Decimal
    max_stops: int = 2


class Watch(BaseModel):
    id: int
    owner: int = 1
    name: str = ""
    mode: Literal["tunisia", "explore", "world"]
    origins: list[str]
    dests: list[str] | None = None
    date_from: date | None = None
    date_to: date | None = None
    nights_min: int = 2
    nights_max: int = 5
    patterns: list[Pattern] = Field(default_factory=list)
    max_vacation_days: float | None = None
    max_price_eur: Decimal = Decimal(120)
    max_price_by_origin: dict[str, Decimal] = Field(default_factory=dict)
    max_stops: int = 0
    max_stopover_hours: int = 48
    interesting_dests: list[str] = Field(default_factory=list)
    bands: list[Band] = Field(default_factory=list)
    far_origins: list[str] = Field(default_factory=list)
    alert_below_eur: Decimal | None = None
    alerts_enabled: bool = True
    active: bool = True

    @field_validator("bands", mode="before")
    @classmethod
    def _bands(cls, value: Any) -> Any:
        return value or []

    @field_validator("patterns", mode="before")
    @classmethod
    def _patterns(cls, value: Any) -> Any:
        return value or []

    def enabled_patterns(self) -> list[Pattern]:
        """Explore without any enabled pattern falls back to the plain nights range."""
        enabled = [p for p in self.patterns if p.enabled]
        if enabled or self.mode != "explore":
            return enabled
        return [
            Pattern(
                name=f"{self.nights_min}-{self.nights_max} nights",
                depart="any",
                nights_min=self.nights_min,
                nights_max=self.nights_max,
            )
        ]

    def sorted_bands(self) -> list[Band]:
        return sorted(self.bands or DEFAULT_BANDS, key=lambda b: float("inf") if b.to_km is None else b.to_km)

    def band_for(self, km: float) -> Band | None:
        return next((b for b in self.sorted_bands() if b.to_km is None or km < b.to_km), None)

    def origins_for(self, band: Band) -> list[str]:
        """Every band but the nearest may start from more airports: a long trip is worth the way to Frankfurt."""
        bands = self.sorted_bands()
        extra = self.far_origins if len(bands) == 1 or band.name != bands[0].name else []
        return list(dict.fromkeys([*self.origins, *extra]))

    def limit_for(self, *origins: str) -> Decimal:
        """Max total for a trip touching these origins: the strictest limit wins."""
        return min([self.max_price_eur, *(self.max_price_by_origin[o] for o in origins if o in self.max_price_by_origin)])


class OriginTimes(BaseModel):
    after_work: time
    half_day: time


class AirportInfo(BaseModel):
    iata: str
    city: str = ""
    country: str = ""
    country_code: str = ""
    lat: float
    lon: float
    tz: str
    metro_city: str = ""  # the city an airport serves, when its own name is another (BGY: Milan)
    metro: str = ""  # airports of one city are one place: BUD, both Bucharest airports, all of London. From the database

    @model_validator(mode="after")
    def _metro(self) -> AirportInfo:
        if not self.metro:
            self.metro = metro_key(self.country_code, self.metro_city or self.city or self.iata)
        return self


def metro_key(country_code: str, city: str) -> str:
    """As the generated column airports.metro: lower(country_code || ':' || coalesce(metro_city, city))."""
    return f"{country_code}:{city}".lower()
