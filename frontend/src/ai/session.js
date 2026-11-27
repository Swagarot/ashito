// What the pages need to know about the AI chat without loading it: whether
// AI is on, and which chat was going before a reload.
import { useEffect, useState } from "react";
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

export function setAiPanelHidden(hidden) {
  try {
    if (hidden) localStorage.setItem(PANEL_KEY, "hidden");
    else localStorage.removeItem(PANEL_KEY);
  } catch {
    // Not remembered; fine.
  }
}
