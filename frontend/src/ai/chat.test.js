import { describe, expect, it } from "vitest";
import { aiActivity, changedTrip, chatItems, parseAnswer } from "./chat.js";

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
    { seq: 9, role: "notice", summary: "Stopped." },
  ];

  it("shows lookups as their call, writes as their result, and the answers", () => {
    expect(chatItems(steps).map((i) => [i.kind, i.text, i.done])).toEqual([
      ["user", "Plan Kyoto", undefined],
      ["activity", "Searched “Kinkaku-ji”", false],
      ["activity", "Checked the weather", false],
      ["activity", "Added Kinkaku-ji to day 1", true],
      ["ai", "Done!", undefined],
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
});
