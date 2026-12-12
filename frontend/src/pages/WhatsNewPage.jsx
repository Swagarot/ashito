import { useEffect } from "react";
import { Link } from "react-router";
import { formatDay } from "../dates.js";
import { t } from "../i18n.js";
import { RELEASES } from "../releases.js";
import { markReleasesSeen } from "../settings.js";

// /whats-new: what changed in each version (releases.js).
export default function WhatsNewPage() {
  useEffect(() => markReleasesSeen(), []);
  return (
    <main className="page whats-new">
      <Link to="/" className="back">
        {t("← All trips")}
      </Link>
      <h1>{t("What's new")}</h1>
      <p className="muted small">{t("The notes are in English.")}</p>
      {RELEASES.map((release) => (
        <section key={release.version} className="card release">
          <h2>
            Ashito {release.version} <span className="muted small">· {formatDay(release.date)}</span>
          </h2>
          <ul lang="en" dir="ltr">
            {release.notes.map((note) => (
              <li key={note}>{note}</li>
            ))}
          </ul>
        </section>
      ))}
    </main>
  );
}
