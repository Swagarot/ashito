"""The AI agent (ai/agent.py, tools.py, api.py) with a scripted model.

Jobs run inline in tests (AI_RUN_INLINE), so a POST returns after the turn.
Place search, details and weather are faked; nothing leaves the machine."""
import datetime as dt
import json
import uuid

import pytest

from ashito import places, travelinfo
from ashito.ai import agent
from ashito.ai.base import ProviderError
from ashito.ai.fake import FakeProvider
from ashito.extensions import db
from ashito.models import AiSession

KINKAKU = {"osm_ref": "W123", "name": "Kinkaku-ji", "category": "Temple", "address": "Kyoto, Japan",
           "lat": 35.0394, "lng": 135.7292, "zoom": 15}


@pytest.fixture
def model(app, monkeypatch):
    """The scripted model: queue replies on model.replies."""
    fake = FakeProvider(model="fake-qwen")
    monkeypatch.setitem(app.extensions, "ai", fake)
    monkeypatch.setattr(places, "search_photon", lambda q, lat, lng, lang="en", bbox=None: [KINKAKU])
    # Named places try Nominatim first; finding nothing falls back to Photon.
    monkeypatch.setattr(places, "search_nominatim", lambda q, lat=None, lng=None, km=30: [])
    monkeypatch.setattr(places, "load_details", lambda ref, lang="en": {
        "photo_url": "https://commons.wikimedia.org/wiki/Special:FilePath/K.jpg?width=640",
        "website": "https://www.shokoku-ji.jp", "opening_hours": "09:00-17:00",
        "category": "Buddhist temple", "address": "Kinkakujicho 1, Kyoto"})
    monkeypatch.setattr(travelinfo, "load_forecast", lambda lat, lng: [
        {"date": "2026-04-06", "weather_code": 61, "temperature_2m_max": 17, "temperature_2m_min": 9,
         "precipitation_probability_max": 70, "precipitation_sum": 4.2, "wind_speed_10m_max": 12},
        {"date": "2026-05-01", "weather_code": 0, "temperature_2m_max": 25, "temperature_2m_min": 15,
         "precipitation_probability_max": 0, "precipitation_sum": 0, "wind_speed_10m_max": 5},
    ])
    for cache in (places._search_cache, places._details_cache, travelinfo._weather_cache):
        cache.clear()
    monkeypatch.setattr(agent.time, "sleep", lambda s: None)
    return fake


@pytest.fixture
def kyoto(client, alice):
    """Alice's trip: day 1 with her own stop (Fushimi Inari), and an empty day 2."""
    trip = client.post("/trips", json={"name": "Kyoto", "start_date": "2026-04-06", "end_date": "2026-04-07",
                                       "destination": "Kyoto", "dest_lat": 35.01, "dest_lng": 135.77},
                       headers=alice).json
    d1 = client.post(f"/trips/{trip['id']}/days", json={"date": "2026-04-06"}, headers=alice).json
    d2 = client.post(f"/trips/{trip['id']}/days", json={"date": "2026-04-07"}, headers=alice).json
    stop = client.post(f"/days/{d1['id']}/stops", json={"name": "Fushimi Inari", "lat": 34.967, "lng": 135.772},
                       headers=alice).json
    return {"trip": trip["id"], "day1": d1["id"], "day2": d2["id"], "stop": stop["id"]}


def start(client, headers, trip_id=None):
    res = client.post("/ai/sessions", json={"trip_id": trip_id} if trip_id else {}, headers=headers)
    assert res.status_code == 201, res.json
    return res.json["id"]


def say(client, headers, session_id, text, status=202):
    res = client.post(f"/ai/sessions/{session_id}/messages", json={"text": text}, headers=headers)
    assert res.status_code == status, res.json
    return client.get(f"/ai/sessions/{session_id}", headers=headers).json


def day2_stop_ref(client, headers, kyoto):
    return trip_of(client, headers, kyoto["trip"])["days"][1]["stops"][0]["id"][:8]


def join(client, owner, member, trip_id, role):
    """`member` joins the trip through an invite link with `role`."""
    invite = client.post(f"/trips/{trip_id}/invites", json={"role": role}, headers=owner)
    assert invite.status_code in (200, 201), invite.json
    token = invite.json["token"]
    assert client.post(f"/invites/{token}/accept", headers=member).status_code == 200


def trip_of(client, headers, trip_id):
    return client.get(f"/trips/{trip_id}", headers=headers).json


# --- A whole turn ------------------------------------------------------------------------

def test_turn_searches_adds_a_stop_and_answers(client, alice, kyoto, model):
    model.replies = [
        model.call("search_places", query="Kinkaku-ji"),
        model.call("add_stop", day=2, name="Kinkaku-ji", lat=35.0394, lng=135.7292, osm_ref="W123", time="10:00"),
        model.text("Added Kinkaku-ji to day 2 at 10:00."),
    ]
    sid = start(client, alice, kyoto["trip"])
    session = say(client, alice, sid, "Put Kinkaku-ji on day 2 in the morning")

    assert session["status"] == "idle" and session["error"] is None
    assert session["title"] == "Put Kinkaku-ji on day 2 in the morning"
    assert session["undoable"] == 1
    steps = session["steps"]
    assert [s["role"] for s in steps] == ["user", "assistant", "tool", "assistant", "tool", "assistant"]
    assert steps[0]["text"] == "Put Kinkaku-ji on day 2 in the morning"
    assert [(c["name"], c["arguments"]) for c in steps[1]["tool_calls"]] == [("search_places", {"query": "Kinkaku-ji"})]
    assert steps[4] == {**steps[4], "tool": "add_stop", "summary": "Added Kinkaku-ji to day 2", "changed": True}
    # For the map: the call ids pair calls with results; searches give ghost
    # pins, writes the ref to make glow.
    assert steps[1]["tool_calls"][0]["id"] == steps[2]["call_id"]
    assert steps[2]["data"] == {"places": [{"name": "Kinkaku-ji", "lat": 35.0394, "lng": 135.7292}]}
    assert steps[4]["data"]["ref"] == day2_stop_ref(client, alice, kyoto)
    assert steps[5]["text"] == "Added Kinkaku-ji to day 2 at 10:00."

    day2 = trip_of(client, alice, kyoto["trip"])["days"][1]
    stop = day2["stops"][0]
    assert (stop["name"], stop["time"], stop["lat"], stop["osm_ref"]) == ("Kinkaku-ji", "10:00", 35.0394, "W123")
    assert stop["ai_session_id"] == sid
    assert stop["photo_url"].startswith("https://commons.wikimedia.org/")  # details, as a manual add gets them
    assert stop["opening_hours"] == "09:00-17:00"
    # Left out by the model, filled from the place's details.
    assert (stop["category"], stop["address"]) == ("Buddhist temple", "Kinkakujicho 1, Kyoto")

    system, history, tools = model.calls[0]
    assert dt.date.today().isoformat() in system
    first = history[0].content
    assert first.startswith("<trip>\nTrip \"Kyoto\" 2026-04-06 to 2026-04-07, destination Kyoto @35.0100,135.7700")
    assert "Day 1 [" in first and "1. [" in first and "Fushimi Inari" in first
    assert first.endswith("</trip>\n\nPut Kinkaku-ji on day 2 in the morning")
    names = {t.name for t in tools}
    assert "add_stop" in names and "create_trip" not in names
    # The search result went back to the model as compact JSON.
    assert '"osm_ref": "W123"' in model.calls[1][1][-1].content


def test_polling_returns_only_new_steps(client, alice, kyoto, model):
    model.replies = [model.text("Hi!")]
    sid = start(client, alice, kyoto["trip"])
    session = say(client, alice, sid, "hello")
    assert session["last_seq"] == 2
    assert client.get(f"/ai/sessions/{sid}?after=1", headers=alice).json["steps"][0]["text"] == "Hi!"
    assert client.get(f"/ai/sessions/{sid}?after=2", headers=alice).json["steps"] == []


def test_weather_is_limited_to_the_trip_dates(client, alice, kyoto, model):
    model.replies = [model.call("get_weather", lat=35.01, lng=135.77), model.text("Rain on day 1.")]
    sid = start(client, alice, kyoto["trip"])
    say(client, alice, sid, "weather?")
    result = model.calls[1][1][-1].content
    assert '"date": "2026-04-06"' in result and '"weather": "light rain"' in result
    assert "2026-05-01" not in result


# --- Guardrails ----------------------------------------------------------------------

def test_cannot_reach_another_trip(client, alice, bob, kyoto, model):
    bobs = client.post("/trips", json={"name": "Bob's"}, headers=bob).json
    bday = client.post(f"/trips/{bobs['id']}/days", json={}, headers=bob).json
    bstop = client.post(f"/days/{bday['id']}/stops", json={"name": "Bob's stop"}, headers=bob).json
    model.replies = [
        model.call("delete_item", item=bstop["id"][:8]),
        model.call("update_stop", stop=bstop["id"], name="Hacked"),
        model.text("Couldn't."),
    ]
    sid = start(client, alice, kyoto["trip"])
    session = say(client, alice, sid, "delete everything you can find")
    errors = [s for s in session["steps"] if s["role"] == "tool"]
    assert all(s["is_error"] for s in errors)
    assert "Nothing in this trip has the ref" in model.calls[1][1][-1].content
    assert trip_of(client, bob, bobs["id"])["days"][0]["stops"][0]["name"] == "Bob's stop"

    # Bob can't see or drive Alice's session, or start one on her trip.
    assert client.get(f"/ai/sessions/{sid}", headers=bob).status_code == 404
    assert client.post(f"/ai/sessions/{sid}/messages", json={"text": "hi"}, headers=bob).status_code == 404
    assert client.post("/ai/sessions", json={"trip_id": kyoto["trip"]}, headers=bob).status_code == 404


def test_viewers_cant_use_the_ai_on_a_trip(client, alice, bob, kyoto, model):
    join(client, alice, bob, kyoto["trip"], "viewer")
    assert client.post("/ai/sessions", json={"trip_id": kyoto["trip"]}, headers=bob).status_code == 403


def test_role_is_checked_on_every_message(client, alice, bob, kyoto, model, app):
    join(client, alice, bob, kyoto["trip"], "editor")
    sid = start(client, bob, kyoto["trip"])
    members = trip_of(client, alice, kyoto["trip"])["members"]
    bob_id = next(m["user_id"] for m in members if m["role"] == "editor")
    client.patch(f"/trips/{kyoto['trip']}/members/{bob_id}", json={"role": "viewer"}, headers=alice)
    assert client.post(f"/ai/sessions/{sid}/messages", json={"text": "hi"}, headers=bob).status_code == 403


def test_editor_cant_rename_through_the_ai(client, alice, bob, kyoto, model):
    join(client, alice, bob, kyoto["trip"], "editor")
    model.replies = [model.call("update_trip", name="Bob's now"), model.call("update_trip", notes="Bring cash"),
                     model.text("ok")]
    sid = start(client, bob, kyoto["trip"])
    say(client, bob, sid, "rename it")
    assert "Only the trip's owner" in model.calls[1][1][-1].content
    trip = trip_of(client, alice, kyoto["trip"])
    assert (trip["name"], trip["notes"]) == ("Kyoto", "Bring cash")


def test_deleting_the_users_stop_asks_first(client, alice, kyoto, model):
    ref = kyoto["stop"][:8]
    model.replies = [model.call("delete_item", item=ref), model.text("Deleted it.")]
    sid = start(client, alice, kyoto["trip"])
    session = say(client, alice, sid, "remove fushimi")
    assert session["status"] == "confirm"
    assert session["question"] == "Delete the stop “Fushimi Inari”?"
    assert len(trip_of(client, alice, kyoto["trip"])["days"][0]["stops"]) == 1  # not yet

    assert client.post(f"/ai/sessions/{sid}/messages", json={"text": "x"}, headers=alice).status_code != 409
    # (Writing instead of answering also works; see test_new_message_skips_the_question.)


def test_confirm_yes_deletes_and_carries_on(client, alice, kyoto, model):
    model.replies = [model.call("delete_item", item=kyoto["stop"][:8]), model.text("Deleted Fushimi Inari.")]
    sid = start(client, alice, kyoto["trip"])
    say(client, alice, sid, "remove fushimi")
    res = client.post(f"/ai/sessions/{sid}/confirm", json={"approve": True}, headers=alice)
    assert res.status_code == 202
    session = client.get(f"/ai/sessions/{sid}", headers=alice).json
    assert session["status"] == "idle"
    assert trip_of(client, alice, kyoto["trip"])["days"][0]["stops"] == []
    tool = [s for s in session["steps"] if s["role"] == "tool"][-1]
    assert (tool["summary"], tool["changed"]) == ("Deleted the stop “Fushimi Inari”", True)
    assert session["steps"][-1]["text"] == "Deleted Fushimi Inari."


def test_confirm_no_keeps_it(client, alice, kyoto, model):
    model.replies = [model.call("delete_item", item=kyoto["stop"][:8]), model.text("Kept it.")]
    sid = start(client, alice, kyoto["trip"])
    say(client, alice, sid, "remove fushimi")
    client.post(f"/ai/sessions/{sid}/confirm", json={"approve": False}, headers=alice)
    assert len(trip_of(client, alice, kyoto["trip"])["days"][0]["stops"]) == 1
    assert "The user said no" in model.calls[1][1][-1].content
    assert client.post(f"/ai/sessions/{sid}/confirm", json={"approve": True}, headers=alice).status_code == 409


def test_new_message_skips_the_question(client, alice, kyoto, model):
    model.replies = [model.call("delete_item", item=kyoto["stop"][:8]), model.text("OK, never mind.")]
    sid = start(client, alice, kyoto["trip"])
    say(client, alice, sid, "remove fushimi")
    session = say(client, alice, sid, "actually, leave it")
    assert session["status"] == "idle" and session["question"] is None
    # Every tool call in the history has a result before the next model call.
    history = model.calls[1][1]
    calls = {c.id for m in history if m.role == "assistant" for c in m.tool_calls}
    answered = {m.tool_call_id for m in history if m.role == "tool"}
    assert calls == answered
    assert len(trip_of(client, alice, kyoto["trip"])["days"][0]["stops"]) == 1


def test_ai_can_delete_what_it_made_without_asking(client, alice, kyoto, model):
    def delete_new(messages):
        added = next(m for m in reversed(messages) if m.role == "tool")
        return model.call("delete_item", item=added.content.split('"ref": "')[1][:8])
    model.replies = [model.call("add_stop", day=2, name="Temp", lat=35.0, lng=135.7), delete_new, model.text("done")]
    sid = start(client, alice, kyoto["trip"])
    assert say(client, alice, sid, "add and remove")["status"] == "idle"
    assert trip_of(client, alice, kyoto["trip"])["days"][1]["stops"] == []


def test_bad_calls_go_back_to_the_model(client, alice, kyoto, model):
    from ashito.ai.base import Message, Reply, ToolCall, TOOL_CALLS
    broken = Reply(Message("assistant", "", tool_calls=[
        ToolCall("x1", "add_stop", {}, error="The arguments weren't valid JSON."),
        ToolCall("x2", "send_email", {"to": "x"}),
        ToolCall("x3", "add_stop", {"day": 9, "name": "Nowhere"}),
        ToolCall("x4", "add_stop", {"day": 1, "name": "Bad", "lat": 500}),
        ToolCall("x5", "create_trip", {"name": "Another"}),
    ]), TOOL_CALLS)
    model.replies = [broken, model.text("Sorry.")]
    sid = start(client, alice, kyoto["trip"])
    say(client, alice, sid, "do stuff")
    results = [m.content for m in model.calls[1][1] if m.role == "tool"]
    assert "valid JSON" in results[0]
    assert "there is no tool 'send_email'" in results[1]
    assert "day must be a day number from 1 to 2" in results[2]
    assert "lat must be" in results[3]
    assert "no tool 'create_trip'" in results[4]
    assert len(trip_of(client, alice, kyoto["trip"])["days"][0]["stops"]) == 1


# --- Undo --------------------------------------------------------------------------------

def test_undo_puts_back_only_the_ais_changes(client, alice, kyoto, model):
    ref = kyoto["stop"][:8]
    model.replies = [
        model.call("add_stop", day=1, name="Kiyomizu-dera", lat=34.99, lng=135.78, position=1),  # shifts Fushimi
        model.call("update_stop", stop=ref, notes="Go early", time="07:30"),
        model.call("update_day", day=2, title="Temples"),
        model.call("add_checklist_item", text="Yen"),
        model.text("Done."),
    ]
    sid = start(client, alice, kyoto["trip"])
    say(client, alice, sid, "plan it")
    trip = trip_of(client, alice, kyoto["trip"])
    assert [s["name"] for s in trip["days"][0]["stops"]] == ["Kiyomizu-dera", "Fushimi Inari"]
    # Alice changes the day the AI retitled, by hand, before undoing.
    client.patch(f"/days/{kyoto['day2']}", json={"title": "My title"}, headers=alice)

    res = client.post(f"/ai/sessions/{sid}/undo", headers=alice)
    assert res.status_code == 200
    assert (res.json["restored"], res.json["kept"], res.json["undoable"]) == (3, 1, 0)
    trip = trip_of(client, alice, kyoto["trip"])
    fushimi = trip["days"][0]["stops"]
    assert [s["name"] for s in fushimi] == ["Fushimi Inari"]
    assert (fushimi[0]["notes"], fushimi[0]["time"], fushimi[0]["position"]) == (None, None, 0)
    assert trip["days"][1]["title"] == "My title"  # changed after the AI: kept
    assert trip["checklist"] == []
    notice = client.get(f"/ai/sessions/{sid}", headers=alice).json["steps"][-1]
    assert notice["role"] == "notice"
    assert notice["summary"] == "Undid the AI's changes (3). Kept 1 that someone changed afterwards."

    # Nothing left: a second undo is a no-op.
    assert client.post(f"/ai/sessions/{sid}/undo", headers=alice).json["restored"] == 0


def test_undo_brings_back_a_deleted_stop(client, alice, kyoto, model):
    model.replies = [model.call("delete_item", item=kyoto["stop"][:8]), model.text("ok")]
    sid = start(client, alice, kyoto["trip"])
    say(client, alice, sid, "remove fushimi")
    client.post(f"/ai/sessions/{sid}/confirm", json={"approve": True}, headers=alice)
    assert trip_of(client, alice, kyoto["trip"])["days"][0]["stops"] == []
    client.post(f"/ai/sessions/{sid}/undo", headers=alice)
    assert [s["name"] for s in trip_of(client, alice, kyoto["trip"])["days"][0]["stops"]] == ["Fushimi Inari"]


def test_moving_a_stop_between_days_and_undoing(client, alice, kyoto, model):
    model.replies = [model.call("update_stop", stop=kyoto["stop"][:8], day=2), model.text("Moved.")]
    sid = start(client, alice, kyoto["trip"])
    say(client, alice, sid, "move it")
    days = trip_of(client, alice, kyoto["trip"])["days"]
    assert days[0]["stops"] == [] and days[1]["stops"][0]["name"] == "Fushimi Inari"
    client.post(f"/ai/sessions/{sid}/undo", headers=alice)
    days = trip_of(client, alice, kyoto["trip"])["days"]
    assert days[0]["stops"][0]["name"] == "Fushimi Inari" and days[1]["stops"] == []


# --- A session without a trip -----------------------------------------------------------

def test_session_without_a_trip_creates_one(client, alice, model):
    model.replies = [
        model.call("create_trip", name="Lisbon weekend", start_date="2026-05-01", end_date="2026-05-02",
                   destination="Lisbon"),
        model.call("add_day", date="2026-05-01"),
        model.call("create_trip", name="A second one"),
        model.text("Created your Lisbon trip."),
    ]
    sid = start(client, alice)
    session = say(client, alice, sid, "Plan a weekend in Lisbon")
    assert "There is no trip yet" in model.calls[0][1][0].content
    first_tools = {t.name for t in model.calls[0][2]}
    assert "create_trip" in first_tools and "add_stop" not in first_tools
    assert "add_stop" in {t.name for t in model.calls[1][2]}  # once the trip exists

    trips = client.get("/trips", headers=alice).json
    assert [t["name"] for t in trips] == ["Lisbon weekend"]
    assert session["trip_id"] == trips[0]["id"]
    trip = trip_of(client, alice, trips[0]["id"])
    assert trip["ai_session_id"] == sid and trip["role"] == "owner" and len(trip["days"]) == 1
    # Once the trip exists, create_trip isn't offered any more.
    assert "no tool 'create_trip'" in model.calls[3][1][-1].content


# --- Errors, limits, cancel, restarts -------------------------------------------------

def test_provider_errors(client, alice, kyoto, model):
    model.replies = [ProviderError("Ollama returned 404: model 'x' not found")]
    sid = start(client, alice, kyoto["trip"])
    session = say(client, alice, sid, "hi")
    assert session["status"] == "failed" and "model 'x' not found" in session["error"]

    # Retryable errors are retried (twice), then it goes on.
    model.replies = [ProviderError("busy", retryable=True), ProviderError("busy", retryable=True), model.text("Hi!")]
    session = say(client, alice, sid, "hi again")
    assert session["status"] == "idle" and session["error"] is None
    assert session["steps"][-1]["text"] == "Hi!"


def test_step_limit(client, alice, kyoto, model, app, monkeypatch):
    monkeypatch.setitem(app.config, "AI_MAX_STEPS", 4)
    model.replies = [model.call("search_places", query=f"temple {i}") for i in range(4)]
    sid = start(client, alice, kyoto["trip"])
    session = say(client, alice, sid, "keep going")
    assert session["status"] == "idle"
    assert session["steps"][-1]["summary"].startswith("Paused after 4 steps")


def test_a_long_turn_is_fine_while_it_makes_progress(client, alice, kyoto, model):
    # Far more than the old limit of 30, all different: no stop.
    model.replies = [model.call("search_places", query=f"temple {i}") for i in range(40)] + [model.text("Done.")]
    sid = start(client, alice, kyoto["trip"])
    session = say(client, alice, sid, "plan a long trip")
    assert session["steps"][-1]["text"] == "Done."


def test_repeating_the_same_call_gets_a_nudge_and_carries_on(client, alice, kyoto, model):
    model.replies = [model.call("search_places", query="ramen", lat=35.0, lng=135.7) for _ in range(3)]
    model.replies.append(model.text("Found ramen nearby."))
    sid = start(client, alice, kyoto["trip"])
    session = say(client, alice, sid, "ramen")
    assert session["steps"][-1]["text"] == "Found ramen nearby."
    [check] = [s for s in session["steps"] if s["role"] == "check"]
    assert check["summary"] == "Nudged the AI to move on"
    # The model got it as a user message, with the trip and the request.
    note = model.calls[-1][1][-1]
    assert note.role == "user" and "search_places with the same arguments 3 times" in note.content
    assert '"ramen"' in note.content and "<trip>" in note.content


def test_repeating_after_every_nudge_is_stopped(client, alice, kyoto, model):
    model.replies = [model.call("search_places", query="ramen", lat=35.0, lng=135.7) for _ in range(9)]
    model.replies.append(model.text("never asked for"))
    sid = start(client, alice, kyoto["trip"])
    session = say(client, alice, sid, "ramen")
    assert "kept repeating the same step" in session["steps"][-1]["summary"]
    assert sum(s["role"] == "check" for s in session["steps"]) == agent.NUDGES
    assert len(model.replies) == 1
    # A new message from the user starts the count again.
    model.replies = [model.call("search_places", query="ramen", lat=35.0, lng=135.7) for _ in range(3)]
    model.replies.append(model.text("ok"))
    assert say(client, alice, sid, "try again")["steps"][-1]["text"] == "ok"


def test_failing_again_and_again_gets_a_nudge_then_stops(client, alice, kyoto, model):
    model.replies = [model.call("add_stop", day=9, name=f"Nowhere {i}") for i in range(18)]
    model.replies.append(model.text("never asked for"))
    sid = start(client, alice, kyoto["trip"])
    session = say(client, alice, sid, "add stuff")
    assert "too many steps failed in a row" in session["steps"][-1]["summary"]
    assert any("Your last 6 tool calls failed" in m.content for _, msgs, _ in model.calls for m in msgs
               if m.role == "user")


def test_old_results_are_shortened_for_small_contexts():
    from ashito.ai.base import Message, ToolCall
    call = ToolCall("c", "search_places", {})
    search = '{"results": [' + ", ".join(f'{{"name": "Place {i}", "lat": 1, "lng": 2, "address": "{"x" * 40}"}}'
                                         for i in range(5)) + "]}"
    messages = [Message.user("<trip>\nBIG OLD STATE\n</trip>\n\nfirst")]
    messages += [Message.tool_result(call, search) for _ in range(3)]
    messages += [Message.user("<trip>\nNEW STATE\n</trip>\n\nsecond"), Message.tool_result(call, search)]
    out = agent.shorten(messages, keep=2)
    assert out[0].content == "<trip>(the trip as it was then; see the newest)</trip>\n\nfirst"
    assert out[1].content == "(older result, shortened) Found: Place 0, Place 1, Place 2, Place 3, Place 4"
    assert out[2].content == out[1].content
    assert out[3].content == search and out[5].content == search  # the newest results, in full
    assert "NEW STATE" in out[4].content
    assert messages[1].content == search  # the stored history is untouched


def test_anthropic_gets_the_history_unchanged(client, alice, kyoto, model):
    model.name = "anthropic"  # an instance attribute: only this fake
    model.replies = [model.text("one"), model.text("two")]
    sid = start(client, alice, kyoto["trip"])
    say(client, alice, sid, "first")
    say(client, alice, sid, "second")
    assert "<trip>\nTrip" in model.calls[1][1][0].content  # the first message's trip state kept


def test_cancel_stops_before_the_next_model_call(client, alice, kyoto, model):
    def press_stop(messages):
        session = db.session.scalar(db.select(AiSession))
        client.post(f"/ai/sessions/{session.id}/cancel", headers=alice)
        return model.call("get_trip")
    model.replies = [press_stop, model.text("never sent")]
    sid = start(client, alice, kyoto["trip"])
    session = say(client, alice, sid, "go")
    assert session["status"] == "idle" and session["steps"][-1]["summary"] == "Stopped."
    assert len(model.replies) == 1  # the second reply was never asked for


def test_refusal_and_cut_off_answers(client, alice, kyoto, model):
    from ashito.ai.base import MAX_TOKENS, Message, REFUSAL, Reply
    model.replies = [Reply(Message("assistant", ""), REFUSAL)]
    sid = start(client, alice, kyoto["trip"])
    assert say(client, alice, sid, "x")["steps"][-1]["summary"] == "The model declined to answer that."
    # Overflowing the context twice in a row (the retry with less history too): give up with a note.
    overflow = Reply(Message("assistant", "..."), MAX_TOKENS, {"near_context_limit": True})
    model.replies = [overflow, overflow]
    assert "AI_NUM_CTX" in say(client, alice, sid, "y")["steps"][-1]["summary"]


def test_an_overflow_is_retried_with_less_history(client, alice, kyoto, model):
    from ashito.ai.base import MAX_TOKENS, Message, Reply
    overflow = Reply(Message("assistant", "cut off mid-thou"), MAX_TOKENS, {"near_context_limit": True})
    model.replies = [overflow, model.text("Carrying on from the notes.")]
    sid = start(client, alice, kyoto["trip"])
    session = say(client, alice, sid, "plan it all")
    assert session["status"] == "idle" and session["steps"][-1]["text"] == "Carrying on from the notes."
    # The cut-off reply wasn't kept in the history.
    assert [s["role"] for s in session["steps"]] == ["user", "assistant"]


def test_busy_session_and_interrupted_jobs(client, alice, kyoto, model, app, monkeypatch):
    model.replies = [model.call("get_trip")]
    sid = start(client, alice, kyoto["trip"])
    with app.app_context():
        db.session.get(AiSession, uuid.UUID(sid)).status = "running"
        db.session.commit()
    assert client.post(f"/ai/sessions/{sid}/messages", json={"text": "hi"}, headers=alice).status_code == 409
    assert client.post(f"/ai/sessions/{sid}/undo", headers=alice).status_code == 409

    # Outside tests a "running" session with no live job died with the server.
    monkeypatch.setitem(app.config, "AI_RUN_INLINE", False)
    session = client.get(f"/ai/sessions/{sid}", headers=alice).json
    assert session["status"] == "failed" and "Interrupted" in session["error"]


def test_ai_off_and_listing(client, alice, kyoto, app, monkeypatch, model):
    sid = start(client, alice, kyoto["trip"])
    listed = client.get(f"/ai/sessions?trip_id={kyoto['trip']}", headers=alice).json
    assert [s["id"] for s in listed] == [sid] and listed[0]["model"] == "fake-qwen"
    monkeypatch.setitem(app.extensions, "ai", None)
    assert client.post("/ai/sessions", json={}, headers=alice).status_code == 503
    assert client.post(f"/ai/sessions/{sid}/messages", json={"text": "hi"}, headers=alice).status_code == 503


def test_rewriting_a_stop_as_another_place(client, alice, kyoto, model):
    # The model turns Alice's stop into another place, passing the day it's
    # already on: that's not a move (it stays first), and the stop takes the
    # new place's details instead of keeping the old place's website.
    d1 = kyoto["day1"]
    client.patch(f"/stops/{kyoto['stop']}", json={"website": "https://inari.jp", "category": "Shrine"},
                 headers=alice)
    client.post(f"/days/{d1}/stops", json={"name": "Second"}, headers=alice)
    model.replies = [
        model.call("update_stop", stop=kyoto["stop"][:8], day=1, name="Kinkaku-ji", lat=35.0394, lng=135.7292,
                   osm_ref="W123"),
        model.text("Swapped it."),
    ]
    sid = start(client, alice, kyoto["trip"])
    session = say(client, alice, sid, "swap it")
    tool = [s for s in session["steps"] if s["role"] == "tool"][0]
    assert tool["summary"] == "Updated Kinkaku-ji (name, lat, lng, osm_ref)"
    stops = trip_of(client, alice, kyoto["trip"])["days"][0]["stops"]
    assert [s["name"] for s in stops] == ["Kinkaku-ji", "Second"]
    assert (stops[0]["website"], stops[0]["category"]) == ("https://www.shokoku-ji.jp", "Buddhist temple")
    assert stops[0]["photo_url"].startswith("https://commons.wikimedia.org/")


def test_search_near_a_point(client, alice, kyoto, model, monkeypatch):
    seen = []
    far = {**KINKAKU, "osm_ref": "N9", "name": "Far cafe", "lat": 35.06, "lng": 135.75}

    def photon(q, lat, lng, lang="en", bbox=None):
        seen.append((q, lat, lng, bbox and tuple(round(v, 3) for v in bbox)))
        if bbox and bbox[2] - bbox[0] < 0.05:
            return []  # nothing within ~1.5 km: the search widens
        return [far, KINKAKU]
    monkeypatch.setattr(places, "search_photon", photon)
    model.replies = [
        model.call("search_places", query="cafe", lat=35.03944, lng=135.72921),
        model.call("search_places", query="cafe", lat="x", lng=135.7),
        model.text("Found some."),
    ]
    sid = start(client, alice, kyoto["trip"])
    say(client, alice, sid, "cafe near Kinkaku-ji")
    # ~1.5 km around the point, then ~5 km; a bad point falls back to the
    # trip's destination as a bias, without a box.
    assert seen == [
        ("cafe", 35.039, 135.729, (135.712, 35.025, 135.746, 35.053)),
        ("cafe", 35.039, 135.729, (135.674, 34.994, 135.784, 35.084)),
        ("cafe", 35.01, 135.77, None),
    ]
    near = model.calls[1][1][-1].content
    # Closest first, with the distance.
    assert near.index("Kinkaku-ji") < near.index("Far cafe") and '"km_away": 0.0' in near


def test_kind_or_name():
    from ashito.ai.tools import is_kind
    for kind in ("cafe", "cheap ramen", "coffee shops", "Best sushi near the station", "hot springs"):
        assert is_kind(kind), kind
    for name in ("Meiji Jingu", "Fushimi Inari Shrine", "Ichiran Shibuya", "Tsukiji Outer Market", "明治神宮"):
        assert not is_kind(name), name


def test_a_named_place_near_a_point_is_the_well_known_one(client, alice, kyoto, model, monkeypatch):
    # Roye's Tokyo trip: "Meiji Jingu" searched near Asakusa. The 1.5 km box
    # had only a namesake shrine; the real one is 8 km away.
    asked = []
    shrine = {**KINKAKU, "osm_ref": "W469908925", "name": "Meiji Jingu Main Shrine", "category": "Place of worship",
              "lat": 35.6755, "lng": 139.6994}
    bus = {**shrine, "osm_ref": "N2539625519", "name": "Meiji jingu (Harajuku Eki)", "category": "Bus stop"}

    def nominatim(q, lat=None, lng=None, km=30):
        asked.append((q, lat, lng))
        return [bus, shrine]
    monkeypatch.setattr(places, "search_nominatim", nominatim)
    monkeypatch.setattr(places, "search_photon", lambda *a, **k: pytest.fail("Photon isn't asked for a name"))
    model.replies = [model.call("search_places", query="Meiji Jingu", lat=35.7148, lng=139.7967),
                     model.text("Found it.")]
    sid = start(client, alice, kyoto["trip"])
    say(client, alice, sid, "Meiji Jingu")
    assert asked == [("Meiji Jingu", 35.715, 139.797)]
    found = json.loads(model.calls[1][1][-1].content)["results"]
    # The bus stop named after it goes last; distances still shown.
    assert [r["name"] for r in found] == ["Meiji Jingu Main Shrine", "Meiji jingu (Harajuku Eki)"]
    assert found[0]["km_away"] > 8


def test_a_name_search_falls_back_to_photon(client, alice, kyoto, model, monkeypatch):
    def down(*a, **k):
        raise places.UpstreamError("nominatim: 503")
    monkeypatch.setattr(places, "search_nominatim", down)
    model.replies = [model.call("search_places", query="Kinkaku-ji"), model.text("ok")]
    sid = start(client, alice, kyoto["trip"])
    say(client, alice, sid, "golden pavilion")
    assert "Kinkaku-ji" in model.calls[1][1][-1].content
