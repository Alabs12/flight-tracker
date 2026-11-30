"""Telegram Bot API: message formatting and sending."""

from __future__ import annotations

import logging
import time
from datetime import date
from html import escape
from typing import Any

import httpx

from .alerts import Alert
from .models import AirportInfo
from .trips import Journey

log = logging.getLogger(__name__)

REASON_TEXT = {"under_max": "under your max", "all_time_low": "all-time low", "big_drop": "big drop"}
AIRLINES = {
    "FR": "Ryanair", "W6": "Wizz Air", "U2": "easyJet", "VY": "Vueling", "V7": "Volotea", "TU": "Tunisair", "BJ": "Nouvelair",
    "EW": "Eurowings", "LH": "Lufthansa", "LX": "SWISS", "AF": "Air France", "KL": "KLM", "IB": "Iberia", "BA": "British Airways",
    "PC": "Pegasus", "TK": "Turkish", "TO": "Transavia", "AT": "Royal Air Maroc", "A3": "Aegean",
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


def _day(day: date) -> str:
    return f"{day:%a} {day.day} {day:%b %Y}"


def days_label(days: float) -> str:
    return f"{days:g} vacation day{'' if days == 1 else 's'}" if days != 0.5 else "0.5 vacation day"


def _journey(journey: Journey, label: str, fares: dict[int, dict[str, Any]], airports: dict[str, AirportInfo]) -> list[str]:
    lines = []
    for i, leg in enumerate(journey.legs):
        row = fares.get(leg.id, {})
        carrier = row.get("carrier") or leg.carrier
        who = AIRLINES.get(carrier, carrier) or "airline on booking page"
        number = f" {row['flight_no']}" if row.get("flight_no") else ""
        if leg.dep_time is not None:
            clock = f"{leg.dep_time:%H:%M}"
            if leg.arr_time is not None:
                clock += f"–{'~' if row.get('arr_estimated') else ''}{leg.arr_time:%H:%M}"
        elif leg.dep_not_before is not None:
            clock = f"after {leg.dep_not_before:%H:%M}"
        else:
            clock = "time on booking page"
        via = f" via {', '.join(row['via'])}" if row.get("via") else ""
        a, b = airports.get(leg.origin), airports.get(leg.dest)
        names = f" ({escape(a.city)} → {escape(b.city)})" if a and b and i == 0 else ""
        lines.append(f"{label if i == 0 else '   then'} <b>{leg.origin} → {leg.dest}</b>{names}{via}")
        lines.append(
            f"     {_day(leg.dep_date)}, {clock} · {escape(who)}{escape(number)} · €{leg.price:.0f} · {escape(row.get('bag_label') or 'check bag rules')}"
        )
    return lines


def format_alert(alert: Alert, fares: dict[int, dict[str, Any]], airports: dict[str, AirportInfo]) -> str:
    trip = alert.trip
    reasons = ", ".join(REASON_TEXT[r] for r in alert.reasons)
    city = airports[trip.out.dest].city if trip.out.dest in airports else trip.out.dest
    head = f"✈️ <b>€{trip.total:.0f}</b> {escape(city)} · {trip.nights} night{'' if trip.nights == 1 else 's'}"
    cost = days_label(trip.vacation.days) + (" (at most)" if trip.vacation.estimated else "")
    lines = [head, f"{escape(alert.watch.name)}: {reasons}", ""]
    lines += _journey(trip.out, "🛫", fares, airports)
    lines += _journey(trip.ret, "🛬", fares, airports)
    lines += ["", f"🏖 {cost}" + (f" · {escape(trip.pattern)}" if trip.pattern else "")]
    extras = [f"max €{trip.limit:.0f}"]
    if alert.previous_low is not None and "all_time_low" in alert.reasons:
        extras.append(f"previous low €{alert.previous_low:.0f}")
    if alert.baseline is not None and "big_drop" in alert.reasons:
        extras.append(f"30-day median €{alert.baseline:.0f}")
    lines.append("💶 " + " · ".join(extras))
    if trip.out.origin != trip.ret.dest:
        lines.append(f"↪️ You return to <b>{trip.ret.dest}</b>, not {trip.out.origin}")
    if trip.out.dest != trip.ret.origin:
        lines.append(f"↪️ You fly back from <b>{trip.ret.origin}</b>, not {trip.out.dest}")
    lines += [f"⚠️ {escape(w)}" for w in trip.warnings]
    return "\n".join(lines)


def alert_buttons(alert: Alert, fares: dict[int, dict[str, Any]], web_url: str) -> list[tuple[str, str]]:
    out = []
    for journey, word in ((alert.trip.out, "Book out"), (alert.trip.ret, "Book back")):
        for leg in journey.legs:
            url = fares.get(leg.id, {}).get("booking_url") or ""
            out.append((f"{word}: {leg.origin} → {leg.dest} €{leg.price:.0f}", url))
    if web_url:
        out.append(("Open app", f"{web_url}/{alert.watch.mode}"))
    return out


def format_summary(rest: list[Alert]) -> str:
    totals = [a.trip.total for a in rest]
    return f"➕ <b>{len(rest)} more deals</b> between €{min(totals):.0f} and €{max(totals):.0f}. Open the app to see them all."
