import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { api } from "../api.js";
import { useAuth } from "../auth/context.js";
import { ErrorMessage } from "../components/common.jsx";
import { refreshList, refreshTrip } from "../store/store.js";
import { useStore } from "../store/hooks.js";
import { t, tk } from "../i18n.js";
import { getLanguage } from "../settings.js";

// Who's on the trip, and (for the owner) inviting people and managing them.
// These talk to the server directly instead of going through the offline
// queue: an invite link or a role change only means something once the server
// has it, so they simply need a connection.
const ROLE_TEXT = { owner: tk("Owner"), editor: tk("Can edit"), viewer: tk("Can view") }; // translated when shown

export default function SharePanel({ trip, onClose }) {
  const { user } = useAuth();
  const { online } = useStore();
  const navigate = useNavigate();
  const [link, setLink] = useState(null); // { url, role, expires_at }
  const [inviteRole, setInviteRole] = useState("editor");
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const isOwner = trip.role === "owner";
  const members = trip.members ?? [];

  async function run(action) {
    setError(null);
    setBusy(true);
    try {
      await action();
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  const makeLink = () =>
    run(async () => {
      const res = await api(`/trips/${trip.id}/invites`, { method: "POST", body: { role: inviteRole } });
      setLink({ ...res, url: `${window.location.origin}/join/${res.token}` });
      setCopied(false);
    });

  async function copy() {
    try {
      await navigator.clipboard.writeText(link.url);
      setCopied(true);
    } catch {
      // No clipboard access (http, old browser): the link is selectable below.
    }
  }

  const cancelLinks = () =>
    run(async () => {
      if (!window.confirm(t("Cancel every invite link made so far? People already on the trip stay."))) return;
      await api(`/trips/${trip.id}/invites/reset`, { method: "POST" });
      setLink(null);
    });

  const changeRole = (member, role) =>
    run(async () => {
      await api(`/trips/${trip.id}/members/${member.user_id}`, { method: "PATCH", body: { role } });
      await refreshTrip(trip.id);
    });

  const remove = (member) =>
    run(async () => {
      if (!window.confirm(t("Remove {name} from this trip?", { name: member.email }))) return;
      await api(`/trips/${trip.id}/members/${member.user_id}`, { method: "DELETE" });
      await refreshTrip(trip.id);
    });

  const leave = () =>
    run(async () => {
      if (!window.confirm(t("Leave “{name}”? You'll need a new invite to come back.", { name: trip.name }))) return;
      await api(`/trips/${trip.id}/members/${user.id}`, { method: "DELETE" });
      await refreshList();
      navigate("/");
    });

  return (
    <div className="tab-body share-panel">
      <div className="panel-row">
        <h2>{t("Share & export")}</h2>
        <button onClick={onClose}>{t("Done")}</button>
      </div>
      <div className="export-links">
        <Link className="button" to={`/trips/${trip.id}/print`}>
          {t("📄 PDF / print")}
        </Link>
        <Link className="button" to={`/trips/${trip.id}/print`}>
          {t("💾 Keepsake file")}
        </Link>
      </div>
      <p className="muted small">
        {t("Both open the printable trip: print it or save it as a PDF, or download it as one HTML file with all the photos inside, to keep forever.")}
      </p>

      <h3>{t("People")}</h3>
      {!online && <p className="muted small">{t("Sharing needs a connection.")}</p>}

      <ul className="member-list">
        {members.map((m) => (
          <li key={m.user_id}>
            <span className="member-name">
              {m.email}
              {m.user_id === user?.id && <span className="muted small">{" "}{t("(you)")}</span>}
            </span>
            {isOwner && m.role !== "owner" ? (
              <span className="member-actions">
                <select
                  aria-label={t("Role of {name}", { name: m.email })}
                  value={m.role}
                  disabled={busy || !online}
                  onChange={(e) => changeRole(m, e.target.value)}
                >
                  <option value="editor">{t("Can edit")}</option>
                  <option value="viewer">{t("Can view")}</option>
                </select>
                <button className="danger link" disabled={busy || !online} onClick={() => remove(m)}>
                  {t("Remove")}
                </button>
              </span>
            ) : (
              <span className="muted small">{t(ROLE_TEXT[m.role])}</span>
            )}
          </li>
        ))}
      </ul>

      {isOwner ? (
        <div className="invite">
          <h3>{t("Invite people")}</h3>
          <p className="muted small">
            {t("Anyone who opens the link while logged in joins the trip. It works for 7 days; send it only to people you mean to invite.")}
          </p>
          <div className="form-actions">
            <select aria-label={t("Invite as")} value={inviteRole} onChange={(e) => setInviteRole(e.target.value)}>
              <option value="editor">{t("Can edit")}</option>
              <option value="viewer">{t("Can view")}</option>
            </select>
            <button className="primary" disabled={busy || !online} onClick={makeLink}>
              {t("Create invite link")}
            </button>
          </div>
          {link && (
            <div className="invite-link">
              <input readOnly value={link.url} aria-label={t("Invite link")} onFocus={(e) => e.target.select()} />
              <button onClick={copy}>{copied ? t("Copied") : t("Copy")}</button>
              <p className="muted small">
                {t(ROLE_TEXT[link.role])} ·{" "}
                {t("expires {date}", { date: new Date(link.expires_at).toLocaleDateString(getLanguage()) })}
              </p>
            </div>
          )}
          <button className="link small" disabled={busy || !online} onClick={cancelLinks}>
            {t("Cancel all invite links")}
          </button>
        </div>
      ) : (
        <button className="danger link" disabled={busy || !online} onClick={leave}>
          {t("Leave this trip")}
        </button>
      )}
      <ErrorMessage error={error} />
    </div>
  );
}
