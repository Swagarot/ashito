import { useEffect, useState } from "react";
import { Navigate, useLocation } from "react-router";
import { api } from "../api.js";
import { useAuth } from "../auth/context.js";
import { ErrorMessage } from "../components/common.jsx";
import { t } from "../i18n.js";
import { LANGUAGES, setLanguage, useLanguage } from "../settings.js";
import { LogoMark, Wordmark } from "../components/Logo.jsx";

export default function LoginPage() {
  const language = useLanguage();
  const { user, login, register } = useAuth();
  const [mode, setMode] = useState("login"); // "login" | "register" | "forgot"
  const [canReset, setCanReset] = useState(false); // the server can mail reset links (SMTP set up)
  const [mailed, setMailed] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const from = useLocation().state?.from;
  // Came from a trip invite link: that link also lets you sign up when the
  // server's sign-up is closed (ALLOW_REGISTRATION).
  const invite = from?.match(/^\/join\/([^/]+)$/)?.[1];
  // null = still asking (or offline): show the tab, the server decides.
  const [signupOpen, setSignupOpen] = useState(null);

  useEffect(() => {
    api("/auth/signup")
      .then((res) => {
        setSignupOpen(res.open);
        setCanReset(Boolean(res.reset));
      })
      .catch(() => {});
  }, []);

  // Already logged in (or just succeeded): back to where you were going (an
  // invite link), else the trip list.
  if (user) return <Navigate to={from ?? "/"} replace />;

  const canRegister = signupOpen !== false || Boolean(invite);
  const isRegister = mode === "register" && canRegister;

  async function submit(e) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      if (mode === "forgot") {
        await api("/auth/forgot", { method: "POST", body: { email: email.trim() } });
        setMailed(true);
      } else if (isRegister) await register(email.trim(), password, invite);
      else await login(email.trim(), password);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="auth-page">
      <LogoMark size={76} className="logo-mark brand-mark" />
      <h1 className="auth-title">
        <Wordmark />
      </h1>
      <p className="logo-sub" lang="ja" aria-hidden="true">
        足跡 · FOOTPRINTS
      </p>
      <p className="muted">{t("Plan trips day by day.")}</p>

      <div className="card auth-card">
        {mode === "forgot" ? (
          <p className="hint">{t("Enter your account's email and we'll send a link to choose a new password.")}</p>
        ) : canRegister ? (
          <div className="tabs" role="tablist">
            <button role="tab" aria-selected={!isRegister} onClick={() => setMode("login")}>
              {t("Log in")}
            </button>
            <button role="tab" aria-selected={isRegister} onClick={() => setMode("register")}>
              {t("Create account")}
            </button>
          </div>
        ) : (
          <p className="hint">{t("New here? Ask the server's owner for a trip invite link to create an account.")}</p>
        )}

        <form className="form" onSubmit={submit}>
          <label>
            {t("Email")}
            <input
              type="email"
              required
              autoComplete="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </label>
          {mode !== "forgot" && (
            <label>
              {t("Password")}
              <input
                type="password"
                required
                minLength={isRegister ? 8 : undefined}
                maxLength={128}
                // Tells password managers which kind of form this is.
                autoComplete={isRegister ? "new-password" : "current-password"}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </label>
          )}
          {isRegister && <p className="hint">{t("At least 8 characters.")}</p>}
          {/* The same message whether or not the account exists. */}
          {mailed && mode === "forgot" && (
            <p className="hint" role="status">
              {t("If there's an account with that email, a link is on its way. It works for an hour.")}
            </p>
          )}
          <ErrorMessage error={error} />
          <button type="submit" className="primary" disabled={busy || (mode === "forgot" && mailed)}>
            {busy ? t("Please wait…") : mode === "forgot" ? t("Send the link") : isRegister ? t("Create account") : t("Log in")}
          </button>
          {canReset && mode === "login" && (
            <button type="button" className="link" onClick={() => (setError(null), setMode("forgot"))}>
              {t("Forgot password?")}
            </button>
          )}
          {mode === "forgot" && (
            <button type="button" className="link" onClick={() => (setError(null), setMailed(false), setMode("login"))}>
              {t("Back to log in")}
            </button>
          )}
        </form>
      </div>
      {/* Before logging in there's no menu, so the language is chosen here. */}
      <label className="login-language">
        <span aria-hidden="true">🌐</span>
        <select value={language} onChange={(e) => setLanguage(e.target.value)} aria-label={t("Language")}>
          {Object.entries(LANGUAGES).map(([code, name]) => (
            <option key={code} value={code}>
              {name}
            </option>
          ))}
        </select>
      </label>
    </main>
  );
}
