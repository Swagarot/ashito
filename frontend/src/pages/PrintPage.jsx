import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router";
import { useAuth } from "../auth/context.js";
import { useTrip } from "../store/hooks.js";
import { refreshTrip } from "../store/store.js";
import { useLanguage, useRouteLines } from "../settings.js";
import { guessHomeCurrency, loadRates } from "../trip/currency.js";
import { dayRouteRequest, loadRoutes } from "../trip/routes.js";
import docCss from "../trip/trip-document.css?raw";
import { sketchMap } from "../trip/export.js";
import TripDocument from "../trip/TripDocument.jsx";
import { t } from "../i18n.js";

// /trips/<id>/print: the trip as a document.
// "Save as PDF" = the browser's own print dialog (every browser can print to
// PDF), so no PDF library is needed, nothing is generated on the server, and
// it works offline. The same document can be downloaded as the keepsake file.
export default function PrintPage() {
  const { tripId } = useParams();
  const trip = useTrip(tripId);
  const { user } = useAuth();
  const lang = useLanguage();
  const [rates, setRates] = useState(null);
  const [routes, setRoutes] = useState({});
  const [saving, setSaving] = useState(null); // keepsake progress text

  useEffect(() => {
    refreshTrip(tripId);
  }, [tripId]);

  const home = trip?.home_currency ?? guessHomeCurrency();
  useEffect(() => {
    loadRates(home).then((r) => setRates(r?.rates ?? null));
  }, [home]);

  // Routes (travel times, and the real path for the sketch map). Usually
  // already on the device from viewing the trip, so these cost nothing.
  const days = trip?.days;
  const lodgings = trip?.lodgings;
  const real = useRouteLines() === "real"; // like the trip page: real routes only when chosen
  useEffect(() => {
    if (!days || !real) return;
    let cancelled = false;
    loadRoutes(
      days.map((day) => dayRouteRequest(day, lang, lodgings ?? [])).filter(Boolean),
      (req, route) => route && !route.none && setRoutes((r) => ({ ...r, [req.dayId]: route })),
      () => cancelled,
    );
    return () => {
      cancelled = true;
    };
  }, [days, lodgings, lang, real]);
  const routeFor = useCallback((day) => (real ? (routes[day.id] ?? null) : null), [routes, real]);

  // A real map behind the sketch (trip/mapImage.js), redrawn when the area
  // changes. "making" until it's there; printing waits for it (a PDF made
  // before would have the plain sketch).
  const area = days ? sketchMap(days, lodgings ?? [], (d) => routeFor(d)?.geometry) : null;
  const areaKey = area ? JSON.stringify([area.bounds, area.width, area.height]) : null;
  const [mapImage, setMapImage] = useState({ key: null, url: null });
  useEffect(() => {
    if (!areaKey) return;
    let cancelled = false;
    const [bounds, width, height] = JSON.parse(areaKey);
    import("../trip/mapImage.js")
      .then(({ renderMapImage }) => renderMapImage({ bounds, width, height, lang }))
      .catch(() => null)
      .then((url) => !cancelled && setMapImage({ key: areaKey, url }));
    return () => {
      cancelled = true;
    };
  }, [areaKey, lang]);
  const mapReady = !areaKey || mapImage.key === areaKey;
  const mapUrl = mapReady ? mapImage.url : null;

  async function keepsake() {
    setSaving(t("Collecting photos…"));
    try {
      // Loaded only when needed: it brings React's HTML renderer (~150 kB).
      const { buildKeepsake, downloadFile, keepsakeFileName } = await import("../trip/keepsake.js");
      const html = await buildKeepsake(trip, {
        rates,
        routeFor,
        meId: user?.id,
        mapImage: mapUrl,
        onProgress: (done, total) => setSaving(t("Collecting photos {done}/{total}…", { done, total })),
      });
      downloadFile(keepsakeFileName(trip.name), html);
      setSaving(null);
    } catch (err) {
      setSaving(t("Couldn't make the file: {error}", { error: err.message }));
    }
  }

  if (!trip) {
    return (
      <main className="page">
        <p className="muted">{trip === null ? t("This trip doesn't exist.") : t("Loading…")}</p>
      </main>
    );
  }

  return (
    <main className="print-page">
      <style>{docCss}</style>
      <div className="print-toolbar">
        <Link to={`/trips/${trip.id}`}>{t("← Back to the trip")}</Link>
        <span className="grow" />
        <button className="primary" onClick={() => window.print()} disabled={!mapReady}>
          {mapReady ? t("Print / Save as PDF") : t("Drawing the map…")}
        </button>
        <button onClick={keepsake} disabled={saving?.endsWith("…")}>
          {t("Download keepsake")}
        </button>
        {saving && <span className="muted small">{saving}</span>}
      </div>
      <p className="muted small print-hint">
        {t("PDF: press \"Print / Save as PDF\" and choose \"Save as PDF\" as the printer. Keepsake: one .html file with everything inside, photos included; it opens in any browser, offline, forever.")}
      </p>
      <TripDocument trip={trip} rates={rates} routeFor={routeFor} meId={user?.id} mapImage={mapUrl} />
    </main>
  );
}
