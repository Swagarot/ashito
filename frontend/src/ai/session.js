// What the trips page needs to know about the AI chat without loading it:
// whether AI is on, and whether a chat was going before a reload.
import { useEffect, useState } from "react";
import { api } from "../api.js";

const SESSION_KEY = "ashito.ai.newTripSession";

export function storedSession() {
  try {
    return localStorage.getItem(SESSION_KEY);
  } catch {
    return null;
  }
}

export function storeSession(id) {
  try {
    if (id) localStorage.setItem(SESSION_KEY, id);
    else localStorage.removeItem(SESSION_KEY);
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
