// Map labels in the chosen language (used by the trip map and the printed map).

// The label for every name on the map: the chosen language, else English,
// else OpenStreetMap's Latin-script name, else the local name.
export function labelExpression(lang) {
  const keys = lang === "en" ? ["name:en", "name_en", "name:latin", "name"] : [`name:${lang}`, "name:en", "name:latin", "name"];
  return ["coalesce", ...keys.map((k) => ["get", k])];
}

export function applyLanguage(glMap, lang) {
  const style = glMap.getStyle();
  if (!style) return;
  for (const layer of style.layers) {
    const field = layer.layout?.["text-field"];
    // Only name labels; road numbers ("ref") stay as they are.
    if (field && JSON.stringify(field).includes("name")) {
      glMap.setLayoutProperty(layer.id, "text-field", labelExpression(lang));
    }
  }
}
