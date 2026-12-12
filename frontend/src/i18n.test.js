import { afterEach, describe, expect, it } from "vitest";
import { loadLanguage, t, tn } from "./i18n.js";
import { setLanguage } from "./settings.js";

const files = import.meta.glob("./locales/*.json", { eager: true, import: "default" });
const vars = (text) => [...text.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();

afterEach(async () => {
  setLanguage("en");
  await loadLanguage("en");
});

describe("translations", () => {
  it("keep every {placeholder} of the English (a singular may say \"one\" instead of {n})", () => {
    for (const [file, texts] of Object.entries(files)) {
      for (const [en, text] of Object.entries(texts)) {
        const want = vars(en).filter((v) => v !== "n");
        const got = vars(text);
        for (const v of want) expect(got, `${file}: ${en} -> ${text}`).toContain(v);
        for (const v of got) expect(vars(en), `${file}: ${en} -> ${text}`).toContain(v);
      }
    }
  });

  it("falls back to English and fills in values", async () => {
    expect(t("Day {n}", { n: 3 })).toBe("Day 3");
    expect(t("A text nobody translated")).toBe("A text nobody translated");
    expect(tn(1, "{n} day", "{n} days")).toBe("1 day");
    expect(tn(4, "{n} day", "{n} days")).toBe("4 days");
    setLanguage("he");
    await loadLanguage("he");
    expect(t("Day {n}", { n: 3 })).toBe("יום 3");
    expect(t("A text nobody translated")).toBe("A text nobody translated");
  });
});
