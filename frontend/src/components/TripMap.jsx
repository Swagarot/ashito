import { Fragment, useEffect, useMemo, useRef } from "react";
import L from "leaflet";
import { MapContainer, Marker, Polyline, Tooltip, useMap, ZoomControl } from "react-leaflet";
import { dayColor } from "../colors.js";
import { distanceKm } from "../geo.js";
import { effectiveTheme, useRouteLines, useTheme } from "../settings.js";
import { dayPoints } from "../trip/stays.js";
import { useAiFollow } from "../ai/session.js";
import { useTripView } from "../trip/context.js";
import BaseMap from "./BaseMap.jsx";
import { aiCursor, ghostPin, pin } from "./map.js";
import { t } from "../i18n.js";

// The part of the map you can actually see, as Leaflet fit padding: the
// search bar covers the top; the drawer covers one side and the AI panel the
// other (desktop), or the bottom sheet covers the lower part (phone).
function visiblePadding({ drawerOpen, side, aiPanel }) {
  const desktop = window.matchMedia("(min-width: 900px)").matches;
  if (!desktop) {
    return { paddingTopLeft: [30, 90], paddingBottomRight: [30, window.innerHeight * (drawerOpen ? 0.5 : 0.18)] };
  }
  const drawer = drawerOpen ? 440 : 0;
  const chat = aiPanel ? 380 : 0;
  return {
    paddingTopLeft: [(side === "left" ? drawer : chat) + 40, 90],
    paddingBottomRight: [(side === "right" ? drawer : chat) + 40, 40],
  };
}

// One point becomes a small box around it, so the same padding logic applies.
const around = ([lat, lng], d) => [[lat - d, lng - d], [lat + d, lng + d]];

// Zooms the map to fit `points` whenever the set of points changes (not on
// every render, so it doesn't fight the user's own panning). With no points,
// shows the trip's destination ("Where to?"), else the whole world. Paused
// while the AI works (AiCamera moves the map then); when it's done, the
// whole trip is framed once.
function FitTo({ points, fallback, paused }) {
  const map = useMap();
  const view = useTripView();
  // Refit only when the pins change, not when the drawer opens or closes (the
  // map jumping around then would be annoying); the padding just uses the
  // drawer's state at that moment.
  const key = points.map((p) => p.join(",")).join("|") + `#${fallback?.join(",")}#${paused}`;
  useEffect(() => {
    if (paused) return;
    const padding = visiblePadding(view);
    if (points.length === 1) map.fitBounds(around(points[0], 0.006), { ...padding, maxZoom: 14 });
    else if (points.length > 1) map.fitBounds(points, { ...padding, maxZoom: 15 });
    else if (fallback) {
      const spread = 360 / 2 ** fallback[2]; // roughly what that zoom level shows
      map.fitBounds(around(fallback, spread / 2), padding);
    } else map.fitBounds(WORLD_VIEW);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `key` is the points' content
  }, [key, map]);
  return null;
}

// While the AI works, keep what it's working on in view: the place it's at
// and the places its last search found. The map only moves when some of that
// is outside the visible part (not on every step, or it would never sit
// still), never closer than street level, and not for a while after you've
// moved the map yourself.
const AI_MAX_ZOOM = 14;
const HANDS_OFF_MS = 8000;
const ZOOMED_OUT_BY = 3; // zoom levels further out than the work needs before it zooms in

function AiCamera({ ai }) {
  const map = useMap();
  const view = useTripView();
  const follow = useAiFollow(); // the "Follow" toggle in the AI panel
  const touchedAt = useRef(0);
  useEffect(() => {
    const el = map.getContainer();
    const mark = () => {
      touchedAt.current = Date.now();
    };
    el.addEventListener("pointerdown", mark);
    el.addEventListener("wheel", mark, { passive: true });
    return () => {
      el.removeEventListener("pointerdown", mark);
      el.removeEventListener("wheel", mark);
    };
  }, [map]);

  // The place it's working on and the search results near it.
  const focus = [...(ai?.cursor ? [ai.cursor] : []), ...(ai?.ghosts ?? [])].map((p) => [p.lat, p.lng]);
  const key = focus.map(([lat, lng]) => `${lat.toFixed(4)},${lng.toFixed(4)}`).join("|");
  useEffect(() => {
    if (!follow || !focus.length) return;
    // A short wait: several updates often arrive together.
    const timer = setTimeout(() => {
      if (Date.now() - touchedAt.current < HANDS_OFF_MS) return;
      const padding = visiblePadding(view);
      const size = map.getSize();
      const inView = ([lat, lng]) => {
        const p = map.latLngToContainerPoint([lat, lng]);
        return (
          p.x >= padding.paddingTopLeft[0] && p.y >= padding.paddingTopLeft[1] &&
          p.x <= size.x - padding.paddingBottomRight[0] && p.y <= size.y - padding.paddingBottomRight[1]
        );
      };
      // One point: show the area around it (a city block would lose the context).
      const target = L.latLngBounds(focus.length === 1 ? around(focus[0], 0.04) : focus);
      const room = L.point(
        padding.paddingTopLeft[0] + padding.paddingBottomRight[0],
        padding.paddingTopLeft[1] + padding.paddingBottomRight[1],
      );
      const wanted = Math.min(map.getBoundsZoom(target, false, room), AI_MAX_ZOOM);
      // Move when something is out of view, or when the map is so far out
      // (the whole world) that you can't see what it's doing.
      if (focus.every(inView) && map.getZoom() >= wanted - ZOOMED_OUT_BY) return;
      map.flyToBounds(target, { ...padding, maxZoom: AI_MAX_ZOOM, duration: 0.9 });
    }, 400);
    return () => clearTimeout(timer);
    // `follow`: turning it back on catches up at once.
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `key` is the focus points' content
  }, [key, map, follow]);
  return null;
}

// Inhabited latitudes; the map can't be dragged past the poles (the grey
// "nothing" above and below the world).
const WORLD_VIEW = [[-50, -170], [72, 170]];
const WORLD_EDGES = [[-85, -200], [85, 200]];

// All stops with coordinates: one colour per day, numbered in visiting order,
// lines between them. Plus, while searching, the results as small grey pins.
export default function TripMap({ days, trip }) {
  const { highlight, focus, preview, routeFor, side, ai } = useTripView();
  // Rows the AI just wrote glow (refs are id prefixes, see ai/chat.js).
  const glowing = (id) => Boolean(ai?.touched.some((ref) => id.startsWith(ref)));
  const aiWorking = Boolean(ai?.cursor || ai?.ghosts.length);
  const lines = useRouteLines(); // "off" | "straight" | "real" (settings.js)
  useTheme(); // redraw lines when the theme changes
  const dark = effectiveTheme() !== "light";
  // Route lines get a light outline ("casing") underneath, like Google Maps:
  // agencies' line colours can be very dark (Tokyo's Oedo line is navy) and
  // would vanish on the dark map styles. Walking dots: light grey on dark maps.
  const casing = { color: dark ? "#e8eaed" : "#ffffff", opacity: dark ? 0.55 : 0.9 };
  const walkColor = dark ? "#c4c7cc" : "#6b675f";

  const routes = useMemo(
    () =>
      days.map((day, index) => ({
        day,
        color: dayColor(index),
        stops: day.stops.filter((s) => s.lat != null),
        // The whole route including the stay it starts/ends at (stays.js).
        points: dayPoints(day, trip.lodgings ?? []),
      })),
    [days, trip.lodgings],
  );
  const stopPoints = routes.flatMap((r) => r.stops.map((s) => [s.lat, s.lng]));
  // While searching: the picked result, else all results.
  const picked = preview?.results.find((r) => r.osm_ref === preview.selectedRef);
  const previewPoints = picked ? [[picked.lat, picked.lng]] : (preview?.results.map((r) => [r.lat, r.lng]) ?? []);

  return (
    <MapContainer
      center={[30, 10]}
      zoom={3}
      // Not 2: the world is then narrower than a wide screen, and zooming
      // back in from it made the route lines jump up for a moment. Level 3
      // still shows whole continents.
      minZoom={3}
      maxBounds={WORLD_EDGES}
      maxBoundsViscosity={1}
      className="map"
      scrollWheelZoom
      zoomControl={false}
    >
      {/* +/- on the side away from the search bar and drawer (Leaflet's
          default top-left is under the search bar). key: Leaflet only reads
          the position once, so remount it when the side flips (Hebrew). */}
      <ZoomControl key={side} position={side === "right" ? "topleft" : "topright"} />
      <BaseMap />
      {/* While searching, fit the results; otherwise the trip's stops; otherwise its destination. */}
      <FitTo
        paused={aiWorking}
        points={previewPoints.length ? previewPoints : stopPoints}
        fallback={trip.dest_lat != null ? [trip.dest_lat, trip.dest_lng, trip.dest_zoom ?? 10] : null}
      />

      {routes.map(({ day, color, stops, points }) => (
        <Fragment key={day.id}>
          {/* The real route when loaded, else dashed straight lines. Different
              keys on purpose: Leaflet keeps a line's old dash pattern when only
              its style changes, so the route must be a new line, not an update. */}
          {routeFor(day)?.parts ? (
            // Transit: each part separately. Rides in the line's own colour,
            // walks as dots, legs without a journey as dashed straight lines.
            routeFor(day).parts.map((part, i) =>
              part.mode === "WALK" ? (
                <Polyline
                  key={`part-${i}-walk`}
                  positions={part.points}
                  pathOptions={{ color: walkColor, weight: 3, opacity: 0.9, dashArray: "1 6", lineCap: "round" }}
                />
              ) : part.mode === "NONE" ? (
                <Polyline
                  key={`part-${i}-none`}
                  positions={part.points}
                  pathOptions={{ color, weight: 3, opacity: 0.7, dashArray: "6 6" }}
                />
              ) : (
                <Fragment key={`part-${i}-ride`}>
                  <Polyline positions={part.points} pathOptions={{ ...casing, weight: 10 }} />
                  <Polyline positions={part.points} pathOptions={{ color: part.color ?? color, weight: 6, opacity: 0.95 }} />
                </Fragment>
              ),
            )
          ) : routeFor(day) ? (
            <>
              <Polyline key="route-casing" positions={routeFor(day).geometry} pathOptions={{ ...casing, weight: 9 }} />
              <Polyline key="route" positions={routeFor(day).geometry} pathOptions={{ color, weight: 5, opacity: 0.9 }} />
              {/* The route starts at the road nearest each stop. Where that's
                  more than ~30 m away (an airport, a big park), a dotted
                  straight line shows the walk from the pin to the road. */}
              {points.map((stop, i) => {
                const joined = routeFor(day).snapped?.[i];
                if (!joined || distanceKm(stop, { lat: joined[0], lng: joined[1] }) < 0.03) return null;
                return (
                  <Polyline
                    key={`walk-to-road-${stop.kind}-${stop.id}`}
                    positions={[[stop.lat, stop.lng], joined]}
                    pathOptions={{ color: walkColor, weight: 3, opacity: 0.9, dashArray: "1 7", lineCap: "round" }}
                  />
                );
              })}
            </>
          ) : (
            lines !== "off" && points.length > 1 && (
              <Polyline
                key="straight"
                positions={points.map((s) => [s.lat, s.lng])}
                pathOptions={{ color, weight: 3, opacity: 0.6, dashArray: "6 6" }}
              />
            )
          )}
          {stops.map((stop) => (
            <Marker
              key={stop.id}
              position={[stop.lat, stop.lng]}
              icon={pin(day.stops.indexOf(stop) + 1, color, {
                highlighted: highlight === stop.id,
                glow: glowing(stop.id),
              })}
              zIndexOffset={highlight === stop.id ? 1000 : 0}
              eventHandlers={{ click: () => focus(stop.id) }}
            >
              <Tooltip direction="top" offset={[0, -14]}>
                {stop.time ? `${stop.time} · ` : ""}
                {stop.name}
              </Tooltip>
            </Marker>
          ))}
        </Fragment>
      ))}

      {/* Where you're staying: one 🛏 pin per stay. */}
      {(trip.lodgings ?? [])
        .filter((s) => s.lat != null)
        .map((stay) => (
          <Marker
            key={stay.id}
            position={[stay.lat, stay.lng]}
            icon={pin("🛏", "#3b3f46", { glow: glowing(stay.id) })}
            zIndexOffset={800}
          >
            <Tooltip direction="top" offset={[0, -14]}>
              {t("Stay: {name}", { name: stay.name })}
            </Tooltip>
          </Marker>
        ))}

      {/* Saved ideas: hollow pins, not yet part of any day. */}
      {(trip.ideas ?? [])
        .filter((i) => i.lat != null)
        .map((idea) => (
          <Marker
            key={idea.id}
            position={[idea.lat, idea.lng]}
            icon={pin("★", "#8a8577", { highlighted: highlight === idea.id, hollow: true, glow: glowing(idea.id) })}
            eventHandlers={{ click: () => focus(idea.id) }}
          >
            <Tooltip direction="top" offset={[0, -14]}>
              {t("Idea: {name}", { name: idea.name })}
            </Tooltip>
          </Marker>
        ))}

      {/* What the AI is doing: the places its last search found, and where
          it's working now. */}
      {ai?.ghosts.map((g, i) => (
        <Marker key={`ghost-${i}-${g.lat}-${g.lng}`} position={[g.lat, g.lng]} icon={ghostPin()} zIndexOffset={400}>
          <Tooltip direction="top" offset={[0, -8]}>
            {g.name}
          </Tooltip>
        </Marker>
      ))}
      {ai?.cursor && (
        <Marker
          position={[ai.cursor.lat, ai.cursor.lng]}
          icon={aiCursor(ai.cursor.label)}
          interactive={false}
          zIndexOffset={3000}
        />
      )}
      <AiCamera ai={ai} />

      {preview?.results.map((r) => {
        const selected = preview.selectedRef === r.osm_ref;
        return (
          <Marker
            key={r.osm_ref}
            position={[r.lat, r.lng]}
            icon={pin("", selected ? "var(--accent)" : "#6b675f", { small: !selected, highlighted: selected })}
            zIndexOffset={selected ? 2000 : 500}
          >
            <Tooltip direction="top" offset={[0, -8]}>
              {r.name}
            </Tooltip>
          </Marker>
        );
      })}
    </MapContainer>
  );
}
