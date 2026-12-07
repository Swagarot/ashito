"""The chat's endpoints. A session belongs to the user who started it; nobody
else (not even other people on the trip) can read or drive it.

  POST /ai/sessions                  {trip_id?, model?, think?}  start one (no trip_id: it may create a trip)
  PATCH /ai/sessions/<id>            {model?, think?}  go on with another model, or thinking on/off
  GET  /ai/sessions?trip_id=...                  your sessions for a trip, newest first
  GET  /ai/sessions/<id>?after=<seq>             the session and its steps after seq (poll this)
  POST /ai/sessions/<id>/messages    {text}      say something; the AI works in the background
  POST /ai/sessions/<id>/confirm     {approve}   answer the question it's waiting on
  POST /ai/sessions/<id>/cancel                  stop after the current step
  POST /ai/sessions/<id>/undo                    put back everything it changed
"""
import json

from flask import abort, jsonify, request
from flask_jwt_extended import jwt_required
from sqlalchemy import func, select

from ..access import EDITOR, require
from ..auth import current_user_id
from ..extensions import db, limiter
from ..models import AiChange, AiSession, AiStep, iso
from ..trips import find_trip
from ..validation import Bool, Text, json_body, load, parse_uuid
from . import agent, bp, default_think, get_provider, model_allowed
from .tools import undo as undo_changes


def own_session(session_id):
    session = db.session.scalar(
        select(AiSession).where(AiSession.id == session_id, AiSession.user_id == current_user_id())
    )
    if session is None:
        abort(404)
    if session.status == "running" and not agent.is_alive(session.id) and not _inline():
        # The job died with the process (a restart). Its steps are saved.
        agent.repair(session)
        agent.finish(session, "failed", error="Interrupted (the server restarted). Send a message to go on.")
    return session


def _inline():
    from flask import current_app
    return current_app.config.get("AI_RUN_INLINE")


def check_trip_access(session):
    """Changing a trip through the AI needs the same role as changing it by hand."""
    if session.trip_id is not None:
        trip = find_trip(session.trip_id)
        if trip is None:
            abort(404)
        require(trip, EDITOR)


def session_dict(session):
    last = db.session.scalar(select(func.max(AiStep.seq)).where(AiStep.session_id == session.id)) or 0
    undoable = db.session.scalar(
        select(func.count()).select_from(AiChange)
        .where(AiChange.session_id == session.id, AiChange.undone.is_(False))
    )
    first = db.session.scalar(
        select(AiStep.summary).where(AiStep.session_id == session.id, AiStep.role == "user").order_by(AiStep.seq)
    )
    return {
        "id": str(session.id),
        "trip_id": str(session.trip_id) if session.trip_id else None,
        "status": session.status,
        "cancel_requested": session.cancel_requested,
        # In line behind other chats: the server works on AI_MAX_JOBS at once.
        "waiting": session.status == "running" and agent.is_waiting(session.id),
        "error": session.error,
        "question": (session.pending or {}).get("question") if session.status == "confirm" else None,
        "provider": session.provider,
        "model": session.model,
        "think": default_think() if session.think is None else session.think,
        "title": first,
        "last_seq": last,
        "undoable": undoable,
        "created_at": iso(session.created_at),
        "updated_at": iso(session.updated_at),
    }


def step_dict(step):
    m = step.message or {}
    out = {"seq": step.seq, "role": step.role, "summary": step.summary, "changed": step.changed,
           "created_at": iso(step.created_at)}
    if step.role == "user":
        out["text"] = step.summary  # the user's own words, without the trip state
    elif step.role == "assistant":
        out["text"] = m.get("content", "")
        out["tool_calls"] = [{"id": c["id"], "name": c["name"], "arguments": c["arguments"]}
                             for c in m.get("tool_calls", [])]
    elif step.role == "tool":
        out["tool"] = m.get("name")
        out["call_id"] = m.get("tool_call_id")
        out["is_error"] = m.get("is_error", False)
        out["data"] = None if out["is_error"] else map_data(m.get("content", ""))
    return out


def map_data(content):
    """What the map shows of a tool's result while the AI works: the places a
    search found (ghost pins) and the ref of a row it wrote (a glow)."""
    if not content.startswith("{"):
        return None
    try:
        result = json.loads(content)
    except ValueError:
        return None
    data = {}
    if isinstance(result.get("results"), list):
        data["places"] = [{k: r.get(k) for k in ("name", "lat", "lng")} for r in result["results"]
                          if isinstance(r, dict) and r.get("lat") is not None]
    if isinstance(result.get("ref"), str):
        data["ref"] = result["ref"]
    if isinstance(result.get("refs"), list):  # add_stops: several rows at once
        data["refs"] = [r for r in result["refs"] if isinstance(r, str)]
    return data or None


def provider_or_503():
    provider = get_provider()
    if provider is None:
        abort(503, "AI isn't set up on this server.")
    return provider


def chosen_model(name):
    """The model a chat asked for, checked against what this server offers."""
    if name is None:
        return None
    if not isinstance(name, str) or not model_allowed(name):
        abort(400, "That model isn't available on this server.")
    return name


def chosen_think(value):
    if value is not None and not isinstance(value, bool):
        abort(400, "think must be true or false")
    return value


@bp.post("/sessions")
@jwt_required()
@limiter.limit("30 per hour")
def create_session():
    provider = provider_or_503()
    body = json_body() if request.data else {}
    trip_id = None
    if body.get("trip_id") is not None:
        trip = find_trip(parse_uuid("trip_id", body["trip_id"]))
        if trip is None:
            abort(404)
        require(trip, EDITOR)
        trip_id = trip.id
    session = AiSession(user_id=current_user_id(), trip_id=trip_id, status="idle",
                        provider=provider.name, model=chosen_model(body.get("model")) or provider.model,
                        think=chosen_think(body.get("think")))
    db.session.add(session)
    db.session.commit()
    return jsonify(session_dict(session)), 201


@bp.get("/sessions")
@jwt_required()
def list_sessions():
    query = select(AiSession).where(AiSession.user_id == current_user_id())
    if request.args.get("trip_id"):
        query = query.where(AiSession.trip_id == parse_uuid("trip_id", request.args["trip_id"]))
    sessions = db.session.scalars(query.order_by(AiSession.created_at.desc()).limit(20))
    return jsonify([session_dict(s) for s in sessions])


@bp.get("/sessions/<uuid:session_id>")
@jwt_required()
def get_session(session_id):
    session = own_session(session_id)
    after = request.args.get("after", "0")
    after = int(after) if after.isdigit() else 0
    steps = db.session.scalars(
        select(AiStep).where(AiStep.session_id == session.id, AiStep.seq > after).order_by(AiStep.seq)
    )
    return jsonify({**session_dict(session), "steps": [step_dict(s) for s in steps]})


@bp.patch("/sessions/<uuid:session_id>")
@jwt_required()
def change_session(session_id):
    provider_or_503()
    session = own_session(session_id)
    if session.status == "running":
        abort(409, "Wait for the AI to finish (or stop it) before changing the model.")
    body = json_body()
    model, think = chosen_model(body.get("model")), chosen_think(body.get("think"))
    if model is None and think is None:
        abort(400, "model or think is required")
    if think is not None:
        session.think = think
    if model is not None and model != session.model:
        session.model = model
        agent.add_step(session, "notice", summary=f"Switched to {model}.")
    db.session.commit()
    return jsonify(session_dict(session))


MESSAGE = {"text": Text(4000, required=True)}


@bp.post("/sessions/<uuid:session_id>/messages")
@jwt_required()
@limiter.limit("30 per minute")
def send_message(session_id):
    provider_or_503()
    session = own_session(session_id)
    if session.status == "running":
        abort(409, "The AI is still working on the last message.")
    check_trip_access(session)
    text = load(MESSAGE)["text"]
    agent.repair(session)  # e.g. a confirmation answered by writing something else
    agent.add_step(session, "user", agent.user_message(session, text), summary=text)
    session.status, session.error, session.cancel_requested = "running", None, False
    db.session.commit()
    agent.start(session)
    return jsonify(session_dict(db.session.get(AiSession, session.id))), 202


@bp.post("/sessions/<uuid:session_id>/confirm")
@jwt_required()
def confirm(session_id):
    provider_or_503()
    session = own_session(session_id)
    if session.status != "confirm":
        abort(409, "There's nothing waiting for an answer.")
    check_trip_access(session)
    approve = load({"approve": Bool(nullable=False)})
    if "approve" not in approve:
        abort(400, "approve is required (true or false)")
    session.status = "running"
    db.session.commit()
    agent.start(session, approve=approve["approve"])
    return jsonify(session_dict(db.session.get(AiSession, session.id))), 202


@bp.post("/sessions/<uuid:session_id>/cancel")
@jwt_required()
def cancel(session_id):
    session = own_session(session_id)
    if session.status == "running":
        session.cancel_requested = True
        db.session.commit()
    return jsonify(session_dict(session)), 202


@bp.post("/sessions/<uuid:session_id>/undo")
@jwt_required()
def undo(session_id):
    session = own_session(session_id)
    if session.status == "running":
        abort(409, "Wait for the AI to finish (or stop it) before undoing.")
    check_trip_access(session)
    restored, kept = undo_changes(session)
    if restored or kept:
        note = f"Undid the AI's changes ({restored})."
        if kept:
            note += f" Kept {kept} that someone changed afterwards."
        agent.add_step(session, "notice", summary=note)
    return jsonify({**session_dict(session), "restored": restored, "kept": kept})
