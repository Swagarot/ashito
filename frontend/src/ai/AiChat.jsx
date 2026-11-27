import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";
import { ErrorMessage } from "../components/common.jsx";
import { useTripList } from "../store/hooks.js";
import { refreshList } from "../store/store.js";
import { changedTrip, chatItems, parseAnswer } from "./chat.js";
import { storedSession, storeSession } from "./session.js";

// The AI chat for planning a new trip from scratch (on the trips page).
// The AI works on the server in the background (backend ai/agent.py); this
// polls the session for new steps while it's running, and refreshes the trip
// list whenever a step changed a trip, so the new trip's card fills in live.

const POLL_MS = 1500;

const EXAMPLES = [
  "A long weekend in Lisbon in May: food, viewpoints, easy pace",
  "5 days in Kyoto in April with temples, gardens and good ramen",
];

export default function AiChat({ onClose }) {
  const [session, setSession] = useState(null); // the session, without its steps
  const [steps, setSteps] = useState([]);
  const [text, setText] = useState("");
  const [error, setError] = useState(null);
  const [sending, setSending] = useState(false);
  const lastSeq = useRef(0);
  const loading = useRef(false);
  const logRef = useRef(null);
  const trips = useTripList();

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
      if (changedTrip(fresh)) refreshList();
    } finally {
      loading.current = false;
    }
  }, []);

  // Pick up the chat from before a reload.
  useEffect(() => {
    const id = storedSession();
    if (!id) return;
    load(id, true).catch((e) => {
      if (e.status === 404) storeSession(null); // gone (another account, or deleted)
      else setError(e);
    });
  }, [load]);

  // Poll while the AI works.
  const running = session?.status === "running";
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => load(session.id).catch(setError), POLL_MS);
    return () => clearInterval(timer);
  }, [running, session?.id, load]);

  // Keep the newest message in view.
  useEffect(() => {
    const log = logRef.current;
    if (log) log.scrollTop = log.scrollHeight;
  }, [steps, session?.status]);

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
        id = (await api("/ai/sessions", { method: "POST", body: {} })).id;
        storeSession(id);
      }
      await api(`/ai/sessions/${id}/messages`, { method: "POST", body: { text: message } });
      setText("");
      await load(id, !session);
    });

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
      refreshList();
    });
  };

  function newChat() {
    storeSession(null);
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
  const tripExists = session?.trip_id && trips?.some((t) => t.id === session.trip_id);
  const busy = running || sending;

  return (
    <section className="card ai-chat" aria-label="Plan a trip with AI">
      <div className="ai-chat-head">
        <h2>Plan a trip with AI</h2>
        {session && <span className="muted small ai-model">{session.model}</span>}
        <span className="ai-chat-actions">
          {session && !busy && (
            <button className="link" onClick={newChat}>
              New chat
            </button>
          )}
          <button className="link" onClick={onClose}>
            Close
          </button>
        </span>
      </div>

      <div className="ai-log" ref={logRef} aria-live="polite">
        {items.length === 0 && (
          <div className="ai-intro">
            <p className="muted">
              Describe the trip you have in mind. The AI creates it and fills in the days while you watch; you can
              change or undo anything afterwards.
            </p>
            <div className="ai-examples">
              {EXAMPLES.map((example) => (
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
          <p className="ai-working" role="status">
            Working<span className="ai-dots" aria-hidden="true" />
          </p>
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
      </div>

      {tripExists && (
        <Link className="ai-open" to={`/trips/${session.trip_id}`}>
          Open the trip →
        </Link>
      )}

      <form className="ai-compose" onSubmit={submit}>
        <textarea
          rows={2}
          value={text}
          maxLength={4000}
          placeholder={session ? "Ask for changes, or say what's next…" : "Where to, when, and what do you like?"}
          aria-label="Message to the AI"
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) submit(e);
          }}
        />
        <div className="ai-compose-row">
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
