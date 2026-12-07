"""The agent's tools: what the AI can look up and change.

Guardrails, all enforced here rather than trusted to the model:
- A session works on ONE trip (session.trip_id). Every lookup goes through
  that trip's own rows, so an id from another trip simply isn't found. A
  session started without a trip can create exactly one, then works on it.
- Nothing here touches sharing, members, invites, expenses or the account.
- The user's role is checked on every call (it can change mid-session): an
  editor can change the trip's contents, only the owner can rename it.
- Deleting something a person made needs the user's yes (NeedsConfirmation);
  the AI may delete what it made itself in this session.
- Every write records the row's state from before (AiChange), for undo, and
  goes through the ORM, so updated_at changes and other devices sync it.

Rows are named to the model by short refs: the first 8 hex digits of the id.
Days are named by number (1 = the first day), which local models get right
far more often than ids.
"""
import datetime as dt
import json
import math
import re
import uuid
from decimal import Decimal

from sqlalchemy import select

from .. import places, travelinfo
from ..access import EDITOR, OWNER, RANK, VIEWER, role_in
from ..extensions import db
from ..extras import KINDS, check_stay
from ..models import AiChange, ChecklistItem, Day, Lodging, SavedPlace, Stop, Trip, utcnow
from ..trips import DAY_FIELDS, STOP_FIELDS, TRIP_FIELDS, check_dates, next_position
from ..validation import ValidationError, load
from .base import Tool


class ToolError(Exception):
    """A problem the model should hear about and can fix (bad ref, bad value)."""


class NeedsConfirmation(Exception):
    """The call needs the user's yes first. `question` is shown to them."""

    def __init__(self, question):
        super().__init__(question)
        self.question = question


class Context:
    def __init__(self, session, confirmed=False):
        self.session = session
        self.user_id = session.user_id
        # The user already said yes to this call.
        self.confirmed = confirmed

    @property
    def trip(self):
        if self.session.trip_id is None:
            return None
        trip = db.session.get(Trip, self.session.trip_id)
        return trip if trip is not None and trip.deleted_at is None else None

    def require(self, need=EDITOR):
        trip = self.trip
        if trip is None:
            raise ToolError("There is no trip yet. Create one with create_trip first.")
        role = role_in(trip, self.user_id)
        if role is None:
            raise ToolError("The user no longer has access to this trip.")
        if RANK[role] < RANK[need]:
            raise ToolError("Only the trip's owner can do that." if need == OWNER
                            else "The user can only view this trip, not change it.")
        return trip


# --- Change log (undo) --------------------------------------------------------------

TABLES = {m.__tablename__: m for m in (Trip, Day, Stop, SavedPlace, ChecklistItem, Lodging)}
SKIP = {"id", "created_at", "updated_at"}


def to_json(value):
    if isinstance(value, (dt.date, dt.time, dt.datetime)):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, Decimal):
        return str(value)
    return value


def from_json(column, value):
    if value is None:
        return None
    kind = column.type.python_type
    if kind is dt.datetime:
        return dt.datetime.fromisoformat(value)
    if kind is dt.date:
        return dt.date.fromisoformat(value)
    if kind is dt.time:
        return dt.time.fromisoformat(value)
    if kind is uuid.UUID:
        return uuid.UUID(value)
    if kind is Decimal:
        return Decimal(value)
    return value


def snapshot(row):
    return {c.key: to_json(getattr(row, c.key)) for c in row.__table__.columns if c.key not in SKIP}


def restore(row, before):
    columns = {c.key: c for c in row.__table__.columns}
    for key, value in before.items():
        if key in columns:
            setattr(row, key, from_json(columns[key], value))


def same_time(a, b):
    """Equal instants, whether or not the database kept the timezone (SQLite doesn't)."""
    if a is None or b is None:
        return a is b
    norm = lambda t: t.replace(tzinfo=None) if t.tzinfo is None else t.astimezone(dt.timezone.utc).replace(tzinfo=None)  # noqa: E731,E501
    return norm(a) == norm(b)


class Changes:
    """Collects the rows one tool call writes, then logs them after the flush
    (when each row's new updated_at is known)."""

    def __init__(self, ctx):
        self.ctx, self.rows = ctx, []

    def before(self, row):
        """Call before changing an existing row."""
        if not any(r is row for r, _ in self.rows):
            self.rows.append((row, snapshot(row)))

    def created(self, row):
        row.ai_session_id = self.ctx.session.id
        db.session.add(row)
        self.rows.append((row, None))

    def commit(self):
        db.session.flush()
        for row, before in self.rows:
            db.session.add(AiChange(
                session_id=self.ctx.session.id, table=row.__tablename__, row_id=row.id,
                before=before, after_updated_at=row.updated_at,
            ))
        db.session.commit()


def undo(session):
    """Put back everything the session changed and hasn't undone yet. A row
    someone changed after the AI did is left as it is. Returns
    (restored, kept) counts."""
    changes = db.session.scalars(
        select(AiChange).where(AiChange.session_id == session.id, AiChange.undone.is_(False)).order_by(AiChange.id)
    ).all()
    rows = {}  # (table, row_id) -> [first change id, state before the first change, updated_at after the last]
    for c in changes:
        key = (c.table, c.row_id)
        if key not in rows:
            rows[key] = [c.id, c.before, c.after_updated_at]
        rows[key][2] = c.after_updated_at
    restored = kept = 0
    for (table, row_id), (_, before, after) in sorted(rows.items(), key=lambda kv: -kv[1][0]):
        row = db.session.get(TABLES[table], row_id)
        if row is None:
            continue
        if not same_time(row.updated_at, after):
            kept += 1
            continue
        if before is None:
            row.deleted_at = utcnow()
        else:
            restore(row, before)
        restored += 1
    for c in changes:
        c.undone = True
    db.session.commit()
    return restored, kept


# --- Reading the trip ------------------------------------------------------------------

def ref(row):
    return str(row.id)[:8]


def live(rows):
    return [r for r in rows if r.deleted_at is None]


def live_days(trip):
    return live(sorted(trip.days, key=lambda d: d.position))


def live_stops(day):
    return live(sorted(day.stops, key=lambda s: s.position))


def find_ref(ctx, value, kinds):
    """The row of this trip whose id starts with `value`, among `kinds`
    ("stop", "day", "idea", "checklist", "lodging")."""
    trip = ctx.require()
    value = str(value or "").strip().lower()
    if len(value) < 4:
        raise ToolError("Give the item's ref, the 8 characters shown in [brackets] by get_trip.")
    pools = {
        "day": lambda: live_days(trip),
        "stop": lambda: [s for d in live_days(trip) for s in live_stops(d)],
        "idea": lambda: live(trip.ideas),
        "checklist": lambda: live(trip.checklist),
        "lodging": lambda: live(trip.lodgings),
    }
    matches = [(kind, row) for kind in kinds for row in pools[kind]() if str(row.id).startswith(value)]
    if not matches:
        raise ToolError(f"Nothing in this trip has the ref {value!r}. Call get_trip to see the current refs.")
    if len(matches) > 1:
        raise ToolError(f"The ref {value!r} matches several items; use all 8 characters.")
    return matches[0]


def day_by_number(ctx, number):
    trip = ctx.require()
    days = live_days(trip)
    if not isinstance(number, int) or isinstance(number, bool) or not 1 <= number <= len(days):
        if not days:
            raise ToolError("The trip has no days yet. Add one with add_day.")
        raise ToolError(f"day must be a day number from 1 to {len(days)}.")
    return days[number - 1]


def coords(row):
    return f" @{row.lat:.4f},{row.lng:.4f}" if row.lat is not None and row.lng is not None else ""


def overview(trip):
    """The trip as compact text: what the model sees with every user message
    and from get_trip. Compact on purpose: local models have little context."""
    if trip is None:
        return "There is no trip yet. Ask what the user has in mind, then create one with create_trip."
    dates = f" {trip.start_date or '?'} to {trip.end_date or '?'}" if (trip.start_date or trip.end_date) else ""
    dest = f", destination {trip.destination}{coords_of(trip.dest_lat, trip.dest_lng)}" if trip.destination else ""
    lines = [f'Trip "{trip.name}"{dates}{dest}']
    if trip.notes:
        lines.append(f"Notes: {short(trip.notes)}")
    days = live_days(trip)
    if not days:
        lines.append("No days yet.")
    for n, day in enumerate(days, 1):
        bits = [f"Day {n} [{ref(day)}]", str(day.date or "")]
        if day.title:
            bits.append(f'"{day.title}"')
        if day.travel_mode:
            bits.append(f"({day.travel_mode})")
        lines.append(" ".join(b for b in bits if b))
        if day.notes:
            lines.append(f"  notes: {short(day.notes)}")
        for i, s in enumerate(live_stops(day), 1):
            time = f" {s.time.strftime('%H:%M')}" if s.time else ""
            cat = f" ({s.category})" if s.category else ""
            note = f" - {short(s.notes, 80)}" if s.notes else ""
            lines.append(f"  {i}. [{ref(s)}]{time} {s.name}{cat}{coords(s)}{note}")
    for label, rows, fmt in (
        ("Ideas (not on a day)", live(trip.ideas), lambda r: f"{r.name}{coords(r)}"),
        ("Checklist", live(trip.checklist), lambda r: f"{'[x]' if r.done else '[ ]'} {r.text}"),
        ("Stays (where the user sleeps)", live(trip.lodgings),
         lambda r: f"{r.name}{coords(r)} {r.check_in or '?'} to {r.check_out or '?'}"),
    ):
        if rows:
            lines.append(f"{label}:")
            lines += [f"  [{ref(r)}] {fmt(r)}" for r in rows]
    if trip.ai_notes:
        lines += ["", "Your planning notes (save_notes keeps them up to date):", trip.ai_notes]
    else:
        lines += ["", "No planning notes yet. Save what you learn about the user's wishes with save_notes."]
    return "\n".join(lines)


FULL_DAY_STOPS = 3  # fewer on a middle day of the trip = not a day's plan yet


def plan_gaps(trip):
    """What's visibly missing from a planned trip: days without stops, nights
    without a stay. The agent shows these to the model when it says it's done
    (local models sometimes describe a plan they didn't fully write)."""
    if trip is None:
        return []
    days = live_days(trip)
    gaps = []
    for n, day in enumerate(days, 1):
        count = len(live_stops(day))
        if count == 0:
            gaps.append(f"Day {n} ({day.date or 'no date'}) has no stops")
        elif count < FULL_DAY_STOPS and 1 < n < len(days):
            # The first and last day may be short (arriving, leaving).
            gaps.append(f"Day {n} ({day.date or 'no date'}) has only {count} stop{'s' if count > 1 else ''}: "
                        f"a full day needs about {FULL_DAY_STOPS} or more (morning, midday, evening)")
    stays = [s for s in live(trip.lodgings) if s.check_in and s.check_out]
    dated = [d.date for d in days if d.date]
    if len(dated) > 1:
        # Every night but the last day's (the trip ends then).
        nights = [d for d in sorted(set(dated))[:-1]
                  if not any(s.check_in <= d < s.check_out for s in stays)]
        if nights and not stays:
            gaps.append("there are no stays yet (add one per base city with add_stay)")
        elif nights:
            gaps.append("no stay covers the night of " + ", ".join(str(d) for d in nights))
    return gaps


def coords_of(lat, lng):
    return f" @{lat:.4f},{lng:.4f}" if lat is not None and lng is not None else ""


def short(text, limit=200):
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def pick(args, keys):
    return {k: args[k] for k in keys if k in args}


# --- The tools -------------------------------------------------------------------------

def get_trip(ctx, args):
    return overview(ctx.require(need=VIEWER)), None, False


def point(args):
    """(lat, lng) from the arguments when both are valid numbers, else (None, None)."""
    try:
        lat, lng = float(args["lat"]), float(args["lng"])
    except (KeyError, TypeError, ValueError):
        return None, None
    return (lat, lng) if -90 <= lat <= 90 and -180 <= lng <= 180 else (None, None)


NEARBY_KM = (1.5, 5)  # search radius around a given point, then wider if nothing's there


def box_around(lat, lng, km):
    dlat = km / 111.0
    dlng = km / (111.0 * max(math.cos(math.radians(lat)), 0.01))
    return (lng - dlng, lat - dlat, lng + dlng, lat + dlat)


def distance_km(lat1, lng1, lat2, lng2):
    dlat = (lat2 - lat1) * 111.0
    dlng = (lng2 - lng1) * 111.0 * math.cos(math.radians((lat1 + lat2) / 2))
    return round(math.hypot(dlat, dlng), 1)


def search_places(ctx, args):
    query = " ".join(str(args.get("query") or "").split())
    if len(query) < 2 or len(query) > 200:
        raise ToolError("query must be 2 to 200 characters.")
    if args.get("near"):
        query = f"{query} {str(args['near'])[:100]}"
    lat, lng = point(args)
    near_point = lat is not None
    if not near_point:
        # Biased towards the trip: its destination or first placed stop.
        trip = ctx.trip
        if trip is not None:
            lat, lng = trip.dest_lat, trip.dest_lng
            if lat is None:
                first = next((s for d in live_days(trip) for s in live_stops(d) if s.lat is not None), None)
                lat, lng = (first.lat, first.lng) if first else (None, None)
    if lat is not None:
        lat, lng = (round(lat, 3), round(lng, 3)) if near_point else (round(lat, 2), round(lng, 2))

    if near_point and is_kind(query):
        # A kind of place near a stop ("ramen"): only within ~1.5 km, else
        # ~5 km, closest first, so the model picks what's actually nearby.
        for km in NEARBY_KM:
            results = photon(query, lat, lng, box_around(lat, lng, km))
            if results:
                break
        results = sorted(results, key=lambda r: distance_km(lat, lng, r["lat"], r["lng"]))
    else:
        # A place by name ("Meiji Jingu"): the well-known one, wherever it is
        # in the area. A small box would miss it and offer a namesake nearby.
        results = named(query, lat, lng)
    results = [pick(r, RESULT_KEYS) for r in demote_minor(results)]
    if near_point:
        for r in results:
            r["km_away"] = distance_km(lat, lng, r["lat"], r["lng"])
    if not results:
        hint = "No places found. Try other words: a name, or a kind of place like restaurant, cafe, museum."
        return hint, None, False
    return {"results": results[:5]}, None, False


RESULT_KEYS = ("name", "category", "address", "lat", "lng", "osm_ref")

# Words that describe a kind of place rather than name one. A query made only
# of these ("cheap ramen", "coffee shop") is searched near the given point;
# anything else ("Meiji Jingu", "Fushimi Inari shrine") is a name.
KIND_WORDS = set("""
a an the and or of in at near nearby around close by with for to good best nice cheap local famous popular
traditional authentic small quiet quick late open top
restaurant food lunch dinner breakfast brunch eat eating snack cafe café coffee tea bar pub izakaya beer wine
cocktail ramen sushi noodle udon soba tempura yakitori bakery dessert sweets ice cream pizza burger steak
seafood vegan vegetarian halal street hawker
market supermarket convenience shop shopping store mall bookstore souvenir
museum gallery park garden temple shrine church cathedral mosque synagogue castle palace viewpoint view
lookout beach onsen bath spa hot spring zoo aquarium playground attraction sight sightseeing landmark
hotel hostel guesthouse ryokan station atm pharmacy toilet parking place spot area
""".split())


def is_kind(query):
    words = re.findall(r"\w+", query.lower())
    return bool(words) and all(w in KIND_WORDS or w.rstrip("s") in KIND_WORDS for w in words)


def named(query, lat, lng):
    """A named place: Nominatim (ranked by how well known it is), Photon
    when Nominatim is down or finds nothing."""
    key = (query.lower(), lat, lng)
    try:
        results = places.cached(places._search_cache, "search-name", key,
                                lambda: places.search_nominatim(query, lat, lng))
    except places.UpstreamError:
        results = []
    return results or photon(query, lat, lng)


# Things named after a place that are rarely what's meant: the bus stop
# "Meiji Jingu", the sign board at its gate. Kept, but listed last.
MINOR = {"bus stop", "subway entrance", "board", "assembly point", "platform", "stop position", "entrance",
         "traffic signals", "guidepost", "information", "parking", "bus station", "taxi", "crossing"}


def demote_minor(results):
    return sorted(results, key=lambda r: (r.get("category") or "").lower() in MINOR)


def photon(query, lat, lng, bbox=None):
    key = (query.lower(), lat, lng, "en", bbox)
    try:
        return places.cached(places._search_cache, "search", key,
                             lambda: places.search_photon(query, lat, lng, bbox=bbox))
    except places.UpstreamError:
        raise ToolError("Place search is unavailable right now. Try again later or go on without it.")


WEATHER_CODES = {
    0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "overcast", 45: "fog", 48: "fog",
    51: "drizzle", 53: "drizzle", 55: "drizzle", 61: "light rain", 63: "rain", 65: "heavy rain",
    71: "light snow", 73: "snow", 75: "heavy snow", 80: "showers", 81: "showers", 82: "heavy showers",
    95: "thunderstorm", 96: "thunderstorm with hail", 99: "thunderstorm with hail",
}


def get_weather(ctx, args):
    try:
        lat, lng = round(float(args["lat"]), 1), round(float(args["lng"]), 1)
    except (KeyError, TypeError, ValueError):
        raise ToolError("lat and lng are required numbers.")
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        raise ToolError("lat must be -90..90 and lng -180..180.")
    try:
        days = places.cached(travelinfo._weather_cache, "weather", (lat, lng),
                             lambda: travelinfo.load_forecast(lat, lng))
    except places.UpstreamError:
        raise ToolError("The weather forecast is unavailable right now.")
    trip = ctx.trip
    if trip is not None and trip.start_date:
        end = trip.end_date or trip.start_date
        days = [d for d in days if str(trip.start_date) <= d["date"] <= str(end)]
        if not days:
            return "No forecast for the trip's dates yet: forecasts reach 16 days ahead.", None, False
    out = [{
        "date": d["date"],
        "weather": WEATHER_CODES.get(d.get("weather_code"), "unknown"),
        "temp_min_c": d.get("temperature_2m_min"), "temp_max_c": d.get("temperature_2m_max"),
        "rain_chance_pct": d.get("precipitation_probability_max"), "rain_mm": d.get("precipitation_sum"),
        "wind_max_kmh": d.get("wind_speed_10m_max"),
    } for d in days[:16]]
    return {"days": out}, None, False


def create_trip(ctx, args):
    if ctx.session.trip_id is not None:
        raise ToolError("This conversation already has its trip; change it with update_trip.")
    data = load(TRIP_FIELDS, data=pick(args, TRIP_FIELDS))
    check_dates(data.get("start_date"), data.get("end_date"))
    changes = Changes(ctx)
    trip = Trip(user_id=ctx.user_id, **data)
    changes.created(trip)
    db.session.flush()
    ctx.session.trip_id = trip.id
    changes.commit()
    return {"ok": True, "trip": overview(trip)}, f"Created the trip “{trip.name}”", True


def update_trip(ctx, args):
    trip = ctx.require()
    data = load(TRIP_FIELDS, partial=True, data=pick(args, TRIP_FIELDS))
    if not data:
        raise ToolError("Give at least one field to change.")
    if "name" in data and data["name"] != trip.name:
        ctx.require(OWNER)
    check_dates(data.get("start_date", trip.start_date), data.get("end_date", trip.end_date))
    changes = Changes(ctx)
    changes.before(trip)
    for key, value in data.items():
        setattr(trip, key, value)
    changes.commit()
    return {"ok": True}, f"Updated the trip ({', '.join(data)})", True


DAY_KEYS = ("date", "title", "notes", "travel_mode")


def add_day(ctx, args):
    trip = ctx.require()
    data = load(DAY_FIELDS, data=pick(args, DAY_KEYS))
    changes = Changes(ctx)
    day = Day(trip_id=trip.id, position=next_position(Day.position, Day.trip_id, trip.id), **data)
    changes.created(day)
    changes.commit()
    number = len(live_days(trip))
    return {"ok": True, "day": number, "ref": ref(day)}, f"Added day {number}", True


def update_day(ctx, args):
    day = day_by_number(ctx, args.get("day"))
    data = load(DAY_FIELDS, partial=True, data=pick(args, DAY_KEYS))
    if not data:
        raise ToolError("Give at least one field to change.")
    changes = Changes(ctx)
    changes.before(day)
    for key, value in data.items():
        setattr(day, key, value)
    changes.commit()
    return {"ok": True}, f"Updated day {args['day']} ({', '.join(data)})", True


STOP_KEYS = ("name", "lat", "lng", "address", "time", "notes", "osm_ref", "category")
DETAIL_KEYS = ("photo_url", "website", "opening_hours", "category", "address")


def place_details(osm_ref):
    """The photo, website, opening hours (and category and address, when the
    model left them out) that a stop added from search gets in the app too.
    Best effort: the stop is added without them if this fails."""
    if not osm_ref or not places.OSM_REF.match(osm_ref):
        return {}
    try:
        found = places.cached(places._details_cache, "details", (osm_ref, "en"),
                              lambda: places.load_details(osm_ref, "en"))
    except places.UpstreamError:
        return {}
    limits = {"category": 64, "address": 500}  # the columns' sizes
    return {k: found[k][:limits.get(k, 1000)] for k in DETAIL_KEYS if found and found.get(k)}


def place_in_day(changes, stop, day, position):
    """Put `stop` into `day` at 1-based `position` (None = the end) and
    renumber the day's stops 0, 1, 2..."""
    others = [s for s in live_stops(day) if s is not stop]
    index = len(others) if position is None else max(0, min(int(position) - 1, len(others)))
    others.insert(index, stop)
    for i, s in enumerate(others):
        if s.position != i or s.day_id != day.id:
            changes.before(s)  # no-op for a row created in this same call
            s.position, s.day_id = i, day.id
    return index + 1


def by_time(stop, day):
    """Where a new stop with a time belongs among the day's stops (1-based):
    before the first one that's later. None (= the end) without a time. So a
    dinner added after the rest of the day still ends up last, and a
    breakfast added later ends up first."""
    if stop.time is None:
        return None
    for i, other in enumerate(s for s in live_stops(day) if s is not stop):
        if other.time is not None and other.time > stop.time:
            return i + 1
    return None


def check_position(args):
    position = args.get("position")
    if position is not None and (not isinstance(position, int) or isinstance(position, bool) or position < 1):
        raise ToolError("position must be a whole number from 1 (first).")
    return position


def add_stop(ctx, args):
    day = day_by_number(ctx, args.get("day"))
    position = check_position(args)
    data = load(STOP_FIELDS, data=pick(args, STOP_KEYS))
    data.update({k: v for k, v in place_details(data.get("osm_ref")).items() if not data.get(k)})
    changes = Changes(ctx)
    stop = Stop(day_id=day.id, position=0, **data)
    changes.created(stop)
    db.session.flush()
    at = place_in_day(changes, stop, day, position if position is not None else by_time(stop, day))
    changes.commit()
    return {"ok": True, "ref": ref(stop), "day": args["day"], "position": at}, \
        f"Added {stop.name} to day {args['day']}", True


MAX_STOPS_AT_ONCE = 8


def add_stops(ctx, args):
    """A whole day's stops in one call, in visiting order (one model step
    instead of one per stop). A stop that can't be added is reported and the
    rest still are."""
    day = day_by_number(ctx, args.get("day"))
    wanted = args.get("stops")
    if not isinstance(wanted, list) or not wanted:
        raise ToolError("stops must be a list of stops, each with a name (and lat, lng, osm_ref from search_places).")
    if len(wanted) > MAX_STOPS_AT_ONCE:
        raise ToolError(f"At most {MAX_STOPS_AT_ONCE} stops in one call.")
    changes = Changes(ctx)
    added, failed = [], []
    for item in wanted:
        if not isinstance(item, dict):
            failed.append({"stop": str(item)[:80], "error": "must be an object with a name"})
            continue
        try:
            data = load(STOP_FIELDS, data=pick(item, STOP_KEYS))
        except ValidationError as e:
            failed.append({"stop": str(item.get("name"))[:80], "error": str(e)})
            continue
        data.update({k: v for k, v in place_details(data.get("osm_ref")).items() if not data.get(k)})
        stop = Stop(day_id=day.id, position=0, **data)
        changes.created(stop)
        db.session.flush()
        place_in_day(changes, stop, day, by_time(stop, day))
        added.append(stop)
    if not added:
        raise ToolError("No stop could be added: " + "; ".join(f"{f['stop']}: {f['error']}" for f in failed))
    changes.commit()
    result = {"ok": True, "day": args["day"], "refs": [ref(s) for s in added],
              "added": [{"ref": ref(s), "name": s.name} for s in added]}
    if failed:
        result["failed"] = failed
    names = ", ".join(s.name for s in added)
    return result, f"Added {len(added)} stop{'s' if len(added) != 1 else ''} to day {args['day']}: {names}", True


def update_stop(ctx, args):
    _, stop = find_ref(ctx, args.get("stop"), ["stop"])
    position = check_position(args)
    data = load(STOP_FIELDS, partial=True, data=pick(args, STOP_KEYS + ("visited", "rating")))
    target = day_by_number(ctx, args["day"]) if args.get("day") is not None else None
    old_day = db.session.get(Day, stop.day_id)
    if target is old_day:
        target = None  # the day it's already on: not a move
    if not data and target is None and position is None:
        raise ToolError("Give at least one field to change, or a day / position to move it to.")
    if data.get("osm_ref") and data["osm_ref"] != stop.osm_ref:
        # Now a different place: its own photo, hours and website, not the old one's.
        details = place_details(data["osm_ref"])
        for key in DETAIL_KEYS:
            if key in data:
                continue  # the model set it itself
            if key in details:
                data[key] = details[key]
            elif key in ("photo_url", "website", "opening_hours"):
                data[key] = None  # belonged to the old place
    changes = Changes(ctx)
    changes.before(stop)
    for key, value in data.items():
        setattr(stop, key, value)
    what = [k for k in data if k not in DETAIL_KEYS or k in args]
    if target is not None or position is not None:
        day = target or old_day
        place_in_day(changes, stop, day, position)
        if day is not old_day:
            # Close the gap the stop left.
            for i, s in enumerate(s for s in live_stops(old_day) if s is not stop):
                if s.position != i:
                    changes.before(s)
                    s.position = i
        what.append("moved")
    changes.commit()
    return {"ok": True}, f"Updated {stop.name} ({', '.join(what)})", True


IDEA_KEYS = ("name", "lat", "lng", "address", "notes", "osm_ref", "category")


def add_idea(ctx, args):
    trip = ctx.require()
    data = load(KINDS["ideas"][1], data=pick(args, IDEA_KEYS))
    data.update({k: v for k, v in place_details(data.get("osm_ref")).items() if not data.get(k)})
    changes = Changes(ctx)
    idea = SavedPlace(trip_id=trip.id, **data)
    changes.created(idea)
    changes.commit()
    return {"ok": True, "ref": ref(idea)}, f"Saved {idea.name} as an idea", True


STAY_KEYS = ("name", "lat", "lng", "address", "check_in", "check_out")


def overlaps(trip, stay):
    """Other stays whose nights overlap this one's (check-out day = next check-in is fine)."""
    if not (stay.check_in and stay.check_out):
        return []
    return [s for s in live(trip.lodgings) if s is not stay and s.check_in and s.check_out
            and s.check_in < stay.check_out and stay.check_in < s.check_out]


def stay_result(trip, stay):
    result = {"ok": True, "ref": ref(stay)}
    clash = overlaps(trip, stay)
    if clash:
        result["warning"] = "Overlaps with: " + ", ".join(f"[{ref(s)}] {s.name}" for s in clash) + \
            ". One place to sleep per night: fix the dates."
    return result


def add_stay(ctx, args):
    trip = ctx.require()
    data = load(KINDS["lodgings"][1], data=pick(args, STAY_KEYS))
    check_stay(data)
    changes = Changes(ctx)
    # bookends: every day in its dates starts and ends there (routes, travel times).
    stay = Lodging(trip_id=trip.id, bookends=True, **data)
    changes.created(stay)
    changes.commit()
    nights = f" ({stay.check_in} to {stay.check_out})" if stay.check_in and stay.check_out else ""
    return stay_result(trip, stay), f"Added the stay {stay.name}{nights}", True


def update_stay(ctx, args):
    trip = ctx.require()
    _, stay = find_ref(ctx, args.get("stay"), ["lodging"])
    data = load(KINDS["lodgings"][1], partial=True, data=pick(args, STAY_KEYS))
    if not data:
        raise ToolError("Give at least one field to change.")
    check_stay({"check_in": data.get("check_in", stay.check_in), "check_out": data.get("check_out", stay.check_out)})
    changes = Changes(ctx)
    changes.before(stay)
    for key, value in data.items():
        setattr(stay, key, value)
    changes.commit()
    return stay_result(trip, stay), f"Updated the stay {stay.name} ({', '.join(data)})", True


def add_checklist_item(ctx, args):
    trip = ctx.require()
    data = load(KINDS["checklist"][1], data=pick(args, ("text",)))
    changes = Changes(ctx)
    item = ChecklistItem(
        trip_id=trip.id, done=False,
        position=next_position(ChecklistItem.position, ChecklistItem.trip_id, trip.id), **data,
    )
    changes.created(item)
    changes.commit()
    return {"ok": True, "ref": ref(item)}, f"Added “{item.text}” to the checklist", True


NOTES_MAX = 4000


def save_notes(ctx, args):
    trip = ctx.require()
    notes = str(args.get("notes") or "").strip()
    if not notes:
        raise ToolError("notes must not be empty: write the whole document.")
    if len(notes) > NOTES_MAX:
        raise ToolError(f"notes must be at most {NOTES_MAX} characters ({len(notes)} now): keep them short.")
    changes = Changes(ctx)
    changes.before(trip)
    trip.ai_notes = notes
    changes.commit()
    return {"ok": True}, "Updated its notes on the trip", True


DELETE_KINDS = ["stop", "day", "idea", "checklist", "lodging"]
KIND_LABEL = {"stop": "the stop", "day": "day", "idea": "the idea", "checklist": "the checklist item",
              "lodging": "the lodging"}


def delete_item(ctx, args):
    kind, row = find_ref(ctx, args.get("item"), DELETE_KINDS)
    trip = ctx.require()
    if kind == "day":
        number = next(n for n, d in enumerate(live_days(trip), 1) if d is row)
        stops = len(live_stops(row))
        name = f"day {number}" + (f" and its {stops} stop{'s' * (stops != 1)}" if stops else "")
    else:
        name = f"{KIND_LABEL[kind]} “{getattr(row, 'name', None) or getattr(row, 'text', '')}”"
    if row.ai_session_id != ctx.session.id and not ctx.confirmed:
        raise NeedsConfirmation(f"Delete {name}?")
    changes = Changes(ctx)
    changes.before(row)
    row.deleted_at = utcnow()
    changes.commit()
    return {"ok": True}, f"Deleted {name}", True


# --- Registry ----------------------------------------------------------------------------

def schema(properties, required=()):
    return {"type": "object", "properties": properties, "required": list(required)}


STR = {"type": "string"}
NUM = {"type": "number"}
INT = {"type": "integer"}
DATE = {"type": "string", "description": "YYYY-MM-DD"}
REF = {"type": "string", "description": "The item's 8-character ref from get_trip"}
DAY_NO = {"type": "integer", "description": "Day number, 1 = the first day"}
MODE = {"type": "string", "enum": ["walk", "bike", "drive", "transit"]}
PLACE = {
    "name": STR, "lat": NUM, "lng": NUM, "address": STR, "category": STR,
    "osm_ref": {"type": "string", "description": "From search_places, e.g. W1234; adds the photo and hours"},
}

# name -> (spec, function, needs a trip: True / False / None = either)
TOOLS = {}


def register(name, description, parameters, func, needs_trip=True):
    TOOLS[name] = (Tool(name, description, parameters), func, needs_trip)


register("get_trip", "The trip as it is now: days, stops with refs, ideas, checklist, lodgings.",
         schema({}), get_trip)
register("search_places", "Find real places (sights, restaurants, hotels, cities). Returns coordinates and osm_ref. "
         "Search by name (\"Meiji Jingu\") or by kind of place (restaurant, ramen, cafe, museum, park). "
         "Pass a stop's lat and lng to search around it: a kind of place is then found within a few km, a name "
         "finds the well-known place in the area; both with km_away. Check the result is the place you meant.",
         schema({"query": STR, "near": {"type": "string", "description": "City or area to search in"},
                 "lat": {"type": "number", "description": "Search around this point"},
                 "lng": NUM}, ["query"]),
         search_places, needs_trip=None)
register("get_weather", "Daily forecast at a spot (for the trip's dates when set; 16 days ahead at most).",
         schema({"lat": NUM, "lng": NUM}, ["lat", "lng"]), get_weather, needs_trip=None)
register("create_trip", "Create the trip this conversation plans. Only when there is no trip yet.",
         schema({"name": STR, "start_date": DATE, "end_date": DATE, "destination": STR,
                 "dest_lat": NUM, "dest_lng": NUM, "notes": STR}, ["name"]),
         create_trip, needs_trip=False)
register("update_trip", "Change the trip's name, dates, destination or notes.",
         schema({"name": STR, "start_date": DATE, "end_date": DATE, "destination": STR,
                 "dest_lat": NUM, "dest_lng": NUM, "notes": STR}), update_trip)
register("add_day", "Add a day at the end of the trip.",
         schema({"date": DATE, "title": STR, "notes": STR, "travel_mode": MODE}), add_day)
register("update_day", "Change a day's date, title, notes or travel mode.",
         schema({"day": DAY_NO, "date": DATE, "title": STR, "notes": STR, "travel_mode": MODE}, ["day"]), update_day)
register("add_stop", "Add a place to a day. Get lat/lng (and osm_ref) from search_places first.",
         schema({"day": DAY_NO, **PLACE, "time": {"type": "string", "description": "HH:MM arrival"},
                 "notes": STR, "position": {"type": "integer", "description": "1 = first; default last"}},
                ["day", "name"]), add_stop)
register("add_stops", "Add several places to one day in one call, in visiting order (morning to evening). Prefer "
         "this to add_stop when filling a day. Search each place first for its lat, lng and osm_ref.",
         schema({"day": DAY_NO, "stops": {
             "type": "array", "maxItems": MAX_STOPS_AT_ONCE,
             "items": schema({**PLACE, "time": {"type": "string", "description": "HH:MM arrival"}, "notes": STR},
                             ["name"])}}, ["day", "stops"]), add_stops)
register("update_stop", "Change a stop, or move it to another day or position.",
         schema({"stop": REF, "name": STR, "time": STR, "notes": STR, "lat": NUM, "lng": NUM, "address": STR,
                 "day": DAY_NO, "position": INT, "visited": {"type": "boolean"}}, ["stop"]), update_stop)
register("add_idea", "Save a place as an idea: worth visiting, not on a day yet.",
         schema({**PLACE, "notes": STR}, ["name"]), add_idea)
register("add_stay", "Add where the user sleeps for some nights: one stay per base city or area, with check_in and "
         "check_out dates. Use a general place (e.g. name \"Jerusalem: central area (choose a hotel)\" at the "
         "area's lat/lng from search_places); the user swaps in their real hotel later. Each day in its dates "
         "starts and ends there.",
         schema({"name": STR, "lat": NUM, "lng": NUM, "address": STR, "check_in": DATE, "check_out": DATE},
                ["name", "lat", "lng", "check_in", "check_out"]), add_stay)
register("update_stay", "Change a stay's dates, name or place.",
         schema({"stay": REF, "name": STR, "lat": NUM, "lng": NUM, "address": STR, "check_in": DATE,
                 "check_out": DATE}, ["stay"]), update_stay)
register("add_checklist_item", "Add something to the packing / to-do checklist.",
         schema({"text": STR}, ["text"]), add_checklist_item)
register("save_notes", "Replace your planning notes for this trip (Markdown, under 4000 characters): what the "
         "user wants (dates, pace, interests, budget, must-sees, dislikes), decisions made, what's done and what's "
         "next. They come back with every message, also in later chats, so keep them current.",
         schema({"notes": STR}, ["notes"]), save_notes)
register("delete_item", "Delete a stop, day, idea, checklist item or lodging by its ref. "
         "Deleting what the user made asks them first.",
         schema({"item": REF}, ["item"]), delete_item)


def tools_for(session):
    has_trip = session.trip_id is not None
    return [spec for spec, _, needs in TOOLS.values() if needs is None or needs == has_trip]


def run_tool(ctx, call):
    """Run one tool call. Returns (result text, summary for the chat or None,
    changed the trip, is_error). Raises NeedsConfirmation."""
    if call.error:
        return f"Error: {call.error} Send the call again with valid JSON arguments.", None, False, True
    entry = TOOLS.get(call.name)
    allowed = {t.name for t in tools_for(ctx.session)}
    if entry is None or call.name not in allowed:
        return f"Error: there is no tool {call.name!r} here. Use one of: {', '.join(sorted(allowed))}.", \
            None, False, True
    try:
        result, summary, changed = entry[1](ctx, call.arguments or {})
    except NeedsConfirmation:
        db.session.rollback()
        raise
    except (ToolError, ValidationError) as e:
        db.session.rollback()
        return f"Error: {e}", None, False, True
    text = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, default=str)
    return text, summary, changed, False
