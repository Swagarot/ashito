import { t } from "./i18n.js";
import { getLanguage } from "./settings.js";

// The API sends plain dates as "2027-04-01". new Date("2027-04-01") would
// read that as midnight UTC, which is still the previous day in timezones
// west of UTC. Building the date from its parts keeps it in local time.
function parse(iso) {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y, m - 1, d);
}

// Dates in the app's language ("Mon 15 Feb", "ב׳, 15 בפבר׳").
const formats = {};
function format(kind) {
  const lang = getLanguage();
  const key = `${lang}|${kind}`;
  formats[key] ??= new Intl.DateTimeFormat(
    lang,
    kind === "day" ? { weekday: "short", day: "numeric", month: "short" } : { day: "numeric", month: "short", year: "numeric" },
  );
  return formats[key];
}

export function formatDay(iso) {
  return iso ? format("day").format(parse(iso)) : "";
}

export function formatRange(start, end) {
  const full = (iso) => format("full").format(parse(iso));
  if (start && end) return `${full(start)} – ${full(end)}`;
  if (start) return t("From {date}", { date: full(start) });
  if (end) return t("Until {date}", { date: full(end) });
  return t("No dates yet");
}

// "2027-04-01" + 2 days -> "2027-04-03" (used to suggest the next day's date).
export function addDays(iso, days) {
  const date = parse(iso);
  date.setDate(date.getDate() + days);
  const pad = (n) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}
