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
