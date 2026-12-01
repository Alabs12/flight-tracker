"""Record real responses once, replay them in tests and in fixture mode.

Recorded Google pages are cut down to the flight data block: the full page contains the location
of the requesting IP address, session ids and 2 MB of scripts that nobody needs.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import httpx


def request_key(request: httpx.Request) -> str:
    url = urlsplit(str(request.url))
    query = sorted(parse_qsl(url.query, keep_blank_values=True))
    body = request.read().decode("utf-8", "replace")
    digest = hashlib.sha256(json.dumps([request.method, url.netloc, url.path, query, body]).encode()).hexdigest()[:12]
    tail = re.sub(r"[^A-Za-z0-9]+", "-", url.path).strip("-")[-48:]
    return f"{url.netloc.split('.')[-2]}_{tail}_{digest}"


def scrub(request: httpx.Request, text: str) -> str:
    host, path = request.url.host, request.url.path
    if host == "www.google.com":
        if path.startswith("/travel/flights"):
            match = re.search(r'<script class="ds:1"[^>]*>(.*?)</script>', text, re.S)
            text = f'<html><script class="ds:1">{match.group(1)}</script></html>' if match else "<html></html>"
        text = re.sub(r"\[\d{16},\d+,\d+\]", "[0,0,0]", text)
        text = re.sub(r"(\\*\")[A-Za-z0-9_\-]{20,}(?:=|\\u003d)*(\\*\")", r"\1TOKEN\2", text)
        text = re.sub(r"https://encrypted-tbn\d[^\"\\]*", "https://example.invalid/img", text)
    if host == "www.wizzair.com":
        version = re.search(r"be\.wizzair\.com/\d+\.\d+\.\d+/Api", text)
        text = f"<html>{version.group(0) if version else ''}</html>"
    if host == "api.skypicker.com":  # ids and booking tokens
        text = re.sub(r'"(id|bookingUrl|token|serverToken|requestId)":"[^"]*"', r'"\1":"TOKEN"', text)
    if path.endswith("/userSession/new"):
        text = "{}"
    return text


class RecordingTransport(httpx.BaseTransport):
    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.directory.mkdir(parents=True, exist_ok=True)
        self.inner = httpx.HTTPTransport()

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        key = request_key(request)
        response = self.inner.handle_request(request)
        response.read()
        record = {
            "url": re.sub(r"[?&]tfs=[^&]+", "", str(request.url)),
            "status": response.status_code,
            "content_type": response.headers.get("content-type", ""),
            "body": scrub(request, response.text),
        }
        if request.url.host == "www.google.com":
            record["request_body"] = request.read().decode()
        (self.directory / f"{key}.json").write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
        return response

    def close(self) -> None:
        self.inner.close()


EMPTY_CALENDAR = ")]}'\n\n" + json.dumps([["wrb.fr", None, json.dumps([None, []])]])


def answer_kiwi(request: dict, pool: list[dict]) -> dict:
    """Answers any Kiwi search from a pool of recorded itineraries, the way the live service does."""
    search, wanted = request["variables"]["search"]["itinerary"], request["variables"]["filter"]
    codes = lambda side: {i.rsplit(":", 1)[1] for i in search[side]["ids"]} if side in search else None  # noqa: E731
    origins, dests, when = codes("source"), codes("destination"), search["outboundDepartureDate"]
    found = []
    for row in pool:
        parts = [p["segment"] for p in row["sector"]["sectorSegments"]]
        first, last = parts[0]["source"], parts[-1]["destination"]
        if (
            (origins is None or first["station"]["code"] in origins)
            and (dests is None or last["station"]["code"] in dests)
            and when["start"] <= first["localTime"] <= when["end"]
            and len(parts) - 1 <= wanted["maxStopsCount"]
            and float(row["priceEur"]["amount"]) <= wanted.get("price", {}).get("end", 1e9)
        ):
            found.append(row)
    found.sort(key=lambda r: float(r["priceEur"]["amount"]))
    meta = {"itinerariesCount": len(found[:50]), "hasMorePending": False}
    return {"data": {"onewayItineraries": {"__typename": "Itineraries", "metadata": meta, "itineraries": found[:50]}}}


class ReplayTransport(httpx.BaseTransport):
    """Serves recorded responses. Unknown requests get a valid EMPTY answer, so a pipeline run
    over fixtures behaves like a quiet day instead of an outage."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.hits = 0
        self.misses: list[str] = []

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        pool = self.directory / "kiwi_itineraries.json"
        if request.url.host == "api.skypicker.com" and "OneWay" in str(request.url) and pool.is_file():
            self.hits += 1
            return httpx.Response(200, json=answer_kiwi(json.loads(request.read()), json.loads(pool.read_text(encoding="utf-8"))), request=request)
        path = self.directory / f"{request_key(request)}.json"
        if path.is_file():
            record = json.loads(path.read_text(encoding="utf-8"))
            self.hits += 1
            return httpx.Response(record["status"], headers={"content-type": record["content_type"]}, text=record["body"], request=request)
        self.misses.append(str(request.url)[:160])
        return self._empty(request)

    @staticmethod
    def _empty(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "GetCalendarGraph" in url:
            return httpx.Response(200, text=EMPTY_CALENDAR, request=request)
        if "google.com/travel/flights" in url:
            return httpx.Response(200, text='<script class="ds:1">AF_init({data:[null,null,null,null]})</script>', request=request)
        if "searchWidget/routes" in url:
            return httpx.Response(404, text="", request=request)
        if "cheapestPerDay" in url:
            return httpx.Response(200, json={"outbound": {"fares": []}}, request=request)
        if "farfnd" in url:
            return httpx.Response(200, json={"fares": [], "nextPage": None}, request=request)
        if "umbrella/v2/graphql" in url:
            if "OnePerCity" in url:
                return httpx.Response(
                    200, json={"data": {"returnOnePerCityItineraries": {"__typename": "OnePerCityItineraries", "itineraries": []}}}, request=request
                )
            if "SearchReturn" in url:
                none = {"__typename": "Itineraries", "metadata": {"itinerariesCount": 0, "hasMorePending": False}, "itineraries": []}
                return httpx.Response(200, json={"data": {"returnItineraries": none}}, request=request)
            empty = {"__typename": "Itineraries", "metadata": {"itinerariesCount": 0, "hasMorePending": False}, "itineraries": []}
            return httpx.Response(200, json={"data": {"onewayItineraries": empty}}, request=request)
        if "json.volotea.com" in url and "schedule/" in url:
            pair = url.rsplit("/", 1)[1].split("_")[0]
            return httpx.Response(200, json={pair: [], "-".join(reversed(pair.split("-"))): []}, request=request)
        if "flights.tunisair.com" in url:
            return httpx.Response(200, json={"view": ""}, request=request)
        if "timetableV2" in url:
            return httpx.Response(200, json={"outboundFlights": [], "returnFlights": []}, request=request)
        if "asset/map" in url:
            return httpx.Response(200, json={"cities": []}, request=request)
        if "ecb.europa.eu" in url:
            return httpx.Response(200, text="<x currency='CHF' rate='0.9300'/>", request=request)
        return httpx.Response(200, text="{}", request=request)
