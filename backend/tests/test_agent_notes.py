"""The AI's planning notes (trips.ai_notes, the save_notes tool) and fitting a
long conversation into a small model context (agent.fit)."""
from ashito.ai import agent
from ashito.ai.base import Message, ToolCall

from test_agent import kyoto, model, say, start, trip_of  # noqa: F401  (fixtures and helpers)

NOTES = "## Wishes\n- Relaxed pace, temples, ramen\n## Done\n- Day 1\n## Next\n- Day 2: Arashiyama"


def test_notes_are_saved_and_come_back_in_every_chat(client, alice, kyoto, model):  # noqa: F811
    model.replies = [model.call("save_notes", notes=NOTES), model.text("Noted.")]
    sid = start(client, alice, kyoto["trip"])
    session = say(client, alice, sid, "I like a relaxed pace, temples and ramen")
    tool = [s for s in session["steps"] if s["role"] == "tool"][0]
    assert (tool["summary"], tool["changed"]) == ("Updated its notes on the trip", True)
    assert trip_of(client, alice, kyoto["trip"])["ai_notes"] == NOTES

    # A brand-new chat on the same trip starts with them.
    model.replies = [model.text("Carrying on with day 2.")]
    sid2 = start(client, alice, kyoto["trip"])
    say(client, alice, sid2, "where were we?")
    first = model.calls[-1][1][0].content
    assert "Your planning notes" in first and "Day 2: Arashiyama" in first

    # Undo puts the old notes (none) back.
    client.post(f"/ai/sessions/{sid}/undo", headers=alice)
    assert trip_of(client, alice, kyoto["trip"])["ai_notes"] is None


def test_notes_must_be_short_and_not_empty(client, alice, kyoto, model):  # noqa: F811
    model.replies = [model.call("save_notes", notes="x" * 4001), model.call("save_notes", notes="  "),
                     model.text("ok")]
    sid = start(client, alice, kyoto["trip"])
    say(client, alice, sid, "notes")
    results = [m.content for m in model.calls[-1][1] if m.role == "tool"]
    assert "at most 4000 characters" in results[0] and "must not be empty" in results[1]


def test_without_notes_the_ai_is_told_to_start_them(client, alice, kyoto, model):  # noqa: F811
    model.replies = [model.text("hi")]
    sid = start(client, alice, kyoto["trip"])
    say(client, alice, sid, "hi")
    assert "No planning notes yet" in model.calls[0][1][0].content


def test_fit_keeps_the_newest_message_with_fresh_state_and_the_latest_steps():
    calls = [ToolCall(f"c{i}", "search_places", {"query": str(i)}) for i in range(4)]
    messages = [Message.user("<trip>\nold\n</trip>\n\nearlier question"), Message("assistant", "an answer")]
    messages.append(Message.user("<trip>\nas sent\n</trip>\n\nplan day 2"))
    for call in calls:
        messages += [Message("assistant", "", tool_calls=[call]), Message.tool_result(call, "r" * 300)]

    assert agent.fit(messages, 100_000, "<trip>\nnow\n</trip>") == messages  # fits: unchanged

    out = agent.fit(messages, 1500, "<trip>\nnow\n</trip>")
    assert out[0].content == agent.LEFT_OUT + "<trip>\nnow\n</trip>\n\nplan day 2"
    # Whole steps from the end of this turn, each tool result with its call.
    assert [m.role for m in out[1:]] == ["assistant", "tool", "assistant", "tool"]
    assert out[-1].tool_call_id == "c3"

    assert [m.role for m in agent.fit(messages, 10, "<trip></trip>")] == ["user"]


def test_a_long_turn_is_fitted_into_a_small_context(client, alice, kyoto, model, app, monkeypatch):  # noqa: F811
    monkeypatch.setitem(app.config, "AI_NUM_CTX", 4096)  # the smallest budget: 4000 characters
    big = {**KINKAKU_LIKE, "address": "y" * 600}
    monkeypatch.setattr("ashito.places.search_photon", lambda q, lat, lng, lang="en", bbox=None: [big] * 5)
    model.replies = [model.call("search_places", query=f"temple {i}") for i in range(6)] + [model.text("done")]
    sid = start(client, alice, kyoto["trip"])
    say(client, alice, sid, "find temples")
    last = model.calls[-1][1]
    assert last[0].content.startswith(agent.LEFT_OUT) and "Kyoto" in last[0].content
    assert last[0].content.endswith("find temples")
    assert sum(len(m.content) for m in last) <= agent.context_chars(4096) + 1000  # tool-call overhead aside


KINKAKU_LIKE = {"osm_ref": "W1", "name": "Some temple", "category": "Temple", "lat": 35.0, "lng": 135.7, "zoom": 15}
