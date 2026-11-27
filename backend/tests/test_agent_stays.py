"""Stays the AI sets up (add_stay / update_stay): a general place per base
city, so every day starts and ends somewhere; the user swaps in the hotel."""
from test_agent import kyoto, model, say, start, trip_of  # noqa: F401  (fixtures and helpers)


def tool_results(fake):
    return [m.content for m in fake.calls[-1][1] if m.role == "tool"]


def test_add_and_update_stays(client, alice, kyoto, model):  # noqa: F811
    model.replies = [
        model.call("add_stay", name="Kyoto: central (choose a hotel)", lat=35.0037, lng=135.7681,
                   check_in="2026-04-06", check_out="2026-04-08"),
        model.text("Added."),
    ]
    sid = start(client, alice, kyoto["trip"])
    session = say(client, alice, sid, "where do we sleep?")
    tool = [s for s in session["steps"] if s["role"] == "tool"][0]
    assert tool["summary"] == "Added the stay Kyoto: central (choose a hotel) (2026-04-06 to 2026-04-08)"
    assert tool["changed"]
    [stay] = trip_of(client, alice, kyoto["trip"])["lodgings"]
    assert (stay["check_in"], stay["check_out"], stay["bookends"]) == ("2026-04-06", "2026-04-08", True)
    assert stay["ai_session_id"] == sid and stay["lat"] == 35.0037

    # The model sees it with its ref, and can change it.
    model.replies = [model.call("update_stay", stay=stay["id"][:8], check_out="2026-04-07"), model.text("ok")]
    say(client, alice, sid, "one night less")
    assert "Stays (where the user sleeps):" in model.calls[-2][1][-1].content
    assert trip_of(client, alice, kyoto["trip"])["lodgings"][0]["check_out"] == "2026-04-07"


def test_stays_are_checked(client, alice, kyoto, model):  # noqa: F811
    model.replies = [
        model.call("add_stay", name="Kyoto", lat=35.0, lng=135.7, check_in="2026-04-06", check_out="2026-04-08"),
        model.call("add_stay", name="Osaka", lat=34.7, lng=135.5, check_in="2026-04-07", check_out="2026-04-09"),
        model.call("add_stay", name="Nara", lat=34.68, lng=135.8, check_in="2026-04-09", check_out="2026-04-08"),
        model.text("ok"),
    ]
    sid = start(client, alice, kyoto["trip"])
    say(client, alice, sid, "stays")
    results = tool_results(model)
    assert "warning" not in results[0]
    assert "Overlaps with:" in results[1] and "Kyoto" in results[1]  # added, with a warning to fix it
    assert "check_out must not be before check_in" in results[2]
    assert [s["name"] for s in trip_of(client, alice, kyoto["trip"])["lodgings"]] == ["Kyoto", "Osaka"]


def test_ai_made_stays_go_without_asking_and_with_undo(client, alice, kyoto, model):  # noqa: F811
    def delete_it(messages):
        ref = next(m for m in reversed(messages) if m.role == "tool").content.split('"ref": "')[1][:8]
        return model.call("delete_item", item=ref)
    model.replies = [
        model.call("add_stay", name="Kyoto", lat=35.0, lng=135.7, check_in="2026-04-06", check_out="2026-04-08"),
        delete_it,
        model.call("add_stay", name="Kyoto again", lat=35.0, lng=135.7, check_in="2026-04-06",
                   check_out="2026-04-08"),
        model.text("ok"),
    ]
    sid = start(client, alice, kyoto["trip"])
    assert say(client, alice, sid, "stays")["status"] == "idle"  # no question for its own stay
    assert [s["name"] for s in trip_of(client, alice, kyoto["trip"])["lodgings"]] == ["Kyoto again"]
    client.post(f"/ai/sessions/{sid}/undo", headers=alice)
    assert trip_of(client, alice, kyoto["trip"])["lodgings"] == []
