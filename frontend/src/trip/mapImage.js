// A real map (streets, names, water) as a picture, for the printed trip and
// the keepsake file: drawn once by MapLibre in a hidden box, from the same
// free vector tiles as the trip page, then copied out of its canvas. The
// sketch map's lines and pins are drawn on top (TripDocument), so the picture
// must cover exactly the sketch's area: `bounds` comes from sketchMap(), and
// both use the same projection (Web Mercator).
// Resolves to a JPEG data URL, or null when it can't be made (no WebGL, the
// tiles don't load in time): the document then keeps the plain sketch.
import { Map, setWorkerUrl } from "maplibre-gl";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url";
import { applyLanguage } from "../components/mapLabels.js";

// The light style: paper is white, whatever theme the app is in.
const STYLE = "https://tiles.openfreemap.org/styles/liberty";

export function renderMapImage({ bounds, width, height, lang = "en", timeout = 20000 }) {
  return new Promise((resolve) => {
    setWorkerUrl(workerUrl);
    const box = document.createElement("div");
    Object.assign(box.style, { position: "fixed", left: "-10000px", top: "0", width: `${width}px`, height: `${height}px` });
    document.body.appendChild(box);
    let map = null;
    let finished = false;
    const finish = (url) => {
      if (finished) return;
      finished = true;
      clearTimeout(timer);
      try {
        map?.remove();
      } catch {
        // already gone
      }
      box.remove();
      resolve(url);
    };
    const timer = setTimeout(() => finish(null), timeout);
    try {
      map = new Map({
        container: box,
        style: STYLE,
        bounds,
        fitBoundsOptions: { padding: 0 },
        interactive: false,
        attributionControl: false,
        fadeDuration: 0,
        pixelRatio: 2, // sharp on paper
        // Keeps the last frame readable after drawing (else the copy is blank).
        canvasContextAttributes: { preserveDrawingBuffer: true },
      });
    } catch {
      finish(null); // no WebGL here
      return;
    }
    map.once("load", () => {
      applyLanguage(map, lang);
      // "idle": every tile loaded and drawn, labels placed.
      map.once("idle", () => {
        try {
          finish(map.getCanvas().toDataURL("image/jpeg", 0.85));
        } catch {
          finish(null);
        }
      });
    });
  });
}
