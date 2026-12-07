import { useState } from "react";
import { Link, useParams } from "react-router";
import { api } from "../api.js";
import { ErrorMessage } from "../components/common.jsx";

// /reset/<token>: the page a password reset mail links to. The link works
// once, for an hour; setting the password logs the account out everywhere.
export default function ResetPage() {
  const { token } = useParams();
  const [password, setPassword] = useState("");
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);

  async function submit(e) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      await api("/auth/reset", { method: "POST", body: { token, new_password: password } });
      setDone(true);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="auth-page">
      <h1>Ashito</h1>
      <div className="card auth-card">
        {done ? (
          <>
            <p>Your password is changed. Log in with the new one.</p>
            <Link className="button primary" to="/login">
              Log in
            </Link>
          </>
        ) : (
          <form className="form" onSubmit={submit}>
            <label>
              New password
              <input
                type="password"
                required
                minLength={8}
                maxLength={128}
                autoComplete="new-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </label>
            <p className="hint">At least 8 characters. You'll be logged out on every device.</p>
            <ErrorMessage error={error} />
            <button type="submit" className="primary" disabled={busy}>
              {busy ? "Please wait…" : "Set new password"}
            </button>
          </form>
        )}
      </div>
    </main>
  );
}
