import { t, tk } from "../i18n.js";
// An icon for a kind of place, shown when a place has no photo (most cafés
// and shops don't have one on Wikipedia).
const ICONS = [
  [/caf|coffee/i, "☕"],
  [/restaurant|food|ramen|sushi|pizza|bistro|diner|noodle/i, "🍜"],
  [/bar|pub|nightclub|beer|wine/i, "🍸"],
  [/bakery|pastry|confection|ice cream|dessert/i, "🥐"],
  [/museum|gallery|art/i, "🏛️"],
  [/temple|shrine|church|mosque|synagogue|cathedral|place of worship/i, "⛩️"],
  [/castle|fort|palace|ruins|monument|memorial|tower/i, "🏰"],
  [/park|garden|forest|nature/i, "🌳"],
  [/beach|coast/i, "🏖️"],
  [/peak|mountain|viewpoint|hill/i, "⛰️"],
  [/hotel|hostel|guest|motel|apartment|camp/i, "🛏️"],
  [/station|airport|bus|train|subway|ferry|terminal/i, "🚉"],
  [/shop|mall|market|store|supermarket/i, "🛍️"],
  [/zoo|aquarium/i, "🐾"],
  [/theme|attraction|amusement/i, "🎡"],
];

export function categoryIcon(category) {
  for (const [pattern, icon] of ICONS) if (pattern.test(category ?? "")) return icon;
  return "📍";
}

// Expense categories (the backend accepts exactly these keys). The labels are
// translated where shown: categoryLabel().
export const EXPENSE_CATEGORIES = {
  food: tk("🍜 Food"),
  transport: tk("🚆 Transport"),
  lodging: tk("🛏️ Lodging"),
  activities: tk("🎟️ Activities"),
  shopping: tk("🛍️ Shopping"),
  other: tk("📦 Other"),
};

// "🍜 Food" in the app's language, and its two parts.
export const categoryLabel = (key) => (EXPENSE_CATEGORIES[key] ? t(EXPENSE_CATEGORIES[key]) : key);
export const categoryEmoji = (key) => (EXPENSE_CATEGORIES[key] ?? "📦").split(" ")[0];
export const categoryName = (key) => categoryLabel(key).split(" ").slice(1).join(" ") || key;
