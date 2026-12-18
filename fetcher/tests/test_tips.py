"""Deal sites as tips: what is read, which places a title names, and how they reach World's sweeps."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import httpx
from conftest import NOW
from test_pipeline import ENV, FakeTelegram

from flight_tracker import db
from flight_tracker.models import AirportInfo
from flight_tracker.replay import ReplayTransport
from flight_tracker.runner import Runner
from flight_tracker.tips import FEEDS, Gazetteer, Item, parse_feed, tips

FIXTURES = Path(__file__).parent / "fixtures"


def feed(name: str) -> str:
    return (FIXTURES / "tips" / f"{name}.xml").read_text(encoding="utf-8")


def place(iata: str, city: str, cc: str) -> AirportInfo:
    return AirportInfo(iata=iata, city=city, country_code=cc, lat=0, lon=0, tz="UTC")


ATLAS = {
    a.iata: a
    for a in (
        place("BKK", "Bangkok", "TH"), place("HKG", "Hong Kong", "HK"), place("MFM", "Macau", "MO"), place("MCT", "Muscat/Seeb", "OM"),
        place("AUH", "Abu Dhabi", "AE"), place("DPS", "Bali", "ID"), place("SYD", "Sydney", "AU"), place("MEL", "Melbourne", "AU"),
        place("PER", "Perth", "AU"), place("TPE", "Taipei", "TW"), place("JFK", "New York", "US"), place("BOS", "Boston", "US"),
        place("SIN", "Singapore", "SG"), place("PEK", "Beijing", "CN"), place("DOH", "Doha", "QA"), place("VIE", "Vienna", "AT"),
        place("FRA", "Frankfurt", "DE"), place("ZAG", "Zagreb", "HR"), place("KEF", "Reykjavik", "IS"), place("NRT", "Tokyo", "JP"),
    )
}  # fmt: skip
MAIN = {"BKK", "HKG", "MCT", "AUH", "DPS", "SYD", "MEL", "JFK", "BOS", "SIN", "PEK", "DOH", "NRT"}
GAZ = Gazetteer.build(ATLAS, MAIN)


def test_feeds_are_read_leniently_and_fly4free_only_near_us():
    td = parse_feed("travel-dealz", feed("travel-dealz"))
    assert len(td) == 14 and td[2].title.startswith("Bis Juni 2027 - Hongkong & Macau") and "utm_" not in td[2].link
    f4 = parse_feed("fly4free", feed("fly4free"))
    assert 0 < len(f4) < 14  # Prague, Brussels or Manchester departures stay out
    assert all("from Prague" not in i.title or "European" in i.title for i in f4)


def test_a_title_names_destinations_not_where_the_flight_starts():
    places = GAZ.places
    assert places("Mit Rückflug nach DE ab 385€ - Bangkok ab 479€ mit Saudia von Wien (inkl. Gepäck)") == ["BKK"]
    assert places("Bis Juni 2027 - Hongkong & Macau ab 470€ mit Air China (inkl. Gepäck)") == ["HKG", "MFM"]  # not China
    assert places("Januar bis März 2027 - Oman, Abu Dhabi, Kirgisistan & weitere Ziele ab 163€ mit Pegasus Airlines vom DACH-Raum") == [
        "MCT", "AUH"
    ]  # no airport for Kyrgyzstan: nothing  # fmt: skip
    assert places("Singapore Airlines: Nonstop von Singapur nach Frankfurt ab 306€ oneway") == ["FRA"]  # far enough is decided later
    assert places("Inklusive 23 kg Gepäck - Taipeh ab 475€ mit Air China von München & Frankfurt") == ["TPE"]
    assert places("Qatar Airways: Gabelflüge nach Australien ab 599€, z.B. Zagreb – Perth – Genf") == ["MEL", "SYD", "ZAG", "PER"]
    assert places("Winter escape to Tokio, cheap flights to the island of Boa Vista") == ["NRT"]  # "island" is no Iceland
    assert places("Bangkok, BANGKOK and bangkok") == ["BKK"]


def test_tips_pairs_every_place_with_its_item():
    items = [Item("travel-dealz", "Bali ab 508€ von Frankfurt", "https://x/1"), Item("travel-dealz", "Sydney & Bali", "https://x/2")]
    assert [(i, t.link) for i, t in tips(items, GAZ)] == [("DPS", "https://x/1"), ("SYD", "https://x/2"), ("DPS", "https://x/2")]


# --- stored, and asked for by name ---------------------------------------------------------------------


def tip(dest: str, link: str = "https://x/1") -> tuple[str, Item]:
    return dest, Item("travel-dealz", f"{dest} cheap", link)


def test_far_tips_join_the_places_asked_for_by_name_for_two_weeks(conn):
    before = db.load_world_dests(conn, NOW)
    assert "TAS" in before["mid"] and "SLL" not in before["mid"] and "GAN" not in before["far"]
    assert db.save_tips(conn, [tip("SLL"), tip("GAN"), tip("TAS"), tip("ZAG")], NOW) == ["GAN", "SLL", "TAS", "ZAG"]
    now = db.load_world_dests(conn, NOW)
    assert "SLL" in now["mid"] and "GAN" in now["far"]  # Salalah 5,400 km, Gan (Maldives) 8,300 km
    assert now["mid"].count("TAS") == 1  # Tashkent was asked for already
    assert "ZAG" not in now["mid"] + now["far"]  # Zagreb is near: the "anywhere" sweep finds it anyway
    assert db.load_world_dests(conn, NOW + timedelta(days=15)) == before
    assert db.save_tips(conn, [tip("SLL")], NOW + timedelta(hours=3)) == []  # known since today: nothing new
    db.save_tips(conn, [], NOW + timedelta(days=61))
    assert conn.execute("SELECT count(*) AS n FROM tips").fetchone()["n"] == 0


def test_only_the_latest_tips_count(conn):
    for i, dest in enumerate(["SLL", "OSS", "GAN"]):
        db.save_tips(conn, [tip(dest, f"https://x/{i}")], NOW + timedelta(hours=i))
    named = db.load_world_dests(conn, NOW + timedelta(hours=3), tips_max=2)
    assert "GAN" in named["far"] and "OSS" in named["mid"] and "SLL" not in named["mid"]


class Sites(httpx.BaseTransport):
    """The two deal sites from the recordings; every other request gets an empty answer."""

    def __init__(self, status: int = 200) -> None:
        self.status, self.asked = status, []

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        for name, url in FEEDS.items():
            if str(request.url) == url:
                self.asked.append(name)
                return httpx.Response(self.status, text=feed(name) if self.status == 200 else "", request=request)
        return ReplayTransport(FIXTURES / "nothing").handle_request(request)


def run(conn, transport, now=NOW):
    return Runner(conn, ENV, now=now, telegram=FakeTelegram(), transport=transport, sleep=lambda _s: None, only=[]).run()


def test_a_fetch_run_reads_each_site_every_three_hours(conn):
    sites = Sites()
    result = run(conn, sites)
    assert sites.asked == ["travel-dealz", "fly4free"]
    (note,) = [n for n in result.notes if n.startswith("tips: ")]
    assert note.endswith(" ...") and "Zagreb" not in note  # far places only, six at most
    tipped = {r["dest"] for r in conn.execute("SELECT dest FROM tips")}
    assert {"DPS", "TPE", "HKG"} <= tipped
    run(conn, sites, NOW + timedelta(hours=2))
    assert len(sites.asked) == 2
    run(conn, sites, NOW + timedelta(hours=3))
    assert len(sites.asked) == 4


def test_a_failing_site_is_noted_and_never_fails_the_run(conn):
    result = run(conn, Sites(status=503))
    assert "tips from Travel-Dealz failed: SourceError" in result.notes
    conn.execute("INSERT INTO app_settings (key, value) VALUES ('tip_feeds', '[]')")
    sites = Sites()
    run(conn, sites, NOW + timedelta(hours=1))
    assert sites.asked == []
