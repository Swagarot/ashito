// The app's language: its own texts (i18n.js, locales/), and the names on
// the map, transit lines and stations, and place details.
// Stored on the device; changing it updates every open map at once.
import { useSyncExternalStore } from "react";

// Marks a text for translation (see i18n.js tk; i18n.js imports this file).
const tk = (text) => text;

export const LANGUAGES = {
  en: "English",
  he: "עברית",
  es: "Español",
  fr: "Français",
  de: "Deutsch",
  it: "Italiano",
  ja: "日本語",
  zh: "中文",
  ko: "한국어",
};

const KEY = "ashito.language";
const listeners = new Set();

function initial() {
  try {
    const saved = localStorage.getItem(KEY);
    if (saved && LANGUAGES[saved]) return saved;
  } catch {
    // storage blocked: fall through
  }
  // First visit: the browser's language if we offer it, else English.
  const browser = (typeof navigator !== "undefined" ? navigator.language : "en").slice(0, 2).toLowerCase();
  return LANGUAGES[browser] ? browser : "en";
}

let language = initial();

export function getLanguage() {
  return language;
}

export function setLanguage(value) {
  if (!LANGUAGES[value] || value === language) return;
  language = value;
  try {
    localStorage.setItem(KEY, value);
  } catch {
    // fine: applies until the page is reloaded
  }
  listeners.forEach((l) => l());
}

// Told when the language changes (i18n.js loads that language's texts).
export function onLanguage(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useLanguage() {
  return useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => listeners.delete(l);
    },
    getLanguage,
  );
}

// --- Colour theme ---------------------------------------------------------------
// "system" follows the device's light/dark setting. The chosen theme is written
// to <html data-theme="light|dark|dim">; index.css defines the colours for each,
// and the map switches to a matching style (BaseMap.jsx).
export const THEMES = { system: tk("System"), light: tk("Light"), dark: tk("Dark"), dim: tk("Dim") };

const THEME_KEY = "ashito.theme";
const themeListeners = new Set();
const darkQuery = typeof window !== "undefined" ? window.matchMedia("(prefers-color-scheme: dark)") : null;

function initialTheme() {
  try {
    const saved = localStorage.getItem(THEME_KEY);
    if (saved && THEMES[saved]) return saved;
  } catch {
    // fall through
  }
  return "system";
}

let theme = initialTheme();

// The theme actually shown: "system" resolved to light or dark.
export function effectiveTheme() {
  if (theme !== "system") return theme;
  return darkQuery?.matches ? "dark" : "light";
}

function applyTheme() {
  if (typeof document === "undefined") return;
  document.documentElement.dataset.theme = effectiveTheme();
  // The browser's own controls (scrollbars, date pickers) follow too.
  document.documentElement.style.colorScheme = effectiveTheme() === "light" ? "light" : "dark";
  themeListeners.forEach((l) => l());
}

export function setTheme(value) {
  if (!THEMES[value]) return;
  theme = value;
  try {
    localStorage.setItem(THEME_KEY, value);
  } catch {
    // applies until reload
  }
  applyTheme();
}

export function getTheme() {
  return theme;
}

// Re-renders when the theme (or, in "system" mode, the device setting) changes.
export function useTheme() {
  return useSyncExternalStore(
    (l) => {
      themeListeners.add(l);
      return () => themeListeners.delete(l);
    },
    () => `${theme}|${effectiveTheme()}`,
  );
}

darkQuery?.addEventListener("change", applyTheme);
applyTheme();

// --- Colour (the accent) -------------------------------------------------------------
// Teal (the default) or racing red, on top of any theme. Written to
// <html data-accent="red"> (nothing for teal); index.css has the values.
export const ACCENTS = { teal: tk("Teal"), red: tk("Red") };
// For things drawn outside CSS (the browser's bar colour, mini maps).
const ACCENT_HEX = { teal: "#0f6e6a", red: "#d93a26" };
const ACCENT_KEY = "ashito.accent";
const accentListeners = new Set();
let accent = (() => {
  try {
    const saved = localStorage.getItem(ACCENT_KEY);
    if (saved && ACCENTS[saved]) return saved;
  } catch {
    // fall through
  }
  return "teal";
})();

function applyAccent() {
  if (typeof document === "undefined") return;
  if (accent === "teal") delete document.documentElement.dataset.accent;
  else document.documentElement.dataset.accent = accent;
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", ACCENT_HEX[accent]);
  accentListeners.forEach((l) => l());
}

export function setAccent(value) {
  if (!ACCENTS[value]) return;
  accent = value;
  try {
    localStorage.setItem(ACCENT_KEY, value);
  } catch {
    // applies until reload
  }
  applyAccent();
}

export const getAccent = () => accent;
export const accentHex = () => ACCENT_HEX[accent];

export function useAccent() {
  return useSyncExternalStore(
    (l) => {
      accentListeners.add(l);
      return () => accentListeners.delete(l);
    },
    getAccent,
  );
}
applyAccent();

// Hebrew is written right to left: the panel and search bar sit on the right.
export const RTL_LANGUAGES = new Set(["he"]);

// --- Lines between stops on the map -----------------------------------------------
// "straight" (the default): a dashed straight line from stop to stop, with
// estimated times: instant, works offline, costs nothing. "real": the actual
// roads and transit rides, loaded from the server (trip/routes.js; the routing
// service allows a limited number a day). "off": no lines. Per device.
export const ROUTE_LINES = { off: tk("Off"), straight: tk("Straight"), real: tk("Routes") };

const LINES_KEY = "ashito.routeLines";
const linesListeners = new Set();
let routeLines = (() => {
  try {
    const saved = localStorage.getItem(LINES_KEY);
    if (saved && ROUTE_LINES[saved]) return saved;
  } catch {
    // fall through
  }
  return "straight";
})();

export function getRouteLines() {
  return routeLines;
}

export function setRouteLines(value) {
  if (!ROUTE_LINES[value] || value === routeLines) return;
  routeLines = value;
  try {
    localStorage.setItem(LINES_KEY, value);
  } catch {
    // applies until reload
  }
  linesListeners.forEach((l) => l());
}

export function useRouteLines() {
  return useSyncExternalStore(
    (l) => {
      linesListeners.add(l);
      return () => linesListeners.delete(l);
    },
    getRouteLines,
  );
}

// --- Tips -------------------------------------------------------------------------
// Small notes pointing at things a new user might miss (where the itinerary
// is, what the search bar does). Each goes away with "Got it"; the menu's
// "Show tips" turns them all off, or back on (showing every one again).
// Per device.
const TIPS_KEY = "ashito.tips"; // "off" = no tips
const SEEN_KEY = "ashito.tips.seen"; // ["menu", ...] dismissed ones
const tipsListeners = new Set();
let tips = (() => {
  try {
    return {
      on: localStorage.getItem(TIPS_KEY) !== "off",
      seen: JSON.parse(localStorage.getItem(SEEN_KEY) || "[]"),
    };
  } catch {
    return { on: true, seen: [] };
  }
})();

function saveTips(next) {
  tips = next;
  try {
    localStorage.setItem(TIPS_KEY, next.on ? "on" : "off");
    localStorage.setItem(SEEN_KEY, JSON.stringify(next.seen));
  } catch {
    // applies until reload
  }
  tipsListeners.forEach((l) => l());
}

export const setTipsOn = (on) => saveTips({ on, seen: on ? [] : tips.seen });
export const dismissTip = (id) => saveTips({ ...tips, seen: [...new Set([...tips.seen, id])] });

export function useTips() {
  return useSyncExternalStore(
    (l) => {
      tipsListeners.add(l);
      return () => tipsListeners.delete(l);
    },
    () => tips,
  );
}

// --- What's new ---------------------------------------------------------------------
// The newest version whose notes this device has seen (pages/WhatsNewPage.jsx).
// The menu shows a dot next to "What's new" until the newest one is seen.
const SEEN_RELEASE_KEY = "ashito.seenRelease";
const releaseListeners = new Set();
let seenRelease = (() => {
  try {
    return localStorage.getItem(SEEN_RELEASE_KEY);
  } catch {
    return null;
  }
})();

export function markReleasesSeen() {
  import("./releases.js").then(({ LATEST }) => {
    if (seenRelease === LATEST) return;
    seenRelease = LATEST;
    try {
      localStorage.setItem(SEEN_RELEASE_KEY, LATEST);
    } catch {
      // seen for this visit
    }
    releaseListeners.forEach((l) => l());
  });
}

export function useSeenRelease() {
  return useSyncExternalStore(
    (l) => {
      releaseListeners.add(l);
      return () => releaseListeners.delete(l);
    },
    () => seenRelease,
  );
}

