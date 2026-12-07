"""The end-of-turn plan check: a model that says it's done while days or
nights are still empty is shown what's missing, once per turn."""
import pytest

from test_agent import kyoto, model, say, start, trip_of  # noqa: F401  (fixtures and helpers)


@pytest.fixture(autouse=True)
def plan_check(app, monkeypatch):
    monkeypatch.setitem(app.config, "AI_PLAN_CHECK", True)


def kinkaku(model, day):  # noqa: F811
    return model.call("add_stop", day=day, name="Kinkaku-ji", lat=35.0394, lng=135.7292, osm_ref="W123")


def stay(model):  # noqa: F811
    return model.call("add_stay", name="Kyoto: central (choose a hotel)", lat=35.0, lng=135.76,
                      check_in="2026-04-06", check_out="2026-04-07")


def test_empty_day_is_pointed_out_and_filled(client, alice, kyoto, model):  # noqa: F811
    # Day 1 has Alice's stop; the model adds a stay but forgets day 2.
    model.replies = [stay(model), model.text("Planned both days."), kinkaku(model, 2), model.text("Now both are.")]
    sid = start(client, alice, kyoto["trip"])
    session = say(client, alice, sid, "plan the trip")

    [check] = [s for s in session["steps"] if s["role"] == "check"]
    assert check["summary"] == "Checked the plan: Day 2 (2026-04-07) has no stops"
    note = model.calls[2][1][-1]  # the call after "Planned both days."
    assert note.role == "user" and "- Day 2 (2026-04-07) has no stops" in note.content
    assert '"plan the trip"' in note.content
    assert session["steps"][-1]["text"] == "Now both are."
    assert len(trip_of(client, alice, kyoto["trip"])["days"][1]["stops"]) == 1


def test_only_once_per_turn(client, alice, kyoto, model):  # noqa: F811
    model.replies = [stay(model), model.text("Done."), model.text("Day 2 is a free day on purpose.")]
    sid = start(client, alice, kyoto["trip"])
    session = say(client, alice, sid, "plan the trip")
    assert session["status"] == "idle"
    assert session["steps"][-1]["text"] == "Day 2 is a free day on purpose."
    assert sum(s["role"] == "check" for s in session["steps"]) == 1


def test_missing_stays_are_pointed_out(client, alice, kyoto, model):  # noqa: F811
    model.replies = [kinkaku(model, 2), model.text("Done."), stay(model), model.text("Added the stay too.")]
    sid = start(client, alice, kyoto["trip"])
    session = say(client, alice, sid, "plan the trip")
    [check] = [s for s in session["steps"] if s["role"] == "check"]
    assert "there are no stays yet" in check["summary"]
    assert session["steps"][-1]["text"] == "Added the stay too."


def test_no_check_when_the_turn_changed_nothing(client, alice, kyoto, model):  # noqa: F811
    # Day 2 is empty, but the user only asked a question.
    model.replies = [model.text("Kyoto is lovely in April.")]
    sid = start(client, alice, kyoto["trip"])
    session = say(client, alice, sid, "is April good?")
    assert not [s for s in session["steps"] if s["role"] == "check"]
    assert session["steps"][-1]["text"] == "Kyoto is lovely in April."


def test_no_check_when_nothing_is_missing(client, alice, kyoto, model):  # noqa: F811
    model.replies = [stay(model), kinkaku(model, 2), model.text("Done.")]
    sid = start(client, alice, kyoto["trip"])
    session = say(client, alice, sid, "plan the trip")
    assert not [s for s in session["steps"] if s["role"] == "check"]


# --- Full days: several stops at once, and a middle day with one stop isn't a plan ---

def test_add_stops_fills_a_day_in_one_call(client, alice, kyoto, model):  # noqa: F811
    model.replies = [
        model.call("add_stops", day=2, stops=[
            {"name": "Cafe Bibliotic", "lat": 35.01, "lng": 135.76, "time": "09:00"},
            {"name": "Kinkaku-ji", "lat": 35.0394, "lng": 135.7292, "osm_ref": "W123", "time": "10:30"},
            {"name": "Bad time", "time": "half past nine"},
            {"name": "Pontocho dinner", "lat": 35.005, "lng": 135.771, "time": "19:00"},
        ]),
        model.text("Day 2 is planned."),
    ]
    sid = start(client, alice, kyoto["trip"])
    session = say(client, alice, sid, "fill day 2")
    tool = [s for s in session["steps"] if s["role"] == "tool"][0]
    assert tool["summary"] == "Added 3 stops to day 2: Cafe Bibliotic, Kinkaku-ji, Pontocho dinner"
    assert tool["changed"] and len(tool["data"]["refs"]) == 3
    stops = trip_of(client, alice, kyoto["trip"])["days"][1]["stops"]
    assert [(s["name"], s["time"][:5]) for s in stops] == [
        ("Cafe Bibliotic", "09:00"), ("Kinkaku-ji", "10:30"), ("Pontocho dinner", "19:00")]
    # The one that failed is reported to the model; the place's details were added.
    assert '"failed"' in model.calls[1][1][-1].content and "Bad time" in model.calls[1][1][-1].content
    assert stops[1]["category"] == "Buddhist temple"
    # One undo takes all of them back.
    assert client.post(f"/ai/sessions/{sid}/undo", headers=alice).status_code == 200
    assert trip_of(client, alice, kyoto["trip"])["days"][1]["stops"] == []


def test_add_stops_needs_real_stops(client, alice, kyoto, model):  # noqa: F811
    model.replies = [model.call("add_stops", day=2, stops=[]),
                     model.call("add_stops", day=2, stops=[{"lat": 1}]),
                     model.call("add_stops", day=2, stops=[{"name": f"s{i}"} for i in range(9)]),
                     model.text("ok")]
    sid = start(client, alice, kyoto["trip"])
    session = say(client, alice, sid, "fill day 2")
    assert [s["is_error"] for s in session["steps"] if s["role"] == "tool"] == [True, True, True]
    assert trip_of(client, alice, kyoto["trip"])["days"][1]["stops"] == []


def test_a_middle_day_with_one_stop_is_pointed_out(app, client, alice, model):  # noqa: F811
    from ashito.ai.tools import plan_gaps
    from ashito.extensions import db
    from ashito.models import Trip
    import uuid
    trip = client.post("/trips", json={"name": "Krakow"}, headers=alice).json
    days = [client.post(f"/trips/{trip['id']}/days", json={"date": f"2026-02-{18 + i}"}, headers=alice).json
            for i in range(4)]
    for day, count in zip(days, (1, 1, 3, 1)):
        for i in range(count):
            client.post(f"/days/{day['id']}/stops", json={"name": f"Stop {i}"}, headers=alice)
    with app.app_context():
        gaps = plan_gaps(db.session.get(Trip, uuid.UUID(trip["id"])))
    # Day 1 (arrival) and day 4 (departure) may be short; day 3 is full.
    assert [g for g in gaps if "stop" in g and "stay" not in g] == [
        "Day 2 (2026-02-19) has only 1 stop: a full day needs about 3 or more (morning, midday, evening)"]


def test_timed_stops_land_in_time_order(client, alice, kyoto, model):  # noqa: F811
    model.replies = [
        model.call("add_stops", day=2, stops=[{"name": "Sight", "time": "10:00"}, {"name": "Dinner", "time": "19:00"}]),
        model.call("add_stops", day=2, stops=[{"name": "Lunch", "time": "12:30"}, {"name": "No time"}]),
        model.call("add_stop", day=2, name="Breakfast", time="08:30"),
        model.text("ok"),
    ]
    sid = start(client, alice, kyoto["trip"])
    say(client, alice, sid, "fill day 2")
    stops = trip_of(client, alice, kyoto["trip"])["days"][1]["stops"]
    assert [s["name"] for s in stops] == ["Breakfast", "Sight", "Lunch", "Dinner", "No time"]
