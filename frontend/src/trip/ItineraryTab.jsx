import {
  closestCenter,
  DndContext,
  DragOverlay,
  KeyboardSensor,
  MouseSensor,
  pointerWithin,
  TouchSensor,
  useDroppable,
  useSensor,
  useSensors,
} from "@dnd-kit/core";
import {
  arrayMove,
  SortableContext,
  sortableKeyboardCoordinates,
  useSortable,
  verticalListSortingStrategy,
} from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { useState } from "react";
import { dayColor } from "../colors.js";
import { DayForm, StopForm } from "../components/forms.jsx";
import { BikeIcon, CarIcon, DeleteIcon, DownIcon, EditIcon, GripIcon, TransitIcon, UpIcon, WalkIcon } from "../components/icons.jsx";
import PlaceSearch from "../components/PlaceSearch.jsx";
import { addDays, formatDay } from "../dates.js";
import { centerOf, estimateTravel, formatDistance, formatDuration } from "../geo.js";
import { getLanguage, ROUTE_LINES, setRouteLines, useRouteLines } from "../settings.js";
import { op } from "../store/ops.js";
import { dispatch } from "../store/store.js";
import { categoryIcon } from "./categories.js";
import Memories, { Stars } from "./Memories.jsx";
import { coverUrl } from "./photos.js";
import Stays from "./Stays.jsx";
import { googleMapsDayUrl, googleMapsPlaceUrl } from "./export.js";
import { dayEnds, dayPoints } from "./stays.js";
import { useTripView } from "./context.js";
import { describe as describeWeather } from "./weather.js";
import { t, tk, tn } from "../i18n.js";

// The Itinerary tab: days, their stops, travel between them, and adding
// places. Every change is an op (store/ops.js): dispatch() applies it on
// screen immediately and the sync loop sends it when there's a connection.

const TRAVEL_MODES = {
  walk: { name: tk("Walk"), Icon: WalkIcon },
  bike: { name: tk("Bike"), Icon: BikeIcon },
  drive: { name: tk("Drive"), Icon: CarIcon },
  transit: { name: tk("Transit"), Icon: TransitIcon },
};
// "15 min walk", in the app's language.
const MODE_PHRASE = { walk: tk("{time} walk"), bike: tk("{time} by bike"), drive: tk("{time} drive"), transit: tk("{time} by transit") };
const travelText = (mode, time) => t(MODE_PHRASE[mode ?? "walk"] ?? MODE_PHRASE.walk, { time });

// Plain names for public-transport modes (Transitous / GTFS mode names),
// translated where shown.
const TRANSIT_NAMES = {
  SUBWAY: tk("Subway"), METRO: tk("Metro"), TRAM: tk("Tram"), BUS: tk("Bus"), COACH: tk("Coach"), FERRY: tk("Ferry"),
  AIRPLANE: tk("Flight"), RAIL: tk("Train"), REGIONAL_RAIL: tk("Train"), REGIONAL_FAST_RAIL: tk("Express train"),
  HIGHSPEED_RAIL: tk("High-speed train"), LONG_DISTANCE: tk("Long-distance train"), NIGHT_RAIL: tk("Night train"),
  SUBURBAN: tk("Suburban train"), CABLE_CAR: tk("Cable car"), FUNICULAR: tk("Funicular"), AERIAL_LIFT: tk("Cable car"),
};

// Icons for public-transport legs (Transitous / GTFS mode names).
const TRANSIT_ICONS = {
  SUBWAY: "🚇", METRO: "🚇", TRAM: "🚊", BUS: "🚌", COACH: "🚌", FERRY: "⛴️", AIRPLANE: "✈️",
  RAIL: "🚆", REGIONAL_RAIL: "🚆", REGIONAL_FAST_RAIL: "🚆", HIGHSPEED_RAIL: "🚄", LONG_DISTANCE: "🚄",
  NIGHT_RAIL: "🚆", SUBURBAN: "🚆", CABLE_CAR: "🚡", FUNICULAR: "🚞", AERIAL_LIFT: "🚡",
};

function movedIds(items, index, delta) {
  const ids = items.map((item) => item.id);
  [ids[index], ids[index + delta]] = [ids[index + delta], ids[index]];
  return ids;
}

export default function ItineraryTab({ trip, near }) {
  const days = trip.days;

  // New days get the next date after the last one (or the trip start), so
  // planning a week is just clicking "Add day" seven times.
  function suggestedDate() {
    const last = days.at(-1)?.date;
    if (last) return addDays(last, 1);
    return trip.start_date ?? null;
  }

  return (
    <div className="tab-body">
      <Stays trip={trip} near={near} />
      {days.length > 0 && <TravelBar trip={trip} />}
      <Itinerary trip={trip} near={near} />
      <button className="add-day" onClick={() => dispatch(op.createDay(trip.id, { date: suggestedDate() }))}>
        {t("+ Add day")}
      </button>
    </div>
  );
}

// Above the days: how you get around on ALL days at once (each day keeps its
// own switch for exceptions), and what the map draws between stops.
function TravelBar({ trip }) {
  const lines = useRouteLines();
  const modes = new Set(trip.days.map((d) => d.travel_mode ?? "walk"));
  const setAll = (mode) =>
    trip.days
      .filter((d) => (d.travel_mode ?? "walk") !== mode)
      .forEach((d) => dispatch(op.updateDay(trip.id, d.id, { travel_mode: mode })));
  return (
    <div className="travel-bar">
      <div className="travel-bar-item">
        <span className="muted small">{t("All days")}</span>
        <div className="mode-switch" role="radiogroup" aria-label={t("How you get around on all days")}>
          {Object.entries(TRAVEL_MODES).map(([value, { name, Icon }]) => {
            // Filled only when every day uses it.
            const chosen = modes.size === 1 && modes.has(value);
            return (
              <button
                key={value}
                role="radio"
                aria-checked={chosen}
                aria-label={t("{mode} on all days", { mode: t(name) })}
                title={t("{mode} on all days", { mode: t(name) })}
                onClick={() => !chosen && setAll(value)}
              >
                <Icon />
              </button>
            );
          })}
        </div>
      </div>
      <div className="travel-bar-item">
        <span className="muted small">{t("Lines")}</span>
        <div className="mode-switch text" role="radiogroup" aria-label={t("Lines between stops on the map")}>
          {Object.entries(ROUTE_LINES).map(([value, name]) => (
            <button
              key={value}
              role="radio"
              aria-checked={lines === value}
              title={t(LINES_HELP[value])}
              onClick={() => setRouteLines(value)}
            >
              {t(name)}
            </button>
          ))}
        </div>
      </div>
      {/* Routes and rides are planned ahead for a typical day; on the day,
          live times and delays are what count. */}
      <p className="travel-note muted small">
        {t("Travel times are estimates. On the day, check Google Maps for live times (each day has a link).")}
      </p>
    </div>
  );
}

const LINES_HELP = {
  off: tk("No lines between stops on the map"),
  straight: tk("Straight lines and estimated times (instant, works offline)"),
  real: tk("Real roads, travel times and transit rides (loads from the server)"),
};

// --- Drag and drop -------------------------------------------------------------
// Each day's stop list is a sortable list (dnd-kit). A stop dropped on another
// stop takes its place; dropped on a day's empty area it goes to the end.
// Drops become the same ops the buttons use, so they work offline too.

// Which drop target is under the dragged stop: a stop under the pointer wins,
// else the day's list, else whatever is nearest (keyboard has no pointer).
function stopsFirst(args) {
  const under = pointerWithin(args);
  const stops = under.filter((c) => !String(c.id).startsWith("day:"));
  if (stops.length) return stops;
  if (under.length) return under;
  return closestCenter(args);
}

function Itinerary({ trip, near }) {
  const days = trip.days;
  const [dragging, setDragging] = useState(null);
  const sensors = useSensors(
    // Mouse: start after moving 5 px, so a click is still a click.
    useSensor(MouseSensor, { activationConstraint: { distance: 5 } }),
    // Touch: press and hold 200 ms, so swiping still scrolls.
    useSensor(TouchSensor, { activationConstraint: { delay: 200, tolerance: 6 } }),
    // Keyboard: focus the handle, Space to lift, arrows to move, Space to drop.
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );

  const findStop = (id) => {
    for (const day of days) {
      const index = day.stops.findIndex((s) => s.id === id);
      if (index !== -1) return { day, index, stop: day.stops[index] };
    }
    return null;
  };

  function onDragEnd({ active, over }) {
    setDragging(null);
    if (!over || active.id === over.id) return;
    const from = findStop(active.id);
    if (!from) return;

    let toDay, toIndex;
    if (String(over.id).startsWith("day:")) {
      toDay = days.find((d) => `day:${d.id}` === over.id);
      toIndex = toDay?.stops.length;
    } else {
      const target = findStop(over.id);
      toDay = target?.day;
      toIndex = target?.index;
    }
    if (!toDay) return;

    if (toDay.id === from.day.id) {
      const ids = arrayMove(from.day.stops.map((s) => s.id), from.index, Math.min(toIndex, from.day.stops.length - 1));
      dispatch(op.reorderStops(trip.id, toDay.id, ids));
    } else {
      dispatch(op.moveStop(trip.id, active.id, toDay.id)); // lands at the end of toDay
      const ids = toDay.stops.map((s) => s.id);
      if (toIndex < ids.length) {
        ids.splice(toIndex, 0, active.id);
        dispatch(op.reorderStops(trip.id, toDay.id, ids));
      }
    }
  }

  return (
    <DndContext
      sensors={sensors}
      collisionDetection={stopsFirst}
      onDragStart={({ active }) => setDragging(findStop(active.id)?.stop ?? null)}
      onDragCancel={() => setDragging(null)}
      onDragEnd={onDragEnd}
    >
      <ol className="day-list">
        {days.map((day, index) => (
          <Day key={day.id} day={day} index={index} days={days} near={near} lodgings={trip.lodgings ?? []} />
        ))}
      </ol>
      <DragOverlay>{dragging && <div className="stop drag-overlay">{dragging.name}</div>}</DragOverlay>
    </DndContext>
  );
}

function Day({ day, index, days, near, lodgings }) {
  const [editing, setEditing] = useState(false);
  const [menu, setMenu] = useState(false);
  const [adding, setAdding] = useState(null); // null | "search" | "manual"
  const tripId = day.trip_id;
  const { setNodeRef, isOver } = useDroppable({ id: `day:${day.id}` });
  const { routeFor, weatherFor } = useTripView();
  const route = routeFor(day);
  const weather = weatherFor(day);
  const forecast = weather?.forecast;
  const warn = weather?.warnings.find((w) => w.level === "warn");

  // The day's route: [start stay], stops that have coordinates, [end stay].
  // Leg n of the route goes from point n to point n+1.
  const ends = dayEnds(day, lodgings);
  const points = dayPoints(day, lodgings);
  const sequence = points.map((p) => (p.kind === "stop" ? p.id : p.kind));
  // Without a real route: the legs' estimates added up.
  const estimate = points
    .slice(1)
    .reduce((sum, p, i) => sum + estimateTravel(points[i], p, day.travel_mode ?? "walk").seconds, 0);
  const legInto = (key) => {
    const i = sequence.indexOf(key);
    return route && i > 0 ? route.legs[i - 1] : null;
  };
  const lastPlace = points.filter((p) => p.kind !== "end").at(-1);
  // Directions through the day's places in Google Maps (2+ places).
  const gmaps = points.length >= 2 ? googleMapsDayUrl(day, lodgings) : null;

  const reorder = (delta) => dispatch(op.reorderDays(tripId, movedIds(days, index, delta)));
  const remove = () => {
    const question = day.stops.length
      ? tn(day.stops.length, "Delete day {day} and its {n} stop?", "Delete day {day} and its {n} stops?", { day: index + 1 })
      : t("Delete day {day}?", { day: index + 1 });
    if (window.confirm(question)) dispatch(op.deleteDay(tripId, day.id));
  };
  const addStop = async (values) => {
    await dispatch(op.createStop(tripId, day.id, values));
    setAdding(null);
  };

  // Search near this day's own stops first, else the trip's.
  const searchNear = centerOf(day.stops.filter((s) => s.lat != null)) ?? near;

  return (
    <li className="day" style={{ "--day-color": dayColor(index) }}>
      {editing ? (
        <DayForm
          day={day}
          onCancel={() => setEditing(false)}
          onSubmit={async (values) => {
            await dispatch(op.updateDay(tripId, day.id, values));
            setEditing(false);
          }}
        />
      ) : (
        <div className="day-head">
          <div className="day-title-block">
            <h2>
              <span className="day-badge">{index + 1}</span>
              {t("Day")}{" "}{index + 1}
              {day.date && <span className="day-date"> · {formatDay(day.date)}</span>}
              {forecast && (
                <span className="day-weather" title={describeWeather(forecast.weather_code).text}>
                  {describeWeather(forecast.weather_code).icon} {Math.round(forecast.temperature_2m_max)}°
                </span>
              )}
            </h2>
            {day.title && <p className="day-title">{day.title}</p>}
            {gmaps && (
              <a className="gmaps-link small" href={gmaps.url} target="_blank" rel="noreferrer">
                {t("Open in Google Maps ↗")}{gmaps.truncated && ` ${t("(first 11 places)")}`}
              </a>
            )}
            {!route && estimate > 0 && (
              <p className="muted small">
                {t("about {travel} in total (estimate)", { travel: travelText(day.travel_mode, formatDuration(estimate)) })}
              </p>
            )}
            {route && (
              <p className="muted small">
                {travelText(day.travel_mode, formatDuration(route.duration_s))}
                {route.distance_m > 0 && ` · ${formatDistance(route.distance_m / 1000)}`} {t("in total")}
                {route.planned_for && route.planned_for !== day.date && (
                  <>
                    {" · "}
                    {t("times for a typical {weekday}", {
                      weekday: new Date(route.planned_for).toLocaleDateString(getLanguage(), { weekday: "long" }),
                    })}
                  </>
                )}
              </p>
            )}
            {warn && (
              <p className="weather-warning small" role="note">
                ⚠ {warn.text}
                {weather.outdoor.length > 0 &&
                  ` · ${tn(weather.outdoor.length, "{n} outdoor stop: {names}", "{n} outdoor stops: {names}", {
                    names: weather.outdoor.map((s) => s.name).join(", "),
                  })}`}
              </p>
            )}
            {day.notes && <p className="notes">{day.notes}</p>}
          </div>
          <div className="day-tools">
            {/* Four icon buttons, like Google Maps' travel modes; the chosen one is filled. */}
            <div className="mode-switch" role="radiogroup" aria-label={t("How you get around this day")}>
              {Object.entries(TRAVEL_MODES).map(([value, { name, Icon }]) => {
                const chosen = (day.travel_mode ?? "walk") === value;
                return (
                  <button
                    key={value}
                    role="radio"
                    aria-checked={chosen}
                    aria-label={t(name)}
                    title={t(name)}
                    onClick={() => !chosen && dispatch(op.updateDay(tripId, day.id, { travel_mode: value }))}
                  >
                    <Icon />
                  </button>
                );
              })}
            </div>
            <button className="more" aria-label={t("Day {n} actions", { n: index + 1 })} aria-expanded={menu} onClick={() => setMenu((m) => !m)}>
              ⋯
            </button>
          </div>
          {menu && (
            <div className="actions-row">
              <button disabled={index === 0} onClick={() => reorder(-1)}>
                <UpIcon />{" "}{t("Earlier")}
              </button>
              <button disabled={index === days.length - 1} onClick={() => reorder(1)}>
                <DownIcon />{" "}{t("Later")}
              </button>
              <button onClick={() => setEditing(true)}>
                <EditIcon />{" "}{t("Edit")}
              </button>
              <button className="danger" onClick={remove}>
                <DeleteIcon />{" "}{t("Delete")}
              </button>
            </div>
          )}
        </div>
      )}

      <SortableContext items={day.stops.map((s) => s.id)} strategy={verticalListSortingStrategy}>
        <ol ref={setNodeRef} className={`stop-list${isOver ? " drop-target" : ""}`}>
          {ends.start && <StayRow stay={ends.start} label={t("Start at")} />}
          {day.stops.map((stop, stopIndex) => (
            <Stop
              key={stop.id}
              stop={stop}
              index={stopIndex}
              day={day}
              days={days}
              previous={stopIndex > 0 ? day.stops[stopIndex - 1] : ends.start}
              leg={legInto(stop.id)}
            />
          ))}
          {day.stops.length === 0 && <li className="empty-day muted small">{t("No stops yet. Drag one here or add a place.")}</li>}
          {ends.end && lastPlace && (
            <Leg from={lastPlace} to={ends.end} mode={day.travel_mode ?? "walk"} leg={legInto("end")} />
          )}
          {ends.end && <StayRow stay={ends.end} label={t("End at")} />}
        </ol>
      </SortableContext>

      {adding === "search" && (
        <PlaceSearch near={searchNear} onAdd={addStop} onCustom={() => setAdding("manual")} onCancel={() => setAdding(null)} />
      )}
      {adding === "manual" && (
        <StopForm submitLabel={t("Add stop")} near={searchNear} onCancel={() => setAdding(null)} onSubmit={addStop} />
      )}
      {adding === null && (
        <button className="link" onClick={() => setAdding("search")}>
          {t("+ Add a place")}
        </button>
      )}
    </li>
  );
}

function Stop({ stop, index, day, days, previous, leg }) {
  const [editing, setEditing] = useState(false);
  const [menu, setMenu] = useState(false);
  const [memories, setMemories] = useState(false);
  const [lookingUp, setLookingUp] = useState(false);
  const { highlight, setHighlight } = useTripView();
  const tripId = day.trip_id;
  const { attributes, listeners, setNodeRef, setActivatorNodeRef, transform, transition, isDragging } = useSortable({
    id: stop.id,
  });
  const style = { transform: CSS.Transform.toString(transform), transition };

  if (lookingUp) {
    // A stop typed in by hand (often offline, where search can't work): find
    // the real place now and copy its details (photo, hours, exact position)
    // onto the stop. Your rating, photos and notes stay.
    return (
      <li ref={setNodeRef} style={style} className="stop editing">
        <PlaceSearch
          initialQuery={stop.name}
          addLabel={t("Use these details")}
          near={stop.lat != null ? { lat: stop.lat, lng: stop.lng } : null}
          onCancel={() => setLookingUp(false)}
          onAdd={async (fields) => {
            await dispatch(op.updateStop(tripId, stop.id, fields));
            setLookingUp(false);
          }}
        />
      </li>
    );
  }

  if (editing) {
    return (
      <li ref={setNodeRef} style={style} className="stop editing">
        <StopForm
          stop={stop}
          onCancel={() => setEditing(false)}
          onSubmit={async (values) => {
            await dispatch(op.updateStop(tripId, stop.id, values));
            setEditing(false);
          }}
        />
      </li>
    );
  }

  const reorder = (delta) => dispatch(op.reorderStops(tripId, day.id, movedIds(day.stops, index, delta)));

  return (
    <>
      {previous && <Leg from={previous} to={stop} mode={day.travel_mode ?? "walk"} leg={leg} />}
      <li
        ref={setNodeRef}
        id={`stop-${stop.id}`}
        style={style}
        className={`stop${highlight === stop.id ? " highlighted" : ""}${isDragging ? " dragging" : ""}`}
        onMouseEnter={() => setHighlight(stop.id)}
        onMouseLeave={() => setHighlight(null)}
        onClick={() => setHighlight(stop.id)}
      >
        <button ref={setActivatorNodeRef} className="grip" aria-label={t("Drag {name}", { name: stop.name })} {...attributes} {...listeners}>
          <GripIcon />
        </button>
        <Thumb place={stop} number={index + 1} />
        <div className="stop-body">
          <a className="stop-name" href={googleMapsPlaceUrl(stop)} target="_blank" rel="noreferrer">
            {stop.name}
          </a>
          {stop.ai_session_id && (
            <span className="ai-badge" title={t("Added by the AI")}>
              {t("AI")}
            </span>
          )}
          {(stop.rating || stop.visited) && (
            <p className="memory-line small">
              {stop.rating ? <Stars value={stop.rating} size="small" /> : null}
              {stop.visited && <span className="visited-badge">{t("✓ Been here")}</span>}
            </p>
          )}
          <p className="muted small">{[stop.time, stop.category, stop.address].filter(Boolean).join(" · ")}</p>
          {stop.opening_hours && <p className="small hours">{t("Hours:")}{" "}{stop.opening_hours}</p>}
          {stop.notes && <p className="notes small">{stop.notes}</p>}
          {stop.website && (
            <a className="small" href={stop.website} target="_blank" rel="noreferrer">
              {t("Website")}
            </a>
          )}
        </div>
        <button
          className={`more${stop.rating || stop.photos?.length ? " has-memories" : ""}`}
          aria-label={t("Rate {name} and add photos", { name: stop.name })}
          aria-expanded={memories}
          title={t("Rate & photos")}
          onClick={(e) => {
            e.stopPropagation();
            setMemories((m) => !m);
          }}
        >
          {stop.photos?.length ? "📷" : "☆"}
        </button>
        <button
          className="more"
          aria-label={t("{name} actions", { name: stop.name })}
          aria-expanded={menu}
          onClick={(e) => {
            e.stopPropagation();
            setMenu((m) => !m);
          }}
        >
          ⋯
        </button>
        {menu && (
        <div className="actions-row">
          {/* Besides dragging: for keyboard/screen-reader users and precise moves. */}
          <button aria-label={t("Move stop up")} disabled={index === 0} onClick={() => reorder(-1)}>
            <UpIcon />
          </button>
          <button aria-label={t("Move stop down")} disabled={index === day.stops.length - 1} onClick={() => reorder(1)}>
            <DownIcon />
          </button>
          {days.length > 1 && (
            <select
              className="move-select"
              aria-label={t("Move to another day")}
              value=""
              onChange={(e) => e.target.value && dispatch(op.moveStop(tripId, stop.id, e.target.value))}
            >
              <option value="">{t("Move…")}</option>
              {days.map((d, i) =>
                d.id === day.id ? null : (
                  <option key={d.id} value={d.id}>
                    {t("To day")}{" "}{i + 1}
                  </option>
                ),
              )}
            </select>
          )}
          {!stop.osm_ref && (
            <button onClick={() => setLookingUp(true)} title={t("Find this place to add its photo, hours and position")}>
              {t("🔎 Find place details")}
            </button>
          )}
          <button aria-label={t("Edit stop")} onClick={() => setEditing(true)}>
            <EditIcon />
          </button>
          <button
            aria-label={t("Delete stop")}
            className="danger"
            onClick={() => window.confirm(t("Delete “{name}”?", { name: stop.name })) && dispatch(op.deleteStop(tripId, stop.id))}
          >
            <DeleteIcon />
          </button>
        </div>
        )}
        {memories && <Memories stop={stop} tripId={tripId} />}
      </li>
    </>
  );
}

// The place's photo, or an icon for its kind of place when there's none,
// with its number in the day on top.
export function Thumb({ place, number }) {
  return (
    <div className="thumb">
      {coverUrl(place) ? (
        <img src={coverUrl(place)} alt="" loading="lazy" />
      ) : (
        <span className="thumb-icon" aria-hidden="true">
          {categoryIcon(place.category)}
        </span>
      )}
      {number != null && <span className="thumb-number">{number}</span>}
    </div>
  );
}

// A day's start or end at your stay (see stays.js), shown around its stops.
function StayRow({ stay, label }) {
  return (
    <li className="stay-row">
      <span className="stay-icon" aria-hidden="true">
        🛏️
      </span>
      <span className="muted small">{label}</span>
      <strong className="small">{stay.name}</strong>
    </li>
  );
}

// Between two stops: travel time and distance along the real route, or an
// estimate when there's no route.
function Leg({ from, to, mode, leg }) {
  if (from.lat == null || to.lat == null) return null;
  if (leg?.steps) {
    // Public transport: total time, then one line per ride: badge in the
    // line's colour, what it is, and where to get on and off.
    return (
      <li className="leg transit-leg small">
        <span className="leg-line" aria-hidden="true" />
        <div className="transit-rides">
          <span className="muted">
            {formatDuration(leg.duration_s)}{" "}{t("by public transport")}
            {leg.transfers > 0 && ` · ${tn(leg.transfers, "{n} change", "{n} changes")}`}
          </span>
          {leg.steps.length === 0 && <span className="muted">{t("Walk the whole way")}</span>}
          {leg.steps.map((s, i) => (
            <div key={i} className="ride" title={s.title || s.line}>
              <span className="line-badge" style={{ "--line": s.color ?? "var(--muted)" }}>
                {TRANSIT_ICONS[s.mode] ?? "🚍"} {s.line}
              </span>
              <span>
                {t(TRANSIT_NAMES[s.mode] ?? "Transit")}
                {s.from && s.to && (
                  <span className="muted">
                    {" "}
                    · {s.from} → {s.to}
                  </span>
                )}
                {s.minutes > 0 && <span className="muted"> · {t("{n} min", { n: s.minutes })}</span>}
              </span>
            </div>
          ))}
        </div>
      </li>
    );
  }
  // No route (lines aren't set to "Routes", offline, or none exists): an
  // estimate from the straight-line distance, marked with "about".
  const guess = leg ? null : estimateTravel(from, to, mode);
  const text = leg
    ? `${travelText(mode, formatDuration(leg.duration_s))} · ${formatDistance(leg.distance_m / 1000)}`
    : `${t("about {travel}", { travel: travelText(mode, formatDuration(guess.seconds)) })} · ~${formatDistance(guess.km)}`;
  return (
    <li className="leg muted small">
      <span className="leg-line" aria-hidden="true" />
      {text}
    </li>
  );
}
