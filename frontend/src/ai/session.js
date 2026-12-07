// What the pages need to know about the AI chat without loading it: whether
// AI is on, and which chat was going before a reload.
import { useEffect, useState, useSyncExternalStore } from "react";
import { api } from "../api.js";

// One remembered chat for planning new trips, and one per existing trip.
const sessionKey = (tripId) => (tripId ? `ashito.ai.trip.${tripId}` : "ashito.ai.newTripSession");

export function storedSession(tripId = null) {
  try {
    return localStorage.getItem(sessionKey(tripId));
  } catch {
    return null;
  }
}

export function storeSession(tripId, id) {
  try {
    if (id) localStorage.setItem(sessionKey(tripId), id);
    else localStorage.removeItem(sessionKey(tripId));
  } catch {
    // Not kept: the chat just starts fresh after a reload.
  }
}

export const hasStoredChat = () => Boolean(storedSession());

// Is AI set up on the server? Asked once per page load.
let statusPromise = null;
export function useAiStatus() {
  const [status, setStatus] = useState(null);
  useEffect(() => {
    statusPromise ??= api("/ai/status").catch(() => {
      statusPromise = null; // try again next time
      return { enabled: false };
    });
    let live = true;
    statusPromise.then((s) => live && setStatus(s));
    return () => {
      live = false;
    };
  }, []);
  return status;
}

// The models a chat can use: { default, models: [{ name, size }] }. More than
// one only with Ollama (what's installed on its server). Asked once per page load.
let modelsPromise = null;
export function useAiModels() {
  const [models, setModels] = useState(null);
  useEffect(() => {
    modelsPromise ??= api("/ai/models").catch(() => {
      modelsPromise = null; // try again next time
      return null;
    });
    let live = true;
    modelsPromise.then((m) => live && setModels(m));
    return () => {
      live = false;
    };
  }, []);
  return models;
}

// The model picked last on this device: new chats start with it.
const MODEL_KEY = "ashito.ai.model";

export function storedModel() {
  try {
    return localStorage.getItem(MODEL_KEY);
  } catch {
    return null;
  }
}

export function storeModel(name) {
  try {
    if (name) localStorage.setItem(MODEL_KEY, name);
    else localStorage.removeItem(MODEL_KEY);
  } catch {
    // Not remembered; fine.
  }
}

// Thinking on or off, as picked last on this device ("on" / "off"; nothing
// stored = the server's default).
const THINK_KEY = "ashito.ai.think";

export function storedThink() {
  try {
    const value = localStorage.getItem(THINK_KEY);
    return value === "on" ? true : value === "off" ? false : null;
  } catch {
    return null;
  }
}

export function storeThink(think) {
  try {
    localStorage.setItem(THINK_KEY, think ? "on" : "off");
  } catch {
    // Not remembered; fine.
  }
}

// Whether the trip page's AI panel was hidden on purpose (it's open by
// default on wide screens).
const PANEL_KEY = "ashito.ai.panel";

export function aiPanelHidden() {
  try {
    return localStorage.getItem(PANEL_KEY) === "hidden";
  } catch {
    return false;
  }
}

// Whether the map follows the AI while it works (zooms and pans to what it's
// doing). On unless turned off; remembered on this device, shared by every
// open map and chat.
const FOLLOW_KEY = "ashito.ai.follow";
const followListeners = new Set();
let follow = (() => {
  try {
    return localStorage.getItem(FOLLOW_KEY) !== "off";
  } catch {
    return true;
  }
})();

export function setAiFollow(value) {
  follow = Boolean(value);
  try {
    if (follow) localStorage.removeItem(FOLLOW_KEY);
    else localStorage.setItem(FOLLOW_KEY, "off");
  } catch {
    // Not remembered; fine.
  }
  followListeners.forEach((listener) => listener());
}

export function useAiFollow() {
  return useSyncExternalStore(
    (listener) => {
      followListeners.add(listener);
      return () => followListeners.delete(listener);
    },
    () => follow,
  );
}

export function setAiPanelHidden(hidden) {
  try {
    if (hidden) localStorage.setItem(PANEL_KEY, "hidden");
    else localStorage.removeItem(PANEL_KEY);
  } catch {
    // Not remembered; fine.
  }
}
