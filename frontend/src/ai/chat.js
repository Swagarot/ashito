import { distanceKm } from "../geo.js";
import { t } from "../i18n.js";

// Pure helpers for the AI chat (AiChat.jsx): turning the session's saved
// steps into what the chat shows, and a tiny Markdown subset for the AI's
// answers. No HTML is ever built from the model's text: everything becomes
// plain strings that React renders escaped.

// Read-only lookups have no result summary; describe the call itself.
function lookupLabel(call) {
  const a = call.arguments ?? {};
  switch (call.name) {
    case "search_places":
      return t("Searched “{query}”", { query: a.query ?? t("places") });
    case "get_weather":
      return t("Checked the weather");
    case "get_trip":
      return t("Looked at the trip");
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
    // The app's automatic messages to the model (agent.py: a nudge when it
    // repeats itself, the plan check when days are left empty).
    else if (s.role === "check") items.push({ key: s.seq, kind: "activity", text: s.summary ?? "", done: false });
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

const WRITES = new Set([
  "add_stop", "add_stops", "update_stop", "add_idea", "add_day", "update_day", "delete_item", "add_stay", "update_stay",
]);

function cursorLabel(call) {
  const a = call.arguments ?? {};
  switch (call.name) {
    case "search_places":
      return t("Searching “{query}”", { query: a.query ?? t("places") });
    case "get_weather":
      return t("Checking the weather");
    case "get_trip":
      return t("Looking at the trip");
    case "add_stop":
      return a.name ? t("Adding {name}", { name: a.name }) : t("Adding a stop");
    case "add_stops":
      return a.stops?.length
        ? t("Adding {n} stops to day {day}", { n: a.stops.length, day: a.day ?? "" })
        : t("Adding stops to day {day}", { day: a.day ?? "" });
    case "add_idea":
      return a.name ? t("Saving {name}", { name: a.name }) : t("Saving an idea");
    case "update_stop":
      return a.name ? t("Updating {name}", { name: a.name }) : t("Updating a stop");
    case "create_trip":
      return t("Creating the trip");
    case "add_stay":
      return a.name ? t("Setting up a stay: {name}", { name: a.name }) : t("Setting up a stay");
    case "update_stay":
      return t("Changing a stay");
    case "delete_item":
      return t("Removing something");
    default:
      return t("Working");
  }
}

// A point in a call's arguments: lat/lng, or a new trip's destination.
function coordsOf(a) {
  if (a && typeof a.lat === "number" && typeof a.lng === "number") return { lat: a.lat, lng: a.lng };
  // add_stops: where its last stop is.
  if (a && Array.isArray(a.stops)) return coordsOf(a.stops.findLast((s) => coordsOf(s))) ?? null;
  if (a && typeof a.dest_lat === "number" && typeof a.dest_lng === "number") return { lat: a.dest_lat, lng: a.dest_lng };
  return null;
}

// Search results this far from where the AI works aren't shown: a search for
// "Jerusalem" also finds towns of that name in the US, and pins there would
// only confuse (and pull the map across the world).
const GHOST_KM = 50;
const MAX_STOPS_GLOWING = 8; // one add_stops call can write a whole day

const nearest = (places, to) =>
  to ? places.reduce((best, p) => (distanceKm(p, to) < distanceKm(best, to) ? p : best)) : places[0];

// Steps -> {cursor, ghosts, touched} for the map, only while the AI works:
//   cursor:  {lat, lng, label} where it's working now (the last place it
//            looked at or touched), with what it's doing;
//   ghosts:  the places its latest search found near there, as faint pins;
//   touched: refs (id prefixes) of rows it just wrote, to make them glow.
// `home`: where the trip is ({lat, lng}, its destination), if known.
export function aiActivity(steps, running, home = null) {
  const none = { cursor: null, ghosts: [], touched: [] };
  if (!running) return none;
  let start = 0;
  steps.forEach((s, i) => {
    if (s.role === "user") start = i + 1;
  });
  const turn = steps.slice(start);
  const results = new Map(turn.filter((s) => s.role === "tool").map((s) => [s.call_id, s]));

  let where = home; // the last place it looked at or touched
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
        // A search around a point is about that point; otherwise about the
        // result nearest to where the AI was working (the trip).
        where = coordsOf(call.arguments) ?? nearest(places, where);
        ghosts = places.filter((p) => distanceKm(p, where) <= GHOST_KM);
      }
      if (WRITES.has(call.name) && !result.is_error) {
        const ref = result.data?.ref ?? call.arguments?.stop;
        if (typeof ref === "string") touched.push(ref);
        for (const r of result.data?.refs ?? []) touched.push(r);
      }
    }
  }
  const label = pending ? cursorLabel(pending) : t("Thinking");
  return {
    cursor: where ? { ...where, label } : null,
    ghosts,
    touched: touched.slice(-MAX_STOPS_GLOWING),
  };
}

// How far along the AI is, for the line under the chat while it works.
// Nobody knows how many steps a model will take, so this only reports what
// can be seen: the time since the request, and, when the trip had empty days
// at that point, how many days have stops now. From the pace of the days it
// filled so far comes a rough guess for the rest.
//   startedAt / now: ms; total: the trip's days; filled: days with stops now;
//   filledAtStart: the same when the AI started on this request (null = unknown)
// -> { elapsed: "1:24", days: { done, total, part } | null, left: "about 3 min left" | "finishing up" | null }
export function aiProgress({ startedAt, now, total = 0, filled = 0, filledAtStart = null }) {
  const seconds = startedAt ? Math.max(0, Math.round((now - startedAt) / 1000)) : 0;
  const elapsed = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
  // A bar only for filling a trip: one with empty days when the request came.
  if (total < 2 || filledAtStart == null || filledAtStart >= total) return { elapsed, days: null, left: null };
  const done = Math.min(filled, total);
  const days = { done, total, part: done / total };
  const filledNow = done - filledAtStart;
  let left = null;
  if (done >= total) left = t("finishing up");
  else if (filledNow >= 1 && seconds >= 10) {
    const minutes = Math.max(1, Math.round(((seconds / filledNow) * (total - done)) / 60));
    left = t("about {n} min left", { n: minutes });
  }
  return { elapsed, days, left };
}

// Did the AI's last turn plan something (add days, stops or stays)? Then the
// chat points at the itinerary, and on wide screens the drawer opens.
const PLANNING = new Set(["add_day", "add_stop", "add_stops", "add_stay", "create_trip"]);
export function plannedLastTurn(steps) {
  const start = steps.findLastIndex((s) => s.role === "user");
  return steps.slice(start + 1).some((s) => s.role === "tool" && s.changed && PLANNING.has(s.tool));
}
