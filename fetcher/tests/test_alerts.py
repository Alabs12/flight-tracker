from datetime import date, timedelta
from decimal import Decimal

from conftest import AIRPORTS, NOW
from helpers import leg, tunisia

from flight_tracker.alerts import Alert, dedupe, evaluate, previous_low, split_top
from flight_tracker.config import AppConfig
from flight_tracker.telegram import alert_buttons, format_alert, format_summary
from flight_tracker.trips import SELF_TRANSFER_WARNING, Journey, Trip
from flight_tracker.vacation import VacationCost

CFG = AppConfig()


def trip(total: float, *, out="BSL-NBE", back="NBE-BSL", day="2027-02-03", ret="2027-02-07", limit=120, vac=2.0) -> Trip:
    half = Decimal(str(total)) / 2
    a, b = leg(out, day, 1, "08:35", "10:55", id=1), leg(back, ret, 1, "11:40", "14:00", id=2)
    a, b = a.__class__(**{**a.__dict__, "price": half}), b.__class__(**{**b.__dict__, "price": Decimal(str(total)) - half})
    return Trip(Journey((a,)), Journey((b,)), VacationCost(vac, False), 4, "", Decimal(limit))


def hist(*steps: tuple[float, float]):
    """(days ago, price) pairs."""
    return [(NOW - timedelta(days=d), Decimal(str(p))) for d, p in steps]


def test_under_max_is_inclusive_and_uses_the_trip_limit():
    assert evaluate(tunisia(), [trip(120)], {}, {}, CFG, NOW)[0].reasons == ["under_max"]
    assert evaluate(tunisia(), [trip(120.01)], {}, {}, CFG, NOW) == []
    assert evaluate(tunisia(), [trip(100, limit=80)], {}, {}, CFG, NOW) == []


def test_all_time_low_needs_seven_days_of_history():
    young = {1: hist((6, 70), (0, 60)), 2: hist((6, 70), (0, 60))}
    old = {1: hist((8, 70), (0, 60)), 2: hist((8, 70), (0, 60))}
    assert "all_time_low" not in evaluate(tunisia(), [trip(120)], young, {}, CFG, NOW)[0].reasons
    assert "all_time_low" in evaluate(tunisia(), [trip(120)], old, {}, CFG, NOW)[0].reasons


def test_all_time_low_must_be_strictly_lower():
    same = {1: hist((20, 60), (10, 70), (0, 60)), 2: hist((20, 60))}
    assert "all_time_low" not in evaluate(tunisia(), [trip(120)], same, {}, CFG, NOW)[0].reasons


def test_previous_low_combines_both_legs_over_time():
    a, b = hist((10, 50), (5, 30), (2, 80)), hist((9, 60), (4, 90))
    # day 9: 50+60=110, day 5: 30+60=90, day 4: 30+90=120, day 2: 80+90=170
    assert previous_low([a, b], NOW, 7) == 90
    assert previous_low([a, []], NOW, 7) is None
    assert previous_low([a, hist((3, 60))], NOW, 7) is None  # second leg is too young


def test_big_drop_against_the_thirty_day_median():
    base = {("BSL", "NBE", date(2027, 2, 1)): (Decimal(80), 10), ("NBE", "BSL", date(2027, 2, 1)): (Decimal(80), 10)}
    assert "big_drop" in evaluate(tunisia(), [trip(120)], {}, base, CFG, NOW)[0].reasons  # exactly -25%
    assert "big_drop" not in evaluate(tunisia(), [trip(120.5, limit=121)], {}, base, CFG, NOW)[0].reasons


def test_big_drop_needs_enough_baseline_days():
    base = {("BSL", "NBE", date(2027, 2, 1)): (Decimal(200), 4), ("NBE", "BSL", date(2027, 2, 1)): (Decimal(200), 10)}
    assert evaluate(tunisia(), [trip(100)], {}, base, CFG, NOW)[0].reasons == ["under_max"]


def test_drop_and_low_alert_slightly_above_max_but_not_for_expensive_trips():
    base = {("BSL", "NBE", date(2027, 2, 1)): (Decimal(400), 10), ("NBE", "BSL", date(2027, 2, 1)): (Decimal(400), 10)}
    assert evaluate(tunisia(), [trip(150)], {}, base, CFG, NOW)[0].reasons == ["big_drop"]
    assert evaluate(tunisia(), [trip(151)], {}, base, CFG, NOW) == []


def test_one_alert_per_trip_even_with_two_vacation_variants():
    alerts = evaluate(tunisia(), [trip(110, vac=1.0), trip(100, vac=2.0)], {}, {}, CFG, NOW)
    assert [a.trip.total for a in alerts] == [100]


def test_dedupe_only_realerts_after_another_five_euros():
    key = trip(100).key
    for price, expected in ((100, 0), (96, 0), (95.01, 0), (95, 1), (80, 1), (110, 0)):
        alerts = evaluate(tunisia(), [trip(price)], {}, {}, CFG, NOW)
        assert len(dedupe(alerts, {key: Decimal(100)}, CFG.alert_redrop_eur)) == expected, price
    assert len(dedupe(evaluate(tunisia(), [trip(100)], {}, {}, CFG, NOW), {}, Decimal(5))) == 1


def test_dedupe_other_dates_are_other_trips():
    other = evaluate(tunisia(), [trip(100, day="2027-02-10", ret="2027-02-14")], {}, {}, CFG, NOW)
    assert len(dedupe(other, {trip(100).key: Decimal(10)}, Decimal(5))) == 1


def test_top_ten_cheapest_and_rest():
    alerts = [Alert(tunisia(), trip(50 + i, day=f"2027-02-{i + 1:02d}", ret=f"2027-02-{i + 4:02d}"), ["under_max"]) for i in range(15)]
    top, rest = split_top(list(reversed(alerts)), 10)
    assert [a.trip.total for a in top] == [50 + i for i in range(10)]
    assert len(rest) == 5
    assert "5 more deals" in format_summary(rest) and "€60" in format_summary(rest) and "€64" in format_summary(rest)


def test_message_contains_everything_the_plan_asks_for():
    alert = Alert(tunisia(name="Tunisia <3"), trip(75), ["under_max", "all_time_low"], previous_low=Decimal(90))
    fares = {
        1: {"carrier": "U2", "flight_no": "U21273", "bag_label": "personal item only", "booking_url": "https://example.org/out"},
        2: {"carrier": "U2", "flight_no": "U21274", "bag_label": "personal item only", "booking_url": "https://example.org/back"},
    }
    text = format_alert(alert, fares, AIRPORTS)
    for part in ("€75", "Enfidha", "BSL → NBE", "08:35–10:55", "easyJet U21273", "personal item only", "under your max", "all-time low",
                 "previous low €90", "2 vacation days", "Wed 3 Feb 2027", "Tunisia &lt;3"):  # fmt: skip
        assert part in text, part
    buttons = alert_buttons(alert, fares, "https://app.example")
    assert [u for _, u in buttons] == ["https://example.org/out", "https://example.org/back", "https://app.example/tunisia"]


def test_message_open_jaw_and_self_transfer_hints():
    t = trip(75, back="TUN-SXB")
    text = format_alert(Alert(tunisia(), Trip(t.out, t.ret, t.vacation, 4, "", t.limit, (SELF_TRANSFER_WARNING,)), ["under_max"]), {}, AIRPORTS)
    assert "You return to <b>SXB</b>" in text and "You fly back from <b>TUN</b>" in text
    assert "separate tickets" in text
