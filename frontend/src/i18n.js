// The app's texts in the chosen language (settings.js). English is written in
// the code itself and is the key: t("Add a stay") looks that sentence up in
// locales/<lang>.json and falls back to the English when there's no
// translation (a new text not translated yet still reads fine).
//   t("{n} of {total} days have stops", { n: 3, total: 9 })
// Only the chosen language's file is downloaded. Hebrew lays the whole page
// out right to left (<html dir="rtl">).
import { useSyncExternalStore } from "react";
import { getLanguage, onLanguage } from "./settings.js";

const files = import.meta.glob("./locales/*.json", { import: "default" });
export const RTL = new Set(["he", "ar"]);

let texts = {};
let ready = "en";
const listeners = new Set();

export async function loadLanguage(lang = getLanguage()) {
  const load = files[`./locales/${lang}.json`];
  let next = {};
  try {
    next = load ? await load() : {};
  } catch {
    // offline and never downloaded: English until it can be
  }
  if (lang !== getLanguage()) return; // changed again meanwhile
  texts = next;
  ready = lang;
  if (typeof document !== "undefined") {
    document.documentElement.lang = lang;
    document.documentElement.dir = RTL.has(lang) ? "rtl" : "ltr";
  }
  listeners.forEach((l) => l());
}

// Follow the setting from now on.
export function startI18n() {
  onLanguage(() => loadLanguage());
  return loadLanguage();
}

export function t(text, vars) {
  const out = texts[text] || text;
  return vars ? out.replace(/\{(\w+)\}/g, (all, key) => (key in vars ? String(vars[key]) : all)) : out;
}

// Marks a text kept in a table (tab names, travel modes...) for translation;
// it's translated where it's shown, with t(). Returns it unchanged.
export const tk = (text) => text;

// "1 day" / "3 days": the English singular or plural as the key.
export function tn(n, one, other, vars = {}) {
  return t(n === 1 ? one : other, { n, ...vars });
}

// The language whose texts are showing (re-render when it changes).
export function useUiLanguage() {
  return useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => listeners.delete(l);
    },
    () => ready,
  );
}
