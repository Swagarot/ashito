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
