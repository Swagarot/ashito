// Straight-line ("as the crow flies") distance between two points on Earth,
// with the haversine formula. Used between stops when no route is known
// (offline, or before the routing service has answered).
import { t } from "./i18n.js";
export function distanceKm(a, b) {
  const rad = (deg) => (deg * Math.PI) / 180;
  const dLat = rad(b.lat - a.lat);
  const dLng = rad(b.lng - a.lng);
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(rad(a.lat)) * Math.cos(rad(b.lat)) * Math.sin(dLng / 2) ** 2;
  return 2 * 6371 * Math.asin(Math.sqrt(h));
}

export function formatDistance(km) {
  if (km < 1) return t("{n} m", { n: Math.round((km * 1000) / 10) * 10 });
  return t("{n} km", { n: km < 10 ? km.toFixed(1) : Math.round(km) });
}

export function formatDuration(seconds) {
  const minutes = Math.max(1, Math.round(seconds / 60));
  if (minutes < 60) return t("{n} min", { n: minutes });
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return m ? t("{h} h {m} min", { h, m }) : t("{h} h", { h });
}

// The middle of a set of points: where place search should look first.
export function centerOf(points) {
  if (points.length === 0) return null;
  const lat = points.reduce((sum, p) => sum + p.lat, 0) / points.length;
  const lng = points.reduce((sum, p) => sum + p.lng, 0) / points.length;
  return { lat, lng };
}

// A rough travel time between two points without asking a routing service:
// the straight-line distance, stretched for real streets, at a typical speed
// in a city. Good enough to see whether a day fits; "Routes" gives real ones.
const DETOUR = 1.3;
const SPEED_KMH = { walk: 4.5, bike: 14, drive: 25, transit: 16 };
const WAIT_MIN = { transit: 6, drive: 3 }; // waiting for a ride; parking

export function estimateTravel(from, to, mode = "walk") {
  const km = distanceKm(from, to) * DETOUR;
  const seconds = (km / (SPEED_KMH[mode] ?? SPEED_KMH.walk)) * 3600 + (km > 0.3 ? (WAIT_MIN[mode] ?? 0) * 60 : 0);
  return { km, seconds };
}
