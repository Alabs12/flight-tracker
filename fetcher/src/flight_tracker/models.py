"""Value objects shared by the adapters, the trip engine and the DB layer."""

from __future__ import annotations

from datetime import date, time
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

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


class Watch(BaseModel):
    id: int
    owner: int = 1
    name: str = ""
    mode: Literal["tunisia", "explore"]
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
    alerts_enabled: bool = True
    active: bool = True

    @field_validator("patterns", mode="before")
    @classmethod
    def _patterns(cls, value: Any) -> Any:
        return value or []

    def enabled_patterns(self) -> list[Pattern]:
        """Explore without any enabled pattern falls back to the plain nights range."""
        enabled = [p for p in self.patterns if p.enabled]
        if enabled or self.mode == "tunisia":
            return enabled
        return [
            Pattern(
                name=f"{self.nights_min}-{self.nights_max} nights",
                depart="any",
                nights_min=self.nights_min,
                nights_max=self.nights_max,
            )
        ]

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
