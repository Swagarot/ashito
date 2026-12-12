import { describe, expect, it } from "vitest";
import { aiActivity, aiProgress, changedTrip, chatItems, parseAnswer, plannedLastTurn } from "./chat.js";

describe("chatItems", () => {
  const steps = [
    { seq: 1, role: "user", text: "Plan Kyoto" },
    { seq: 2, role: "assistant", text: "", tool_calls: [
      { name: "search_places", arguments: { query: "Kinkaku-ji" } },
      { name: "get_weather", arguments: { lat: 35, lng: 135 } },
    ] },
    { seq: 3, role: "tool", tool: "search_places", summary: null, changed: false },
    { seq: 4, role: "tool", tool: "get_weather", summary: null, changed: false },
    { seq: 5, role: "assistant", text: "", tool_calls: [{ name: "add_stop", arguments: { day: 1, name: "Kinkaku-ji" } }] },
    { seq: 6, role: "tool", tool: "add_stop", summary: "Added Kinkaku-ji to day 1", changed: true },
    { seq: 7, role: "tool", tool: "add_stop", summary: null, changed: false, is_error: true },
    { seq: 8, role: "assistant", text: " Done! ", tool_calls: [] },
    { seq: 9, role: "check", summary: "Checked the plan: Day 2 (2026-04-07) has no stops" },
    { seq: 10, role: "notice", summary: "Stopped." },
  ];

  it("shows lookups as their call, writes as their result, and the answers", () => {
    expect(chatItems(steps).map((i) => [i.kind, i.text, i.done])).toEqual([
      ["user", "Plan Kyoto", undefined],
      ["activity", "Searched “Kinkaku-ji”", false],
      ["activity", "Checked the weather", false],
      ["activity", "Added Kinkaku-ji to day 1", true],
      ["ai", "Done!", undefined],
      ["activity", "Checked the plan: Day 2 (2026-04-07) has no stops", false],
      ["notice", "Stopped.", undefined],
    ]);
  });

  it("gives every item a unique key", () => {
    const keys = chatItems(steps).map((i) => i.key);
    expect(new Set(keys).size).toBe(keys.length);
  });

  it("knows when the trip changed", () => {
    expect(changedTrip(steps)).toBe(true);
    expect(changedTrip(steps.slice(0, 4))).toBe(false);
  });
});

describe("parseAnswer", () => {
  it("handles paragraphs, lists, headings and bold", () => {
    const text = "I planned **Day 1**:\nhave fun.\n\n### Schedule\n- **9:00** Ryoan-ji\n- 10:30 Kinkaku-ji\n1. one\n2) two";
    expect(parseAnswer(text)).toEqual([
      { type: "p", spans: [{ text: "I planned " }, { text: "Day 1", bold: true }, { text: ":" }, { text: " " },
        { text: "have fun." }] },
      { type: "h", spans: [{ text: "Schedule" }] },
      { type: "ul", items: [[{ text: "9:00", bold: true }, { text: " Ryoan-ji" }], [{ text: "10:30 Kinkaku-ji" }]] },
      { type: "ol", items: [[{ text: "one" }], [{ text: "two" }]] },
    ]);
  });

  it("starts a new paragraph after a blank line", () => {
    expect(parseAnswer("one\ntwo\n\nthree").map((b) => b.spans.map((s) => s.text).join(""))).toEqual([
      "one two", "three",
    ]);
  });

  it("never treats the model's text as HTML", () => {
    const [block] = parseAnswer("<img src=x onerror=alert(1)>");
    expect(block.spans).toEqual([{ text: "<img src=x onerror=alert(1)>" }]);
  });

  it("leaves lone asterisks alone", () => {
    expect(parseAnswer("2 * 3 = 6 and ****")[0].spans.map((s) => s.text).join("")).toBe("2 * 3 = 6 and ****");
  });
});

describe("aiActivity", () => {
  const kinkaku = { name: "Kinkaku-ji", lat: 35.0394, lng: 135.7292 };
  const steps = [
    { seq: 1, role: "user", text: "old turn" },
    { seq: 2, role: "assistant", tool_calls: [{ id: "a", name: "add_stop", arguments: { stop: "x" } }] },
    { seq: 3, role: "tool", call_id: "a", data: { ref: "oldref00" } },
    { seq: 4, role: "user", text: "lunch near Kinkaku-ji" },
    { seq: 5, role: "assistant", tool_calls: [{ id: "s", name: "search_places", arguments: { query: "ramen", lat: 35.04, lng: 135.73 } }] },
    { seq: 6, role: "tool", call_id: "s", data: { places: [kinkaku] } },
    { seq: 7, role: "assistant", tool_calls: [
      { id: "w", name: "add_stop", arguments: { day: 1, name: "Ramen Ya", lat: 35.041, lng: 135.731 } },
      { id: "d", name: "delete_item", arguments: { item: "abcd1234" } },
    ] },
    { seq: 8, role: "tool", call_id: "w", data: { ref: "1234abcd" } },
  ];

  it("shows nothing when the AI isn't working", () => {
    expect(aiActivity(steps, false)).toEqual({ cursor: null, ghosts: [], touched: [] });
  });

  it("follows the current turn: ghosts, glow, and a cursor on what's pending", () => {
    expect(aiActivity(steps, true)).toEqual({
      cursor: { lat: 35.041, lng: 135.731, label: "Removing something" },
      ghosts: [kinkaku],
      touched: ["1234abcd"], // not the old turn's
    });
  });

  it("says what it's about to do before the result arrives", () => {
    const act = aiActivity(steps.slice(0, 5), true);
    expect(act.cursor).toEqual({ lat: 35.04, lng: 135.73, label: "Searching “ramen”" });
    expect(act.ghosts).toEqual([]);
  });

  it("has no cursor before it has looked anywhere", () => {
    expect(aiActivity(steps.slice(0, 4), true).cursor).toBe(null);
  });

  it("starts at the trip's destination, or where a new trip is created", () => {
    const home = { lat: 31.77, lng: 35.21 };
    expect(aiActivity(steps.slice(0, 4), true, home).cursor).toEqual({ ...home, label: "Thinking" });
    const creating = [
      { seq: 1, role: "user", text: "Israel" },
      { seq: 2, role: "assistant", tool_calls: [{ id: "t", name: "create_trip", arguments: { name: "Israel", dest_lat: 31.7, dest_lng: 35.2 } }] },
    ];
    expect(aiActivity(creating, true).cursor).toEqual({ lat: 31.7, lng: 35.2, label: "Creating the trip" });
  });

  it("only shows search results near where it works, and picks the one nearest the trip", () => {
    const israel = { name: "Jerusalem", lat: 31.77, lng: 35.21 };
    const ohio = { name: "Jerusalem", lat: 39.85, lng: -81.09 };
    const nearIsrael = { name: "Old City", lat: 31.776, lng: 35.234 };
    const search = [
      { seq: 1, role: "user", text: "two weeks in Israel" },
      { seq: 2, role: "assistant", tool_calls: [{ id: "s", name: "search_places", arguments: { query: "Jerusalem" } }] },
      { seq: 3, role: "tool", call_id: "s", data: { places: [ohio, israel, nearIsrael] } },
    ];
    // With the trip in Israel: the Israeli result, and only results near it.
    const act = aiActivity(search, true, { lat: 32.0, lng: 34.8 });
    expect(act.cursor).toMatchObject({ lat: israel.lat, lng: israel.lng });
    expect(act.ghosts).toEqual([israel, nearIsrael]);
    // Without a trip location: the first result, still only its neighbours.
    expect(aiActivity(search, true).ghosts).toEqual([ohio]);
  });
});

describe("aiProgress (what the chat shows while the AI works)", () => {
  const at = (seconds, rest) => aiProgress({ startedAt: 1000, now: 1000 + seconds * 1000, ...rest });

  it("always has the time since the request", () => {
    expect(at(84, {})).toEqual({ elapsed: "1:24", days: null, left: null });
    expect(at(5, { total: 9, filled: 9, filledAtStart: 9 }).days).toBe(null); // nothing was empty: no bar
    expect(aiProgress({ startedAt: 5000, now: 1000 }).elapsed).toBe("0:00"); // clocks that disagree
  });

  it("counts the days with stops and guesses the rest from the pace so far", () => {
    expect(at(30, { total: 9, filled: 0, filledAtStart: 0 })).toEqual({
      elapsed: "0:30", days: { done: 0, total: 9, part: 0 }, left: null, // no pace to go by yet
    });
    // 3 days in 2 minutes, 6 to go: about 4 more.
    expect(at(120, { total: 9, filled: 3, filledAtStart: 0 }).left).toBe("about 4 min left");
    // Days that already had stops don't count towards the pace.
    expect(at(60, { total: 5, filled: 4, filledAtStart: 3 }).left).toBe("about 1 min left");
    expect(at(300, { total: 5, filled: 5, filledAtStart: 1 })).toMatchObject({ days: { part: 1 }, left: "finishing up" });
  });
});

describe("plannedLastTurn", () => {
  const tool = (seq, name, changed = true) => ({ seq, role: "tool", tool: name, changed });
  it("is true when the last request added days, stops or stays", () => {
    expect(plannedLastTurn([{ seq: 1, role: "user" }, tool(2, "search_places", false), tool(3, "add_stops")])).toBe(true);
    // An earlier request planned; the last one only moved a stop.
    expect(plannedLastTurn([{ seq: 1, role: "user" }, tool(2, "add_stops"), { seq: 3, role: "user" }, tool(4, "update_stop")])).toBe(false);
    expect(plannedLastTurn([{ seq: 1, role: "user" }, tool(2, "add_stop", false)])).toBe(false); // it failed
    expect(plannedLastTurn([])).toBe(false);
  });
});
