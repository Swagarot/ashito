import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { api } from "../api.js";
import { ErrorMessage } from "../components/common.jsx";
import { useStore } from "../store/hooks.js";
import { refreshList, refreshTrip } from "../store/store.js";
import { aiActivity, aiProgress, changedTrip, chatItems, parseAnswer, plannedLastTurn } from "./chat.js";
import {
  setAiFollow,
  storedModel,
  storedSession,
  storedThink,
  storeModel,
  storeSession,
  storeThink,
  useAiFollow,
  useAiModels,
} from "./session.js";

// The AI chat. Two places use it:
// - the trips page (no tripId): plan a new trip from scratch. As soon as the
//   AI has created the trip, the conversation moves to that trip's page (same
//   session) so you watch it being filled in on the map;
// - the side panel of a trip's page (tripId): change that trip. It reports
//   what the AI is doing (onActivity) for the map's ghost indicators.
// The AI works on the server in the background (backend ai/agent.py); this
// polls the session for new steps while it's running, and reloads the trip
// (or the trip list) whenever a step changed something, so you watch it happen.

const POLL_MS = 1500;

const NEW_TRIP_EXAMPLES = [
  "A long weekend in Lisbon in May: food, viewpoints, easy pace",
  "5 days in Kyoto in April with temples, gardens and good ramen",
];
const NO_DAYS = []; // a stable empty list

const TRIP_EXAMPLES = [
  "Plan the empty days with a relaxed pace",
  "Add a good lunch spot near each day's stops",
  "Check the weather and move outdoor stops off rainy days",
];

// onPlanned: called when a request that added days, stops or stays finishes
// (the trip page opens the itinerary). onShowPlan: the hint's button.
export default function AiChat({ tripId = null, onClose = null, onActivity = null, onPlanned = null, onShowPlan = null }) {
  const [session, setSession] = useState(null); // the session, without its steps
  const [steps, setSteps] = useState([]);
  const [text, setText] = useState("");
  const [error, setError] = useState(null);
  const follow = useAiFollow();
  // The model: the chat's own once it exists, else the one picked last on
  // this device (if the server still offers it), else the server's default.
  const offered = useAiModels();
  const [picked, setPicked] = useState(storedModel);
  const modelNames = offered?.models.map((m) => m.name) ?? [];
  const model = session?.model ?? (modelNames.includes(picked) ? picked : (offered?.default ?? null));
  // Thinking (models that reason before each step): the chat's own setting,
  // else this device's last choice, else the server's default.
  const [pickedThink, setPickedThink] = useState(storedThink);
  const think = session?.think ?? pickedThink ?? offered?.think ?? true;
  const canThink = Boolean(offered?.models.find((m) => m.name === model)?.thinking);
  const [sending, setSending] = useState(false);
  const lastSeq = useRef(0);
  const loading = useRef(false);
  const logRef = useRef(null);
  const navigate = useNavigate();
  // The AI's planning notes for this trip (only the AI writes them, so the
  // server's copy is the whole story).
  const { baseTrips } = useStore();
  const notes = tripId ? baseTrips[tripId]?.ai_notes : null;
  // Where the trip is: the map's AI cursor starts there.
  const dest = tripId ? baseTrips[tripId] : null;
  const homeLat = dest?.dest_lat ?? null;
  const homeLng = dest?.dest_lng ?? null;
  const refresh = useCallback(() => (tripId ? refreshTrip(tripId) : refreshList()), [tripId]);
  // Progress while the AI works (chat.js aiProgress): the days with stops
  // now, and how many there were when it started on the request.
  const tripDays = dest?.days ?? NO_DAYS;
  const filled = tripDays.filter((d) => d.stops?.length > 0).length;
  const filledRef = useRef(filled);
  useEffect(() => {
    filledRef.current = filled;
  }, [filled]);
  const [filledAtStart, setFilledAtStart] = useState(null);
  const [now, setNow] = useState(() => Date.now());

  // Fetch the session's new steps (all of them when `reset`).
  const load = useCallback(async (id, reset = false) => {
    if (loading.current && !reset) return; // the previous poll is still out
    loading.current = true;
    try {
      const data = await api(`/ai/sessions/${id}?after=${reset ? 0 : lastSeq.current}`);
      const { steps: fresh, ...rest } = data;
      if (reset) lastSeq.current = 0;
      for (const s of fresh) lastSeq.current = Math.max(lastSeq.current, s.seq);
      setSteps((prev) => (reset ? fresh : [...prev, ...fresh]));
      setSession(rest);
      // First sight of a running turn: remember where the trip stood.
      setFilledAtStart((was) => (rest.status === "running" ? (was ?? filledRef.current) : null));
      if (changedTrip(fresh)) refresh();
    } finally {
      loading.current = false;
    }
  }, [refresh]);

  // Pick up the chat from before a reload.
  useEffect(() => {
    const id = storedSession(tripId);
    if (!id) return;
    load(id, true).catch((e) => {
      if (e.status === 404) storeSession(tripId, null); // gone (another account, or deleted)
      else setError(e);
    });
  }, [load, tripId]);

  // Poll while the AI works.
  const running = session?.status === "running";
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => load(session.id).catch(setError), POLL_MS);
    return () => clearInterval(timer);
  }, [running, session?.id, load]);

  // A request that planned something just finished: say where to look.
  const wasRunning = useRef(false);
  useEffect(() => {
    if (wasRunning.current && !running && plannedLastTurn(steps)) onPlanned?.();
    wasRunning.current = running;
  }, [running, steps, onPlanned]);

  // The clock under the chat ticks while it works.
  useEffect(() => {
    if (!running) return;
    const tick = () => setNow(Date.now());
    tick();
    const timer = setInterval(tick, 1000);
    return () => clearInterval(timer);
  }, [running]);

  // Keep the newest message in view.
  useEffect(() => {
    if (logRef.current) logRef.current.scrollTop = logRef.current.scrollHeight;
  }, [steps, session?.status]);

  // The AI created the trip: carry on on its page, in the same conversation.
  const createdTrip = !tripId ? session?.trip_id : null;
  useEffect(() => {
    if (!createdTrip) return;
    storeSession(createdTrip, session.id);
    storeSession(null, null);
    navigate(`/trips/${createdTrip}`, { state: { aiChat: true } });
  }, [createdTrip, session?.id, navigate]);

  // Tell the map what the AI is doing (nothing once it's done).
  useEffect(() => {
    const home = homeLat != null ? { lat: homeLat, lng: homeLng } : null;
    onActivity?.(aiActivity(steps, running, home));
  }, [steps, running, onActivity, homeLat, homeLng]);
  useEffect(() => () => onActivity?.(aiActivity([], false)), [onActivity]);

  async function act(fn) {
    setError(null);
    setSending(true);
    try {
      await fn();
    } catch (e) {
      setError(e);
    } finally {
      setSending(false);
    }
  }

  const send = (message) =>
    act(async () => {
      let id = session?.id;
      if (!id) {
        const body = tripId ? { trip_id: tripId } : {};
        if (model && model !== offered?.default) body.model = model;
        if (canThink && think !== offered?.think) body.think = think;
        id = (await api("/ai/sessions", { method: "POST", body })).id;
        storeSession(tripId, id);
      }
      await api(`/ai/sessions/${id}/messages`, { method: "POST", body: { text: message } });
      setText("");
      await load(id, !session);
    });

  // Another model: for this chat from its next message on, and for new chats.
  function pickModel(name) {
    storeModel(name === offered?.default ? null : name);
    setPicked(name);
    if (!session) return;
    setSession((now) => now && { ...now, model: name });
    act(async () => {
      try {
        await api(`/ai/sessions/${session.id}`, { method: "PATCH", body: { model: name } });
      } finally {
        await load(session.id); // what the server has, also when it said no
      }
    });
  }

  function pickThink(value) {
    storeThink(value);
    setPickedThink(value);
    if (!session) return;
    setSession((now) => now && { ...now, think: value }); // shown at once; the server confirms below
    act(async () => {
      try {
        await api(`/ai/sessions/${session.id}`, { method: "PATCH", body: { think: value } });
      } finally {
        await load(session.id); // what the server has, also when it said no
      }
    });
  }

  const confirm = (approve) =>
    act(async () => {
      await api(`/ai/sessions/${session.id}/confirm`, { method: "POST", body: { approve } });
      await load(session.id);
    });

  const cancel = () =>
    act(async () => {
      await api(`/ai/sessions/${session.id}/cancel`, { method: "POST" });
    });

  const undo = () => {
    const n = session.undoable;
    if (!window.confirm(`Undo the ${n} change${n === 1 ? "" : "s"} the AI made in this chat?`)) return;
    act(async () => {
      await api(`/ai/sessions/${session.id}/undo`, { method: "POST" });
      await load(session.id);
      refresh();
    });
  };

  function newChat() {
    storeSession(tripId, null);
    setSession(null);
    setSteps([]);
    setError(null);
    lastSeq.current = 0;
  }

  function submit(e) {
    e.preventDefault();
    const message = text.trim();
    if (message && !running && !sending) send(message);
  }

  const items = chatItems(steps);
  const examples = tripId ? TRIP_EXAMPLES : NEW_TRIP_EXAMPLES;
  const title = tripId ? "Ask AI" : "Plan a trip with AI";
  const busy = running || sending;
  const asked = steps.findLast((s) => s.role === "user")?.created_at;
  const progress = running
    ? aiProgress({ startedAt: asked ? Date.parse(asked) : null, now, total: tripDays.length, filled, filledAtStart })
    : null;
  // A list to pick from only where there's a choice (Ollama with several models).
  const canPick = modelNames.length > 1 && modelNames.includes(model);

  return (
    <section className={tripId ? "ai-chat ai-embedded" : "card ai-chat"} aria-label={title}>
      <div className="ai-chat-head">
        <h2>{title}</h2>
        {session && !canPick && <span className="muted small ai-model">{session.model}</span>}
        <span className="ai-chat-actions">
          {tripId && (
            <label className="ai-follow" title="Move the map to what the AI is working on">
              <input type="checkbox" checked={follow} onChange={(e) => setAiFollow(e.target.checked)} />
              Follow on map
            </label>
          )}
          {session && !busy && (
            <button className="link" onClick={newChat}>
              New chat
            </button>
          )}
          {onClose && (
            <button className="link" onClick={onClose}>
              Close
            </button>
          )}
        </span>
      </div>

      {notes && (
        <details className="ai-notes">
          <summary>What the AI keeps in mind</summary>
          <div className="ai-notes-body">
            <Answer text={notes} />
          </div>
        </details>
      )}

      <div className="ai-log" ref={logRef} aria-live="polite">
        {items.length === 0 && (
          <div className="ai-intro">
            <p className="muted">
              {tripId
                ? "Ask for changes to this trip. The AI edits it directly while you watch, asks before deleting anything you added, and everything it does can be undone."
                : "Describe the trip you have in mind. The AI creates it and fills in the days while you watch; you can change or undo anything afterwards."}
            </p>
            <div className="ai-examples">
              {examples.map((example) => (
                <button key={example} type="button" className="ai-example" onClick={() => setText(example)}>
                  {example}
                </button>
              ))}
            </div>
          </div>
        )}
        {items.map((item) => (
          <ChatItem key={item.key} item={item} />
        ))}
        {running && (
          <div className="ai-working">
            <p role="status">
              {/* waiting: the server is busy with other people's chats (AI_MAX_JOBS at once). */}
              {session?.waiting ? "Waiting for another chat to finish" : "Working"}
              <span className="ai-dots" aria-hidden="true" />
            </p>
            {/* Outside the status line: a clock read out every second would be noise. */}
            <p className="ai-progress-text">
              {[progress.elapsed, progress.days && `${progress.days.done} of ${progress.days.total} days have stops`, progress.left]
                .filter(Boolean)
                .join(" · ")}
            </p>
            {progress.days && (
              <progress className="ai-progress" value={progress.days.done} max={progress.days.total} aria-label="Days with stops" />
            )}
          </div>
        )}
        {session?.status === "confirm" && (
          <div className="ai-confirm" role="alert">
            <p>{session.question}</p>
            <button className="primary" disabled={sending} onClick={() => confirm(true)}>
              Yes
            </button>
            <button disabled={sending} onClick={() => confirm(false)}>
              No
            </button>
          </div>
        )}
        {session?.status === "failed" && session.error && <p className="error">{session.error}</p>}
        {onShowPlan && !running && session?.status !== "confirm" && plannedLastTurn(steps) && (
          <p className="ai-plan-hint">
            The full plan is in your itinerary (☰ at the top).{" "}
            <button type="button" className="link" onClick={onShowPlan}>
              Show the itinerary
            </button>
          </p>
        )}
      </div>

      <form className="ai-compose" onSubmit={submit}>
        <textarea
          rows={2}
          value={text}
          maxLength={4000}
          placeholder={
            tripId ? "What should change?" : session ? "Ask for changes, or say what's next…" : "Where to, when, and what do you like?"
          }
          aria-label="Message to the AI"
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) submit(e);
          }}
        />
        <div className="ai-compose-row">
          {canPick && (
            <select
              className="ai-model-pick"
              value={model}
              disabled={busy || session?.status === "confirm"}
              aria-label="AI model"
              title="The AI model for this chat"
              onChange={(e) => pickModel(e.target.value)}
            >
              {offered.models.map((m) => (
                <option key={m.name} value={m.name}>
                  {m.name}
                </option>
              ))}
            </select>
          )}
          {canThink && (
            <label
              className="ai-follow ai-think"
              title="The model reasons before each step: better plans, but slower. Off is much quicker."
            >
              <input
                type="checkbox"
                checked={think}
                disabled={busy || session?.status === "confirm"}
                onChange={(e) => pickThink(e.target.checked)}
              />
              Think
            </label>
          )}
          {session?.undoable > 0 && !busy && (
            <button type="button" className="link" onClick={undo}>
              Undo AI changes
            </button>
          )}
          {running ? (
            <button type="button" onClick={cancel} disabled={session.cancel_requested}>
              Stop
            </button>
          ) : (
            <button type="submit" className="primary" disabled={!text.trim() || busy}>
              Send
            </button>
          )}
        </div>
      </form>
      <ErrorMessage error={error} />
    </section>
  );
}

function ChatItem({ item }) {
  switch (item.kind) {
    case "user":
      return <div className="ai-msg ai-user">{item.text}</div>;
    case "ai":
      return (
        <div className="ai-msg ai-answer">
          <Answer text={item.text} />
        </div>
      );
    case "activity":
      return (
        <p className={`ai-activity${item.done ? " done" : ""}`}>
          <span aria-hidden="true">{item.done ? "✓" : "·"}</span> {item.text}
        </p>
      );
    default:
      return <p className="ai-notice">{item.text}</p>;
  }
}

// The model's answer as plain React elements (see parseAnswer: no HTML).
function Answer({ text }) {
  return parseAnswer(text).map((block, i) => {
    if (block.type === "ul" || block.type === "ol") {
      const List = block.type;
      return (
        <List key={i}>
          {block.items.map((spans, j) => (
            <li key={j}>
              <Spans spans={spans} />
            </li>
          ))}
        </List>
      );
    }
    const Tag = block.type === "h" ? "h3" : "p";
    return (
      <Tag key={i}>
        <Spans spans={block.spans} />
      </Tag>
    );
  });
}

function Spans({ spans }) {
  return spans.map((s, i) => (s.bold ? <strong key={i}>{s.text}</strong> : <span key={i}>{s.text}</span>));
}
