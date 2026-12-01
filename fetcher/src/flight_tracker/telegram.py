"""Telegram Bot API: message formatting and sending."""

from __future__ import annotations

import logging
import time
from datetime import date
from decimal import Decimal
from html import escape
from typing import Any
from urllib.parse import urlencode

import httpx

from .alerts import Pick
from .models import AirportInfo
from .trips import Journey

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


class TelegramError(Exception):
    pass


class Telegram:
    def __init__(self, token: str, *, transport: httpx.BaseTransport | None = None, sleep=time.sleep) -> None:
        self.token = token
        self._sleep = sleep
        self.client = httpx.Client(base_url=f"https://api.telegram.org/bot{token}/", timeout=20, transport=transport)
        self.sent = 0

    def send(self, chat_id: str, html: str, buttons: list[tuple[str, str]] | None = None) -> None:
        payload: dict[str, Any] = {"chat_id": chat_id, "text": html, "parse_mode": "HTML", "link_preview_options": {"is_disabled": True}}
        if buttons:
            payload["reply_markup"] = {"inline_keyboard": [[{"text": t, "url": u}] for t, u in buttons if u.startswith("http")]}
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
            raise TelegramError(f"HTTP {response.status_code}: {response.text[:200]}")
        raise TelegramError("gave up after retries")

    def updates(self) -> list[dict[str, Any]]:
        response = self.client.get("getUpdates")
        if response.status_code != 200:
            raise TelegramError(f"HTTP {response.status_code}: {response.text[:200]}")
        return response.json()["result"]


TITLES = {"tunisia": "Tunisia deal", "mistake": "Possible mistake fare", "world": "World deal", "weekend": "Weekend deal"}


def _day(day: date, year: bool = False) -> str:
    return f"{day:%a} {day.day} {day:%b}" + (f" {day.year}" if year else "")


def _plural(n: float, word: str) -> str:
    return f"{n:g} {word}{'' if n <= 1 and n != 0 else 's'}"


def _money(value: Decimal | float) -> str:
    return f"{value:,.0f}".replace(",", ".") + " €"


def usually(value: Decimal) -> str:
    """Rounded: it is an estimate."""
    step = 5 if value < 300 else 10
    return _money(round(float(value) / step) * step)


def _stops(journey: Journey) -> str:
    n = journey.stops
    return "direct" if n == 0 else f"{n} stop{'' if n == 1 else 's'}"


def _link(pick: Pick, fares: dict[int, dict[str, Any]], web_url: str) -> str:
    """One link: the booking page when one page books everything, else the trip in the app, else the outbound booking."""
    urls = [fares.get(leg.id, {}).get("booking_url") or "" for leg in (*pick.trip.out.legs, *pick.trip.ret.legs)]
    if urls[0] and len(set(urls)) == 1:
        return urls[0]
    if web_url:
        return f"{web_url}/trip?{urlencode({'watch': pick.watch.id, 'key': pick.trip.key})}"
    return next((u for u in urls if u), "")


def format_pick(pick: Pick, fares: dict[int, dict[str, Any]], airports: dict[str, AirportInfo], web_url: str) -> str:
    trip = pick.trip
    place = airports.get(trip.out.dest)
    where = f"{place.city}, {place.country}" if place else trip.out.dest
    carriers = list(dict.fromkeys((fares.get(x.id, {}).get("carrier") or x.carrier) for x in (*trip.out.legs, *trip.ret.legs)))
    airlines = " + ".join(AIRLINES.get(c, c) for c in carriers if c) or "airline on the booking page"
    out_stops, back_stops = _stops(trip.out), _stops(trip.ret)
    stops = out_stops if out_stops == back_stops else f"{out_stops} out, {back_stops} back"
    days = _plural(trip.vacation.days, "vacation day") + (" at most" if trip.vacation.estimated else "")

    price = f"<b>{_money(trip.total)}</b>"
    if trip.deal is not None and trip.deal.pct > 0:
        price += f", usually ~{usually(trip.deal.expected)} (−{round(100 * trip.deal.pct)} %)"
    if pick.effective is not None and pick.effective != trip.total:
        price += f", counts as {_money(pick.effective)} with the vacation days"
    route = f"{trip.out.origin} → {trip.out.dest}"
    if trip.ret.origin != trip.out.dest or trip.ret.dest != trip.out.origin:
        route += f", back {trip.ret.origin} → {trip.ret.dest}"
    lines = [
        f"<b>{TITLES[pick.kind]}: {escape(where)}</b>",
        escape(route),
        f"{_day(trip.out_date)} – {_day(trip.ret_date, year=True)}, {_plural(trip.nights, 'night')}, {days}",
        f"{escape(airlines)}, {stops}",
        price,
    ]
    if trip.self_transfer or trip.separate_tickets:
        lines.append("Separate tickets: no protection by the airlines if a flight is late.")
    if pick.similar:
        others = [f"{_day(t.out_date)} – {_day(t.ret_date)} {_money(t.total)}" for t in pick.similar[:3]]
        more = len(pick.similar) - len(others)
        lines.append("Also " + ", ".join(others) + (f" and {more} more" if more else ""))
    link = _link(pick, fares, web_url)
    if link.startswith("http"):
        lines.append(f'<a href="{escape(link, quote=True)}">Open</a>')
    return "\n".join(lines)
