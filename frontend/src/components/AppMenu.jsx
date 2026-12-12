import { useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";
import { useAuth } from "../auth/context.js";
import {
  getTheme,
  LANGUAGES,
  setLanguage,
  setTheme,
  setTipsOn,
  THEMES,
  useLanguage,
  useTheme,
  useTips,
} from "../settings.js";
import { useSyncStatus } from "../store/hooks.js";

// "Change password" in the menu: opens a small form. Changing it logs out
// your other devices; this one stays in.
function ChangePassword() {
  const [open, setOpen] = useState(false);
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [state, setState] = useState(null); // null | "busy" | "done" | an error message

  async function submit(e) {
    e.preventDefault();
    setState("busy");
    try {
      await api("/auth/password", { method: "POST", body: { current_password: current, new_password: next } });
      setCurrent("");
      setNext("");
      setState("done");
    } catch (err) {
      setState(err.message || "Couldn't change the password.");
    }
  }

  if (!open) {
    return (
      <button className="menu-item" onClick={() => setOpen(true)}>
        <span aria-hidden="true">🔑</span> Change password
      </button>
    );
  }
  return (
    <form className="menu-item menu-password" onSubmit={submit}>
      <input
        type="password"
        required
        placeholder="Current password"
        aria-label="Current password"
        autoComplete="current-password"
        value={current}
        onChange={(e) => setCurrent(e.target.value)}
      />
      <input
        type="password"
        required
        minLength={8}
        maxLength={128}
        placeholder="New password (8+ characters)"
        aria-label="New password"
        autoComplete="new-password"
        value={next}
        onChange={(e) => setNext(e.target.value)}
      />
      {state === "done" && <p className="hint" role="status">Changed. Your other devices were logged out.</p>}
      {state && state !== "busy" && state !== "done" && <p className="error" role="alert">{state}</p>}
      <span className="menu-password-actions">
        <button type="submit" className="primary" disabled={state === "busy"}>
          {state === "busy" ? "Please wait…" : "Change"}
        </button>
        <button type="button" className="link" onClick={() => (setOpen(false), setState(null))}>
          Close
        </button>
      </span>
    </form>
  );
}

// The app-wide settings, in one place: shown at the bottom of the trip page's
// drawer, and in the header menu on the other pages.
export default function AppMenu({ onNavigate }) {
  const { user, logout, logoutEverywhere } = useAuth();
  const { pending } = useSyncStatus();
  const language = useLanguage();
  useTheme(); // re-render when the theme changes
  const theme = getTheme();
  const tips = useTips();

  // Logging out wipes this device's copy, including changes not yet synced.
  const confirmLogout = (end = logout) => {
    if (pending === 0 || window.confirm(`${pending} change(s) haven't synced yet and will be lost. Log out anyway?`)) {
      end();
    }
  };

  return (
    <div className="app-menu">
      <Link to="/" className="menu-item" onClick={onNavigate}>
        <span aria-hidden="true">🗺️</span> All trips
      </Link>
      <label className="menu-item">
        <span aria-hidden="true">🌐</span>
        <span className="menu-label">Names on the map</span>
        <select value={language} onChange={(e) => setLanguage(e.target.value)} aria-label="Language for map and place names">
          {Object.entries(LANGUAGES).map(([code, name]) => (
            <option key={code} value={code}>
              {name}
            </option>
          ))}
        </select>
      </label>
      <div className="menu-item">
        <span aria-hidden="true">🎨</span>
        <span className="menu-label">Theme</span>
        <div className="segmented" role="radiogroup" aria-label="Theme">
          {Object.entries(THEMES).map(([value, name]) => (
            <button key={value} role="radio" aria-checked={theme === value} onClick={() => setTheme(value)}>
              {name}
            </button>
          ))}
        </div>
      </div>
      <label className="menu-item" title="Small notes that point out where things are">
        <span aria-hidden="true">💡</span>
        <span className="menu-label">Show tips</span>
        <input type="checkbox" checked={tips.on} onChange={(e) => setTipsOn(e.target.checked)} />
      </label>
      {user && (
        <div className="menu-item menu-account">
          <span aria-hidden="true">👤</span>
          <span className="menu-label muted small">{user.email}</span>
          <button className="link" onClick={() => confirmLogout()}>
            Log out
          </button>
        </div>
      )}
      {user && <ChangePassword />}
      {user && (
        // E.g. a lost phone: ends the login on every device, this one too.
        <button className="menu-item" onClick={() => confirmLogout(logoutEverywhere)}>
          <span aria-hidden="true">🔒</span> Log out on all devices
        </button>
      )}
      {/* Set when the image is built (APP_VERSION): 0.0.1, or main-<commit>. */}
      <p className="menu-version muted small">Ashito {import.meta.env.VITE_APP_VERSION || "dev"}</p>
    </div>
  );
}
