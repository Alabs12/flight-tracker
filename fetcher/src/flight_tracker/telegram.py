"""Telegram Bot API: message formatting and sending."""

from __future__ import annotations

import logging
import time
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from html import escape
from typing import Any
from urllib.parse import urlencode

import httpx

from .alerts import Pick
from .models import AirportInfo
from .trips import Journey, Leg, Trip

log = logging.getLogger(__name__)

AIRLINES = {
    "FR": "Ryanair", "W6": "Wizz Air", "U2": "easyJet", "VY": "Vueling", "V7": "Volotea", "TU": "Tunisair", "BJ": "Nouvelair",
    "EW": "Eurowings", "LH": "Lufthansa", "LX": "SWISS", "AF": "Air France", "KL": "KLM", "IB": "Iberia", "BA": "British Airways",
    "PC": "Pegasus", "TK": "Turkish", "TO": "Transavia", "AT": "Royal Air Maroc", "A3": "Aegean", "DY": "Norwegian", "XC": "Corendon",
    "EK": "Emirates", "QR": "Qatar Airways", "EY": "Etihad", "TP": "TAP", "SK": "SAS", "AY": "Finnair", "LO": "LOT", "OS": "Austrian",
    "SV": "Saudia", "MS": "EgyptAir", "ET": "Ethiopian", "UA": "United", "AA": "American", "DL": "Delta", "AC": "Air Canada",
    "VS": "Virgin Atlantic", "CX": "Cathay Pacific", "SQ": "Singapore Airlines", "TG": "Thai", "CA": "Air China", "MU": "China Eastern",
    "CZ": "China Southern", "NH": "ANA", "JL": "Japan Airlines", "KE": "Korean Air", "AI": "Air India", "UX": "Air Europa", "GF": "Gulf Air",
}  # fmt: skip


Button = tuple[str, str]  # text, link


class TelegramError(Exception):
    pass


class Telegram:
    def __init__(self, token: str, *, transport: httpx.BaseTransport | None = None, sleep=time.sleep) -> None:
        self.token = token
        self._sleep = sleep
        self.client = httpx.Client(base_url=f"https://api.telegram.org/bot{token}/", timeout=20, transport=transport)
        self.sent = 0

    def send(self, chat_id: str, html: str, buttons: Sequence[Sequence[Button]] = ()) -> None:
        payload: dict[str, Any] = {"chat_id": chat_id, "text": html, "parse_mode": "HTML", "link_preview_options": {"is_disabled": True}}
        rows = [[{"text": t, "url": u} for t, u in row] for row in buttons]
        if rows:
            payload["reply_markup"] = {"inline_keyboard": rows}
        if self.sent:
            self._sleep(1.1)  # at most one message per second per chat
        for attempt in range(4):
            try:
                response = self.client.post("sendMessage", json=payload)
            except httpx.HTTPError as exc:
                if attempt == 3:
                    raise TelegramError(type(exc).__name__) from None  # never print the URL: it contains the token
                self._sleep(2**attempt)
                continue
            if response.status_code == 200:
                self.sent += 1
                return
            if response.status_code == 429 and attempt < 3:
                self._sleep(response.json().get("parameters", {}).get("retry_after", 5) + 1)
                continue
            if response.status_code >= 500 and attempt < 3:
                self._sleep(2**attempt)
                continue
            if response.status_code == 400 and "reply_markup" in payload and "url" in response.text.lower():
                del payload["reply_markup"]  # one refused link must not keep the message back, in this run and every next one
                log.warning("telegram refused a button: %s", response.text[:200])
                continue
            raise TelegramError(f"HTTP {response.status_code}: {response.text[:200]}")
        raise TelegramError("gave up after retries")

    def updates(self) -> list[dict[str, Any]]:
        response = self.client.get("getUpdates")
        if response.status_code != 200:
            raise TelegramError(f"HTTP {response.status_code}: {response.text[:200]}")
        return response.json()["result"]


TITLES = {"tunisia": "TUNISIA", "unusual": "FAR AWAY", "europe": "EUROPE"}  # priority: the city's name
MISTAKE = "MISTAKE FARE"  # a possible mistake fare, in any category
UNKNOWN = "time on booking page"
MAX_DATES = 2


def bridge_text(holiday: str, days: float) -> str:
    """ "Bridge: Ascension Day + 1 vacation day" (the same words as in the app)."""
    return f"Bridge: {holiday} + {_plural(days, 'vacation day')}"


def _day(day: date, year: bool = False) -> str:
    return f"{day:%a} {day.day} {day:%b}" + (f" {day.year}" if year else "")


def _plural(n: float, word: str) -> str:
    return f"{n:g} {word}{'' if n <= 1 and n != 0 else 's'}"


def _money(value: Decimal | float) -> str:
    return f"{value:,.0f}".replace(",", ".") + " €"


def _flag(code: str) -> str:
    """Two letters become the country's flag."""
    return "".join(chr(0x1F1E6 + ord(c) - ord("A")) for c in code.upper()) if len(code) == 2 and code.isascii() and code.isalpha() else ""


def _single_ticket(pick: Pick) -> bool:
    return pick.trip.kind != "legs"


def _hop(leg: Leg, fare: dict[str, Any], day: date) -> str:
    """Like BSL 18:30 → NBE 20:50. Only what is known; another day than the block's is named."""
    start = f"{leg.origin} {leg.dep_time:%H:%M}" if leg.dep_time is not None else leg.origin
    if leg.dep_date != day:
        start = f"{_day(leg.dep_date)} {start}"
    if leg.dep_time is None or leg.arr_time is None:
        return f"{start} → {leg.dest}"
    guess = "~" if fare.get("arr_estimated") and fare.get("arr_time") == leg.arr_time else ""
    late = (leg.arr_date - leg.dep_date).days if leg.arr_date else 0
    return f"{start} → {leg.dest} {guess}{leg.arr_time:%H:%M}" + (f" (+{late})" if late > 0 else "")


def _stops(journey: Journey, fares: dict[int, dict[str, Any]]) -> str:
    n = journey.stops
    if n == 0:
        return "direct"
    via: list[str] = []
    for i, leg in enumerate(journey.legs):
        via += fares.get(leg.id, {}).get("via") or []
        if i < len(journey.legs) - 1:
            via.append(leg.dest)
    return f"{n} stop{'' if n == 1 else 's'}" + (f" via {', '.join(via)}" if via else "")


def _airline(leg: Leg, fare: dict[str, Any]) -> str:
    """Like Tunisair TU713, or Wizz Air without a known number. Empty if unknown."""
    numbers = [n.strip() for n in (fare.get("flight_no") or "").split("+") if n.strip()]
    if len(numbers) > 1:
        return " + ".join(f"{AIRLINES.get(n[:2], '')} {n}".strip() for n in numbers)
    code = fare.get("carrier") or leg.carrier
    return " ".join(x for x in (AIRLINES.get(code, code), *numbers) if x)


def _block(title: str, journey: Journey, fares: dict[int, dict[str, Any]], single: bool) -> str:
    day = journey.first.dep_date
    way = ", ".join(_hop(x, fares.get(x.id, {}), day) for x in journey.legs)
    timed = all(x.dep_time is not None for x in journey.legs)
    names = [_airline(x, fares.get(x.id, {})) for x in journey.legs]
    airline = " + ".join(dict.fromkeys(names)) if all(names) else UNKNOWN if timed else ""
    price = "price in the total" if single else f"<b>{_money(journey.price)}</b>"  # a return ticket has no price per direction
    return "\n".join(
        (
            f"<b>{title}</b> {_day(day, year=True)}",
            escape(", ".join((way, *(() if timed else (UNKNOWN,)), _stops(journey, fares)))),
            ", ".join(x for x in (escape(airline), price) if x),
        )
    )


def format_pick(pick: Pick, fares: dict[int, dict[str, Any]], airports: dict[str, AirportInfo]) -> str:
    """At most 14 lines: header, the two directions, the total."""
    trip, low = pick.trip, pick.trip.other_low
    start, place = airports.get(trip.out.origin), airports.get(trip.out.dest)
    flag = _flag(place.country_code) if place else ""
    if pick.mistake and low:
        header = f"{flag} <b>{MISTAKE}</b>, {round(100 * (1 - trip.total / low))} % below every other date"
    else:
        title = (place.city if place else trip.out.dest).upper() if pick.kind == "priority" else TITLES[pick.kind]
        header = f"{flag} <b>{escape(title)}</b>"
    header = header.strip()
    cities = f"{start.city if start else trip.out.origin} → {place.city if place else trip.out.dest}"
    days = bridge_text(trip.bridge, trip.vacation.days) if trip.bridge else _plural(trip.vacation.days, "vacation day")
    days += " at most" if trip.vacation.estimated else ""

    # Real prices only: the cheapest stored price of the same place more than a week away
    end = [f"Total <b>{_money(trip.total)}</b>" + (f", other weeks from {_money(low)}" if low is not None else "")]
    dates: dict[tuple[date, date], Trip] = {(trip.out_date, trip.ret_date): trip}
    for t in pick.similar:
        dates.setdefault((t.out_date, t.ret_date), t)
    others = [f"{_day(t.out_date)} – {_day(t.ret_date)} {_money(t.total)}" for t in list(dates.values())[1 : 1 + MAX_DATES]]
    if others:
        end.append("Other dates: " + ", ".join(others))
    if trip.self_transfer or trip.separate_tickets:
        end.append("⚠️ Self-transfer: separate tickets")
    single = _single_ticket(pick)
    return "\n\n".join(
        (
            f"{header}\n{escape(cities)}, {_plural(trip.nights, 'night')}, {escape(days)}",
            _block("OUTBOUND", trip.out, fares, single),
            _block("RETURN", trip.ret, fares, single),
            "\n".join(end),
        )
    )


def pick_buttons(pick: Pick, fares: dict[int, dict[str, Any]], web_url: str) -> list[list[Button]]:
    """Booking in the first row, the app below. Links that are not known are left out."""

    def link(leg: Leg) -> str:
        return fares.get(leg.id, {}).get("booking_url") or ""

    trip = pick.trip
    if _single_ticket(pick):
        book = [("Book trip", link(trip.out.first) or link(trip.ret.first))]
    else:
        book = []
        for name, journey in (("Book outbound", trip.out), ("Book return", trip.ret)):
            many = len(journey.legs) > 1  # a self-transfer is booked in parts
            book += [(f"{name} {i}" if many else name, link(x)) for i, x in enumerate(journey.legs, 1)]
    app = [("Open in app", f"{web_url}/trip?{urlencode({'watch': pick.watch.id, 'key': trip.key})}")]
    rows = [[b for b in row if b[1].startswith(("http://", "https://"))] for row in (book, app)]
    return [row for row in rows if row]
