"""The agent loop, run as a background job.

A turn: the user's message (with the trip's current state attached) goes to
the model; the model answers or calls tools; tool results go back; repeat
until it answers, asks the user to confirm something, hits the step limit, or
is cancelled. Every message is saved as an AiStep as it happens, so the chat
can show progress by polling, and the history survives a restart.

Jobs run in a small thread pool inside the server process: gunicorn has one
worker with four threads, and a model turn can take minutes, far too long to
hold a request open. If the server restarts mid-turn, the session is marked
interrupted the next time someone looks at it (api.py); its saved steps stay.
"""
import dataclasses
import datetime as dt
import json
import logging
import re
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from flask import current_app
from sqlalchemy import func, select

from ..extensions import db
from ..models import AiSession, AiStep, Trip
from .base import REFUSAL, MAX_TOKENS, TOOL_CALLS, Message, ProviderError, ToolCall
from .tools import Context, NeedsConfirmation, overview, plan_gaps, run_tool, tools_for

log = logging.getLogger(__name__)

# Model calls per turn: a last resort only. A long trip can need many steps,
# so a turn is stopped by runaway() when the model loops, by the user's Stop,
# or at this many (AI_MAX_STEPS) to bound the cost on a paid API.
MAX_MODEL_CALLS = 80
REPEATS = 3          # the same call (same tool, same arguments) this often in one turn = a loop
REPEATS_READ = 5     # get_trip may legitimately be asked again after changes
ERRORS_IN_A_ROW = 6  # failed tool calls in a row = it's stuck
NUDGES = 2           # times a stuck model is told to move on (per user message) before the turn stops
# Ollama / OpenAI-compatible: tool results kept in full (older ones are shortened).
KEEP_FULL_RESULTS = 8
RETRY_DELAYS = (2, 8)  # seconds before retrying a retryable provider error

SYSTEM = """You are Ashito's trip-planning assistant. You plan the user's trip by changing it directly with your tools, and the user watches it update as you work. Today is {today}.

How to work:
- Planning a new trip: create it with create_trip as soon as you know where and roughly when, then fill it in; the user watches it appear on the map.
- Each user message comes with the trip as it is right now, between <trip> tags. Items have refs in [brackets]; days are numbered from 1.
- Before adding a place, look it up with search_places and use its lat, lng and osm_ref. Never make up coordinates.
- Make the changes yourself instead of describing them; take as many steps as the request needs.
- For a trip of more than a day, decide the bases first and add a stay for each (add_stay): a general area in each base city with check-in/check-out dates covering every night, which the user later swaps for their real hotel. Then plan each day around that day's base; travel days move between bases.
- Fill each day: a full day has 3 to 5 stops with times, covering the whole day. Something for the morning (breakfast or a cafe, or the first sight), a main activity and a place for lunch around midday, something for the afternoon, and dinner or something to do in the evening. One stop is not a day's plan. Only the arrival and departure days may be lighter. Keep a day's places near each other, in an order that makes sense on foot or by transit. If the user wants a relaxed or a packed trip, plan fewer or more.
- Fill a day with one add_stops call (all its stops in order) rather than one add_stop per place: search the places first, then add them together.
- Don't hold up the plan with questions. A rough time is enough ("second half of December" -> pick dates like Dec 16-29 of the coming December); when the user leaves something to you ("whatever fits", "you decide"), decide. Say in your reply what you assumed, so they can change it. Only ask first when you don't know where the trip goes at all.
- Deleting something the user made asks them first. That is normal; carry on with their answer.
- Keep your planning notes current with save_notes: the user's wishes, decisions, what's done and what's next. Earlier parts of a long conversation can be left out; the notes and the trip are what you'll still have, so update them whenever you learn something or finish part of the plan, and before your final reply.
- When you're done, reply in a few sentences: what you changed and anything worth checking. Reply in the user's language."""  # noqa: E501


def system_prompt():
    return SYSTEM.format(today=dt.date.today().isoformat())


# --- Steps ---------------------------------------------------------------------------

def add_step(session, role, message=None, summary=None, changed=False):
    seq = (db.session.scalar(select(func.max(AiStep.seq)).where(AiStep.session_id == session.id)) or 0) + 1
    step = AiStep(session_id=session.id, seq=seq, role=role, message=message.to_dict() if message else {},
                  summary=summary[:500] if summary else None, changed=changed)
    db.session.add(step)
    db.session.commit()
    return step


def history(session):
    steps = db.session.scalars(
        select(AiStep).where(AiStep.session_id == session.id, AiStep.role != "notice").order_by(AiStep.seq)
    )
    return [Message.from_dict(s.message) for s in steps]


def user_message(session, text):
    """The user's words with the trip's current state in front: the model
    sees what the trip looks like now, including the user's own edits."""
    trip = db.session.get(Trip, session.trip_id) if session.trip_id else None
    return Message.user(f"<trip>\n{overview(trip)}\n</trip>\n\n{text}")


def repair(session):
    """Every tool call must have a result before the next model call. Give
    the ones left without (an interrupted job, a confirmation the user
    skipped by writing something else) a result that says so."""
    answered, unanswered = set(), []
    for m in history(session):
        if m.role == "tool":
            answered.add(m.tool_call_id)
        elif m.role == "assistant":
            unanswered += m.tool_calls
    for call in unanswered:
        if call.id not in answered:
            add_step(session, "tool", Message.tool_result(call, "Not done: the user moved on before this ran."))
    session.pending = None


# --- Running jobs ----------------------------------------------------------------------

_executor = None
_executor_lock = threading.Lock()
_running = set()  # session ids with a live job in this process
_started = set()  # those of them a worker has picked up (the rest wait their turn)


def executor(app):
    global _executor
    with _executor_lock:
        if _executor is None:
            _executor = ThreadPoolExecutor(max_workers=app.config.get("AI_MAX_JOBS") or 2,
                                           thread_name_prefix="ai-job")
        return _executor


def is_alive(session_id):
    return session_id in _running


def is_waiting(session_id):
    """Submitted, but every AI worker (AI_MAX_JOBS) is busy with another chat."""
    return session_id in _running and session_id not in _started


def start(session, approve=None):
    """Run the session's turn in the background (or right here in tests).
    `approve`: the user's answer to a pending confirmation."""
    app = current_app._get_current_object()
    if app.config.get("AI_RUN_INLINE"):
        run(session.id, approve)
        return
    _running.add(session.id)

    def job():
        _started.add(session.id)
        with app.app_context():
            try:
                run(session.id, approve)
            finally:
                _running.discard(session.id)
                _started.discard(session.id)
                db.session.remove()
    executor(app).submit(job)


def run(session_id, approve=None):
    session = db.session.get(AiSession, session_id)
    try:
        turn(session, approve)
    except ProviderError as e:
        db.session.rollback()
        finish(session, "failed", error=str(e))
    except Exception:
        log.exception("AI session %s failed", session_id)
        db.session.rollback()
        finish(session, "failed", error="Something went wrong on the server. Try again.")


def finish(session, status, error=None, notice=None):
    session = db.session.get(AiSession, session.id)
    if notice:
        add_step(session, "notice", summary=notice)
    session.status, session.error, session.cancel_requested = status, error, False
    if status != "confirm":
        session.pending = None
    db.session.commit()


def cancelled(session):
    db.session.refresh(session)
    return session.cancel_requested


def chat(provider, session, tight=False, messages=None):
    """One model call. `tight`: the last one overflowed the context, so send
    much less history (the notes and the current trip carry the plan).
    `messages`: the history when the caller has just loaded it."""
    delays = list(RETRY_DELAYS)
    system, tools = system_prompt(), tools_for(session)
    if messages is None:
        messages = history(session)
    if provider.name != "anthropic":
        # Local models have small contexts. (Anthropic's history must go back
        # unchanged: its thinking blocks are checked, and its context is 1M.)
        num_ctx = getattr(provider, "num_ctx", None) or current_app.config.get("AI_NUM_CTX")
        fixed = len(system) + len(json.dumps([dataclasses.asdict(t) for t in tools]))
        messages = fit(shorten(messages), context_chars(num_ctx, fixed, tight), fresh_state(session))
    while True:
        try:
            return provider.chat(system, messages, tools)
        except ProviderError as e:
            if not e.retryable or not delays:
                raise
            time.sleep(delays.pop(0))


def current_turn(messages):
    start = max((i + 1 for i, m in enumerate(messages) if m.role == "user"), default=0)
    return messages[start:]


def runaway(messages):
    """Why the model looks stuck since the last user (or check) message, as
    (notice for the chat, note for the model), or None."""
    turn = current_turn(messages)
    calls = Counter(
        (c.name, json.dumps(c.arguments, sort_keys=True))
        for m in turn if m.role == "assistant" for c in m.tool_calls
    )
    for (name, _), count in calls.items():
        if count >= (REPEATS_READ if name == "get_trip" else REPEATS):
            return ("Stopped: the AI kept repeating the same step. Try rephrasing, or say “continue”.",
                    f"You called {name} with the same arguments {count} times; the result won't change. "
                    "Use what you already have (or try different arguments once), then go on with the next "
                    "part of the plan.")
    errors = 0
    for m in reversed(turn):
        if m.role != "tool":
            continue
        if not m.is_error:
            break
        errors += 1
    if errors >= ERRORS_IN_A_ROW:
        return ("Stopped: too many steps failed in a row. Try rephrasing, or say “continue”.",
                f"Your last {errors} tool calls failed. Read their errors, fix the arguments or skip that item, "
                "and go on with the rest of the plan.")
    return None


# --- Checks: automatic messages that keep the model going ---------------------------------
#
# Saved as steps with role "check": to the model they're user messages (with
# the current trip attached), in the chat a short line. Without them a stuck
# local model stops the turn, and one that only described part of its plan
# would leave days empty while saying they're done.

CHECK_INTRO = "(Automatic message from the app, not from the user.)"


def since_user(session):
    """This turn's steps: everything after the user's last message."""
    mine = AiStep.session_id == session.id
    last = db.session.scalar(select(func.max(AiStep.seq)).where(mine, AiStep.role == "user")) or 0
    return db.session.scalars(select(AiStep).where(mine, AiStep.seq > last).order_by(AiStep.seq)).all()


def last_request(session):
    return db.session.scalar(select(AiStep.summary).where(AiStep.session_id == session.id, AiStep.role == "user")
                             .order_by(AiStep.seq.desc()).limit(1)) or ""


def add_check(session, text, summary):
    # The user's request goes along: with a small context, the check may be
    # all that's left of this turn.
    asked = last_request(session)
    request = f'\nThe user asked: "{asked[:300]}"' if asked else ""
    add_step(session, "check", user_message(session, f"{CHECK_INTRO}{request}\n{text}"), summary=summary)


def nudge(session, note):
    """The model is stuck: tell it to move on, at most NUDGES times a turn.
    False = it's had its chances; stop the turn."""
    if sum(s.role == "check" and s.summary.startswith("Nudged") for s in since_user(session)) >= NUDGES:
        return False
    add_check(session, note, "Nudged the AI to move on")
    return True


def check_plan(session):
    """The model says it's done: if it changed the trip this turn and days or
    nights are still empty, show it what's missing, once per turn. True =
    the model gets another go."""
    if not current_app.config.get("AI_PLAN_CHECK", True):  # off in most tests (scripted replies)
        return False
    steps = since_user(session)
    if not any(s.role == "tool" and s.changed for s in steps):
        return False
    if any(s.role == "check" and s.summary.startswith("Checked") for s in steps):
        return False
    gaps = plan_gaps(db.session.get(Trip, session.trip_id) if session.trip_id else None)
    if not gaps:
        return False
    add_check(session, "Before you finish: the trip (above) doesn't have everything yet:\n"
              + "\n".join(f"- {g}" for g in gaps)
              + "\nAdd what you meant to plan with your tools now, then reply again in a few sentences. "
                "If something is empty on purpose (the user asked about other days only, a free day), "
                "leave it and say so.",
              "Checked the plan: " + "; ".join(gaps))
    return True


TRIP_BLOCK = re.compile(r"<trip>.*?</trip>", re.S)


def shorten(messages, keep=KEEP_FULL_RESULTS):
    """The history with old bulk cut down, so a long conversation fits a small
    context: tool results before the last `keep` become a short note (a
    search keeps the names it found), and only the newest user message keeps
    the full trip state (each one carries the whole trip)."""
    tools = [i for i, m in enumerate(messages) if m.role == "tool"]
    old = set(tools[:-keep]) if keep else set(tools)
    last_user = max((i for i, m in enumerate(messages) if m.role == "user"), default=-1)
    out = []
    for i, m in enumerate(messages):
        if i in old and len(m.content) > 300:
            m = dataclasses.replace(m, content=summary_of(m.content))
        elif m.role == "user" and i != last_user and "<trip>" in m.content:
            m = dataclasses.replace(m, content=TRIP_BLOCK.sub("<trip>(the trip as it was then; see the newest)</trip>",
                                                              m.content))
        out.append(m)
    return out


def overflowed(reply):
    return reply.stop == MAX_TOKENS and reply.usage.get("near_context_limit") and not reply.message.tool_calls


MIN_CONTEXT_CHARS = 3000
CHARS_PER_TOKEN = 3


def context_chars(num_ctx, fixed_chars=0, tight=False):
    """Characters of history to send. In Ollama the context holds everything:
    the system prompt and tool list (`fixed_chars`), the history, AND the
    model's thinking and answer, which can run to thousands of tokens. So
    the prompt gets half of it (a quarter after an overflow), ~3 characters
    a token."""
    share = 0.25 if tight else 0.5
    return max(int((num_ctx or 16384) * share * CHARS_PER_TOKEN) - fixed_chars, MIN_CONTEXT_CHARS)


def fresh_state(session):
    trip = db.session.get(Trip, session.trip_id) if session.trip_id else None
    return f"<trip>\n{overview(trip)}\n</trip>"


LEFT_OUT = ("(Earlier parts of this conversation were left out to fit your memory. The trip and your planning "
            "notes below are up to date: carry on from them.)\n")


def fit(messages, max_chars, state):
    """The history, cut to `max_chars` when it's longer: the newest user
    message, with the trip's CURRENT state and notes in place of the one it
    was sent with, plus as many of this turn's latest steps as fit. Cut only
    before an assistant message, so every tool result keeps its call."""
    size = lambda ms: sum(len(m.content) + 200 * len(m.tool_calls) for m in ms)  # noqa: E731
    if size(messages) <= max_chars:
        return messages
    last_user = max((i for i, m in enumerate(messages) if m.role == "user"), default=None)
    if last_user is None:
        return messages
    head = messages[last_user]
    head = dataclasses.replace(head, content=LEFT_OUT + TRIP_BLOCK.sub(lambda _: state, head.content, count=1))
    rest = messages[last_user + 1:]
    starts = [i for i, m in enumerate(rest) if m.role == "assistant"] + [len(rest)]
    for cut in starts:
        if size([head] + rest[cut:]) <= max_chars:
            return [head] + rest[cut:]
    return [head]


def summary_of(content):
    try:
        found = json.loads(content).get("results")
    except (ValueError, AttributeError):
        found = None
    if isinstance(found, list):
        names = ", ".join(str(r.get("name")) for r in found if isinstance(r, dict))
        return f"(older result, shortened) Found: {names}"
    return f"(older result, shortened) {content[:200]}…"


def turn(session, approve=None):
    from . import provider_for
    provider = provider_for(session)
    if provider is None:
        return finish(session, "failed", error="AI is turned off on the server.")
    if provider.model != session.model:
        session.model = provider.model  # its own is gone: say which one answers
        db.session.commit()

    if approve is not None:
        pending = session.pending or {}
        calls = [ToolCall(**c) for c in pending.get("calls", [])]
        session.pending = None
        if calls and not process(session, calls, approved=approve, question=pending.get("question")):
            return

    limit = current_app.config.get("AI_MAX_STEPS") or MAX_MODEL_CALLS
    for _ in range(limit):
        if cancelled(session):
            return finish(session, "idle", notice="Stopped.")
        # Loaded once per step (a long chat has hundreds of steps); again
        # only when a nudge was just added to it.
        messages = history(session)
        stuck = runaway(messages)
        if stuck:
            if not nudge(session, stuck[1]):
                return finish(session, "idle", notice=stuck[0])
            messages = None
        reply = chat(provider, session, messages=messages)
        if overflowed(reply):
            # The context filled up mid-answer (Ollama then just stops). Try
            # once more with far less history instead of giving up.
            reply = chat(provider, session, tight=True)
        add_step(session, "assistant", reply.message)
        if reply.stop == REFUSAL:
            return finish(session, "idle", notice="The model declined to answer that.")
        if reply.stop == MAX_TOKENS and not reply.message.tool_calls:
            note = "The answer was cut off (too long for the model's limit)."
            if reply.usage.get("near_context_limit"):
                note = "The conversation is too long for the model's context (AI_NUM_CTX). Start a new chat."
            return finish(session, "idle", notice=note)
        if reply.stop != TOOL_CALLS:
            if reply.usage.get("near_context_limit"):
                return finish(session, "idle", notice="The conversation is nearly too long for the model; "
                                                      "it may forget the start. Consider a new chat.")
            if check_plan(session):
                continue
            return finish(session, "idle")
        if not process(session, reply.message.tool_calls):
            return
    finish(session, "idle", notice=f"Paused after {limit} steps. Say “continue” to go on.")


def process(session, calls, approved=None, question=None):
    """Run tool calls in order and save their results. The first call may
    carry the user's answer to a confirmation. Returns False when it paused
    for a new confirmation."""
    for i, call in enumerate(calls):
        if i == 0 and approved is False:
            add_step(session, "tool", Message.tool_result(call, "The user said no, so this was not done. "
                                                                "Don't ask again; carry on without it."),
                     summary=f"You said no: {question}" if question else "You said no")
            continue
        ctx = Context(session, confirmed=(i == 0 and approved is True))
        try:
            text, summary, changed, is_error = run_tool(ctx, call)
        except NeedsConfirmation as q:
            session.pending = {"calls": [dataclasses.asdict(c) for c in calls[i:]], "question": q.question}
            finish(session, "confirm")
            return False
        except Exception:
            log.exception("AI tool %s failed", call.name)
            db.session.rollback()
            text, summary, changed, is_error = "Error: the tool failed on the server.", None, False, True
        add_step(session, "tool", Message.tool_result(call, text, is_error=is_error), summary=summary, changed=changed)
    return True
