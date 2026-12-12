// Lists the app's texts that a language file doesn't translate yet.
//   npm run i18n:check
// Texts are the English passed to t() / tn() / tk() (see src/i18n.js);
// translations live in src/locales/<lang>.json, keyed by that English.
// A missing one isn't an error in the app (it shows the English), so this
// is a to-do list, and it exits with 1 when there is something to do.
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";
const root = path.resolve(path.dirname(new URL(import.meta.url).pathname.replace(/^\/(\w:)/, "$1")), "..");
const require = createRequire(path.join(root, "package.json"));
const acorn = require("acorn");
const jsx = require("acorn-jsx");
const Parser = acorn.Parser.extend(jsx());
const keys = new Map(); // text -> first file
const literal = (n) => (n?.type === "Literal" && typeof n.value === "string" ? n.value : null);
const files = [];
const collect = (dir) => {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) collect(full);
    else if (/\.(js|jsx)$/.test(entry.name) && !/\.test\./.test(entry.name)) files.push(full);
  }
};
collect(path.join(root, "src"));
for (const file of files) {
  const src = fs.readFileSync(file, "utf8");
  const ast = Parser.parse(src, { ecmaVersion: "latest", sourceType: "module" });
  const walk = (node) => {
    if (!node || typeof node.type !== "string") return;
    if (node.type === "CallExpression" && node.callee?.type === "Identifier") {
      const name = node.callee.name;
      const args = name === "tn" ? node.arguments.slice(1, 3) : ["t", "tk"].includes(name) ? node.arguments.slice(0, 1) : [];
      for (const a of args) {
        const text = literal(a);
        if (text && !keys.has(text)) keys.set(text, path.relative(root, file).split(path.sep).join("/"));
      }
    }
    for (const key of Object.keys(node)) {
      const child = node[key];
      if (Array.isArray(child)) child.forEach(walk);
      else if (child && typeof child.type === "string") walk(child);
    }
  };
  walk(ast);
}
let todo = 0;
const dir = path.join(root, "src", "locales");
for (const name of fs.readdirSync(dir).filter((f) => f.endsWith(".json")).sort()) {
  const texts = JSON.parse(fs.readFileSync(path.join(dir, name), "utf8"));
  // Same as English (e.g. "OK", "Photon") counts as translated only when listed.
  const missing = [...keys.keys()].filter((k) => !(k in texts) && !/^[^\p{L}]*$/u.test(k));
  const unused = Object.keys(texts).filter((k) => !keys.has(k));
  console.log(`${name}: ${missing.length} missing, ${unused.length} no longer used`);
  for (const k of missing.slice(0, 50)) console.log(`  missing: ${JSON.stringify(k)}  (${keys.get(k)})`);
  for (const k of unused.slice(0, 20)) console.log(`  unused:  ${JSON.stringify(k)}`);
  todo += missing.length;
}
process.exit(todo ? 1 : 0);
