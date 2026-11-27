// Pure helpers for the AI chat (AiChat.jsx): turning the session's saved
// steps into what the chat shows, and a tiny Markdown subset for the AI's
// answers. No HTML is ever built from the model's text: everything becomes
// plain strings that React renders escaped.

// Read-only lookups have no result summary; describe the call itself.
function lookupLabel(call) {
  const a = call.arguments ?? {};
  switch (call.name) {
    case "search_places":
      return `Searched “${a.query ?? "places"}”`;
    case "get_weather":
      return "Checked the weather";
    case "get_trip":
      return "Looked at the trip";
    default:
      return null;
  }
}

const LOOKUPS = new Set(["search_places", "get_weather", "get_trip"]);

// Steps (from GET /ai/sessions/<id>) -> chat items:
//   {kind: "user", text} | {kind: "ai", text} | {kind: "activity", text, done}
//   | {kind: "notice", text}
// Writes show their result ("Added X to day 2", from the tool step) rather
// than the call, so each change appears once and only after it happened.
export function chatItems(steps) {
  const items = [];
  for (const s of steps) {
    if (s.role === "user") items.push({ key: s.seq, kind: "user", text: s.text ?? "" });
    else if (s.role === "notice") items.push({ key: s.seq, kind: "notice", text: s.summary ?? "" });
    else if (s.role === "assistant") {
      for (const [i, call] of (s.tool_calls ?? []).entries()) {
        const label = LOOKUPS.has(call.name) ? lookupLabel(call) : null;
        if (label) items.push({ key: `${s.seq}.${i}`, kind: "activity", text: label, done: false });
      }
      if (s.text?.trim()) items.push({ key: s.seq, kind: "ai", text: s.text.trim() });
    } else if (s.role === "tool" && s.summary) {
      items.push({ key: s.seq, kind: "activity", text: s.summary, done: s.changed });
    }
  }
  return items;
}

// Did any of these steps change a trip? (Then the trip list is refreshed.)
export const changedTrip = (steps) => steps.some((s) => s.role === "tool" && s.changed);

// A small Markdown subset, enough for the model's answers: paragraphs,
// "- " / "* " / "1. " lists, ### headings, **bold**.
// Returns blocks: {type: "p" | "h" | "ul" | "ol", spans | items: [spans]}
// where spans are [{text, bold}].
export function parseAnswer(text) {
  const blocks = [];
  let list = null;
  let paragraph = null; // the paragraph the next plain line continues
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    const bullet = line.match(/^[-*•]\s+(.*)$/);
    const numbered = line.match(/^\d+[.)]\s+(.*)$/);
    if (bullet || numbered) {
      const type = bullet ? "ul" : "ol";
      if (!list || list.type !== type) {
        list = { type, items: [] };
        blocks.push(list);
      }
      list.items.push(spans((bullet ?? numbered)[1]));
      paragraph = null;
      continue;
    }
    list = null;
    const heading = line.match(/^#{1,6}\s+(.*)$/);
    if (!line || heading) {
      // A blank line or a heading ends the paragraph.
      paragraph = null;
      if (heading) blocks.push({ type: "h", spans: spans(heading[1]) });
    } else if (paragraph) {
      // Consecutive lines form one paragraph.
      paragraph.spans.push({ text: " " }, ...spans(line));
    } else {
      paragraph = { type: "p", spans: spans(line) };
      blocks.push(paragraph);
    }
  }
  return blocks;
}

function spans(line) {
  return line
    .split(/(\*\*[^*]+\*\*)/)
    .filter(Boolean)
    .map((part) => (part.startsWith("**") && part.endsWith("**") && part.length > 4
      ? { text: part.slice(2, -2), bold: true }
      : { text: part }));
}

// --- What the map shows while the AI works ------------------------------------------

const WRITES = new Set(["add_stop", "update_stop", "add_idea", "add_day", "update_day", "delete_item"]);

function cursorLabel(call) {
  const a = call.arguments ?? {};
  switch (call.name) {
    case "search_places":
      return `Searching “${a.query ?? "places"}”`;
    case "get_weather":
      return "Checking the weather";
    case "get_trip":
      return "Looking at the trip";
    case "add_stop":
      return a.name ? `Adding ${a.name}` : "Adding a stop";
    case "add_idea":
      return a.name ? `Saving ${a.name}` : "Saving an idea";
    case "update_stop":
      return a.name ? `Updating ${a.name}` : "Updating a stop";
    case "create_trip":
      return "Creating the trip";
    case "delete_item":
      return "Removing something";
    default:
      return "Working";
  }
}

const coordsOf = (a) =>
  a && typeof a.lat === "number" && typeof a.lng === "number" ? { lat: a.lat, lng: a.lng } : null;

// Steps -> {cursor, ghosts, touched} for the map, only while the AI works:
//   cursor:  {lat, lng, label} where it's working now (the last place it
//            looked at or touched), with what it's doing;
//   ghosts:  the places its latest search found, as faint pins;
//   touched: refs (id prefixes) of rows it just wrote, to make them glow.
export function aiActivity(steps, running) {
  const none = { cursor: null, ghosts: [], touched: [] };
  if (!running) return none;
  let start = 0;
  steps.forEach((s, i) => {
    if (s.role === "user") start = i + 1;
  });
  const turn = steps.slice(start);
  const results = new Map(turn.filter((s) => s.role === "tool").map((s) => [s.call_id, s]));

  let where = null; // the last place it looked at or touched
  let ghosts = [];
  const touched = [];
  let pending = null; // the first call still waiting for its result
  for (const s of turn) {
    if (s.role !== "assistant") continue;
    for (const call of s.tool_calls ?? []) {
      where = coordsOf(call.arguments) ?? where;
      const result = results.get(call.id);
      if (!result) {
        pending ??= call;
        continue;
      }
      const places = result.data?.places;
      if (call.name === "search_places" && places?.length) {
        ghosts = places;
        where = coordsOf(call.arguments) ?? places[0];
      }
      if (WRITES.has(call.name) && !result.is_error) {
        const ref = result.data?.ref ?? call.arguments?.stop;
        if (typeof ref === "string") touched.push(ref);
      }
    }
  }
  const label = pending ? cursorLabel(pending) : "Thinking";
  return {
    cursor: where ? { ...where, label } : null,
    ghosts,
    touched: touched.slice(-3),
  };
}
