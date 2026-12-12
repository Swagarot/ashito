import { dismissTip, useTips } from "../settings.js";
import { t } from "../i18n.js";

// A small note pointing at something (see settings.js, Tips). `id` names it
// for "Got it"; `when` = whether it applies right now. Only the first of a
// page's tips that applies is shown (`order`), so they don't pile up.
export default function Tip({ id, order = [id], when = true, className = "", children }) {
  const { on, seen } = useTips();
  if (!on || !when || seen.includes(id)) return null;
  const first = order.find((tip) => !seen.includes(tip));
  if (first !== id) return null;
  return (
    <div className={`tip ${className}`} role="note">
      <p>{children}</p>
      <button type="button" className="link" onClick={() => dismissTip(id)}>
        {t("Got it")}
      </button>
    </div>
  );
}
