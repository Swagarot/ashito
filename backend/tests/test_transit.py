"""Transit planning (transit.py) with Transitous faked."""
import datetime as dt

import pytest
from sqlalchemy import select

from ashito import routes, transit
from ashito.extensions import db
from ashito.models import SavedRoute, utcnow


def test_decode_polyline_matches_googles_documented_example():
    # From Google's "Encoded Polyline Algorithm Format" page (precision 5).
    points = transit.decode_polyline("_p~iF~ps|U_ulLnnqC_mqNvxq`@", precision=5)
    assert points == [[38.5, -120.2], [40.7, -120.95], [43.252, -126.453]]


def test_travel_date_keeps_near_dates_and_maps_far_ones_to_same_weekday():
    today = dt.date(2026, 10, 16)  # a Friday
    assert transit.travel_date(dt.date(2026, 10, 20), today) == dt.date(2026, 10, 20)
    far = transit.travel_date(dt.date(2027, 4, 6), today)  # a Tuesday, months away
    assert far.weekday() == dt.date(2027, 4, 6).weekday() and today < far <= today + dt.timedelta(days=7)
    past = transit.travel_date(dt.date(2026, 1, 2), today)  # a Friday in the past
    assert past == dt.date(2026, 10, 23)


@pytest.mark.parametrize("leg, label", [
    ({"routeShortName": "KK", "routeLongName": "京急空港線 Keikyū Airport Line"}, "KK"),
    ({"routeShortName": "2966211", "routeLongName": "", "agencyName": "都営地下鉄"}, "都営地下鉄"),
    ({"routeShortName": "", "routeLongName": "大江戸線"}, "大江戸線"),
    ({"routeShortName": "", "routeLongName": "京急空港線 Keikyū Airport Line"}, "Keikyū Airport Line"),
    ({"routeShortName": "", "routeLongName": "東京モノレール羽田空港線 Tokyo Monorail Haneda Airport Line"},
     "Tokyo Monorail Haneda…"),
])
def test_line_label(leg, label):
    assert transit.line_label(leg) == label


def test_departure_time_is_about_ten_local():
    assert transit.departure_time(dt.date(2026, 10, 17), 139.7) == "2026-10-17T01:00:00Z"  # Tokyo, UTC+9
    assert transit.departure_time(dt.date(2026, 10, 17), -9.2) == "2026-10-17T11:00:00Z"   # Lisbon, ~UTC-1 by longitude


ITINERARY = {
    "duration": 1980, "transfers": 0,
    "legs": [
        {"mode": "WALK", "duration": 780, "legGeometry": {"points": "_p~iF~ps|U_ulLnnqC", "precision": 5}},
        {"mode": "SUBWAY", "duration": 1020, "routeShortName": "G", "routeColor": "ff9500",
         "legGeometry": {"points": "_p~iF~ps|U_ulLnnqC", "precision": 5}},
    ],
}


@pytest.fixture
def fake_transitous(monkeypatch):
    calls = []

    def fake(service, url, params=None):
        calls.append(params)
        if params["fromPlace"].startswith("0.0"):
            return {"itineraries": []}
        return {"itineraries": [dict(ITINERARY, duration=2400), ITINERARY]}

    monkeypatch.setattr(transit, "fetch_json", fake)
    transit._cache.clear()
    return calls


def test_transit_route_picks_fastest_and_keeps_line_colours(client, alice, fake_transitous):
    body = {"mode": "transit", "points": [[35.68, 139.76], [35.65, 139.70]], "date": "2026-10-17"}
    res = client.post("/routes", json=body, headers=alice)
    assert res.status_code == 200
    leg = res.json["legs"][0]
    assert leg["duration_s"] == 1980
    assert leg["steps"] == [{"mode": "SUBWAY", "line": "G", "from": None, "to": None, "headsign": None,
                             "title": "", "color": "#ff9500", "minutes": 17}]
    assert [p["mode"] for p in res.json["parts"]] == ["WALK", "SUBWAY"]
    assert fake_transitous[0]["maxPreTransitTime"] == 2700
    assert fake_transitous[0]["language"] == "en"


def test_transit_names_in_the_users_language(client, alice, fake_transitous):
    body = {"mode": "transit", "points": [[35.68, 139.76], [35.65, 139.70]], "lang": "fr"}
    client.post("/routes", json=body, headers=alice)
    assert fake_transitous[0]["language"] == "fr"


def test_transit_leg_without_journey_is_none(client, alice, fake_transitous):
    body = {"mode": "transit", "points": [[35.68, 139.76], [0.0, 0.0], [35.65, 139.70]]}
    res = client.post("/routes", json=body, headers=alice).json
    assert res["legs"][0] is not None and res["legs"][1] is None
    assert res["parts"][-1]["mode"] == "NONE"  # drawn as a straight line


def test_ride_the_service_did_not_answer_marks_the_day_incomplete(client, alice, fake_transitous, monkeypatch):
    body = {"mode": "transit", "points": [[35.68, 139.76], [35.65, 139.70]], "date": "2026-10-17"}
    assert client.post("/routes", json=body, headers=alice).json["incomplete"] is False

    def down(service, url, params=None):
        raise transit.UpstreamError("transitous: timed out")
    monkeypatch.setattr(transit, "fetch_json", down)
    other = {"mode": "transit", "points": [[35.60, 139.70], [35.61, 139.71]], "date": "2026-10-17"}
    res = client.post("/routes", json=other, headers=alice).json
    assert res["incomplete"] is True and res["legs"] == [None]
    # "No journey exists" (see the test above) is a real answer, not incomplete.
    monkeypatch.setattr(transit, "fetch_json", lambda service, url, params=None: {"itineraries": []})
    assert client.post("/routes", json=other, headers=alice).json["incomplete"] is False


def test_a_busy_queue_or_a_long_day_does_not_hold_the_request(client, alice, fake_transitous, monkeypatch):
    """Rides wait at most QUEUE_WAIT for their turn, and a day stops asking
    after DAY_BUDGET; what's left is unanswered (incomplete, asked again)."""
    monkeypatch.setattr(transit, "QUEUE_WAIT", 0.05)
    body = {"mode": "transit", "points": [[35.1, 139.1], [35.2, 139.2]], "date": "2026-10-17"}
    transit._upstream.acquire()  # someone else's ride is being asked
    try:
        res = client.post("/routes", json=body, headers=alice).json
    finally:
        transit._upstream.release()
    assert res["incomplete"] is True and res["legs"] == [None] and fake_transitous == []

    clock = iter([0, 0, 100, 100, 100])
    monkeypatch.setattr(transit.time, "monotonic", lambda: next(clock))
    three = {"mode": "transit", "points": [[35.3, 139.3], [35.4, 139.4], [35.5, 139.5]], "date": "2026-10-17"}
    res = client.post("/routes", json=three, headers=alice).json
    assert res["legs"][0] is not None and res["legs"][1] is None and res["incomplete"] is True


def test_transit_day_is_saved_and_survives_a_restart(client, alice, fake_transitous, app):
    """Saved in the database (7 days) like road routes, so a restart (which
    empties the in-memory cache) doesn't ask Transitous again."""
    body = {"mode": "transit", "points": [[35.68, 139.76], [35.65, 139.70]], "date": "2026-10-17"}
    first = client.post("/routes", json=body, headers=alice).json
    transit._cache.clear()  # what a restart does
    assert client.post("/routes", json=body, headers=alice).json == first
    assert len(fake_transitous) == 1
    # Another language or date is another day plan.
    client.post("/routes", json={**body, "lang": "he"}, headers=alice)
    assert len(fake_transitous) == 2

    # Past its 7 days: asked again.
    with app.app_context():
        for row in db.session.scalars(select(SavedRoute)):
            row.created_at = utcnow() - routes.TRANSIT_KEEP - dt.timedelta(hours=1)
        db.session.commit()
    transit._cache.clear()
    client.post("/routes", json=body, headers=alice)
    assert len(fake_transitous) == 3


def test_incomplete_transit_day_is_not_saved(client, alice, fake_transitous, monkeypatch):
    def down(service, url, params=None):
        raise transit.UpstreamError("transitous: timed out")
    monkeypatch.setattr(transit, "fetch_json", down)
    body = {"mode": "transit", "points": [[35.60, 139.70], [35.61, 139.71]], "date": "2026-10-17"}
    assert client.post("/routes", json=body, headers=alice).json["incomplete"] is True
    monkeypatch.setattr(transit, "fetch_json", lambda service, url, params=None: {"itineraries": []})
    assert client.post("/routes", json=body, headers=alice).json["incomplete"] is False  # asked again


def test_transit_is_cached_per_pair_and_date(client, alice, fake_transitous):
    body = {"mode": "transit", "points": [[35.68, 139.76], [35.65, 139.70]], "date": "2026-10-17"}
    client.post("/routes", json=body, headers=alice)
    client.post("/routes", json=body, headers=alice)
    assert len(fake_transitous) == 1


def test_road_routes_ask_for_a_wide_snap_radius(client, alice, monkeypatch):
    sent = {}

    class Res:
        status_code, ok = 404, False

    def fake_post(url, json=None, headers=None, timeout=None):
        sent.update(json)
        return Res()

    monkeypatch.setattr(routes.session, "post", fake_post)
    monkeypatch.setenv("ORS_API_KEY", "k")
    client.post("/routes", json={"mode": "drive", "points": [[35.5494, 139.7798], [35.6586, 139.7454]]}, headers=alice)
    assert sent["radiuses"] == [2000, 2000]


def test_day_accepts_transit_mode(client, alice):
    trip = client.post("/trips", json={"name": "T"}, headers=alice).json
    day = client.post(f"/trips/{trip['id']}/days", json={"travel_mode": "transit"}, headers=alice)
    assert day.status_code == 201 and day.json["travel_mode"] == "transit"


def ride(mode, start, end, minutes):
    return {"mode": mode, "from": {"name": start}, "to": {"name": end}, "duration": minutes * 60}


def walk(minutes):
    return {"mode": "WALK", "from": {"name": "a"}, "to": {"name": "b"}, "duration": minutes * 60}


# Haneda (pin on the airfield) -> Tokyo Tower, as Transitous really answered.
DIRECT = {"duration": 62 * 60, "transfers": 0,
          "legs": [walk(19), ride("REGIONAL_RAIL", "Haneda Airport Terminal 3", "Daimon", 26), walk(17)]}
HOP = {"duration": 50 * 60, "transfers": 2,
       "legs": [walk(19), ride("REGIONAL_RAIL", "Haneda Airport Terminal 3", "Haneda Airport Terminal 1·2", 2), walk(2),
                ride("OTHER", "Haneda Airport Terminal 1·2", "Hamamatsucho", 13), walk(2),
                ride("SUBWAY", "Daimon", "Akabanebashi", 2), walk(10)]}
LOOP = {"duration": 48 * 60, "transfers": 2,
        "legs": [walk(19), ride("REGIONAL_RAIL", "Haneda Airport Terminal 3", "Tenkubashi", 1),
                 ride("REGIONAL_RAIL", "Tenkubashi", "Haneda Airport Terminal 3", 1),
                 ride("OTHER", "Haneda Airport Terminal 3", "Hamamatsucho", 13), walk(12)]}


def test_loops_are_detected():
    assert transit.has_loop(LOOP)
    assert not transit.has_loop(HOP)
    assert not transit.has_loop(DIRECT)


def test_best_itinerary_prefers_fewer_changes_and_no_loops():
    # The loop is "fastest" (48 min) and the hop 50 min with 2 changes; the
    # direct train (62 min, no changes) is what a person would take.
    assert transit.best_itinerary([LOOP, HOP, DIRECT]) is DIRECT
    # But a much faster journey still wins despite a change.
    quick = dict(HOP, duration=30 * 60, transfers=1)
    assert transit.best_itinerary([DIRECT, quick]) is quick
