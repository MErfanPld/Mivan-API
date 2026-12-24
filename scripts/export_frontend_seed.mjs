/**
 * Deterministic Mivan editorial draft export, using the existing frontend only.
 * Usage: node scripts/export_frontend_seed.mjs /path/to/Mivan-Frontend [output]
 * No server calls, no media copying, no publication, no user or inquiry data.
 */
import { writeFile, stat } from "node:fs/promises";
import { dirname, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { execFileSync } from "node:child_process";

const scriptRoot = dirname(fileURLToPath(import.meta.url));
const root = resolve(process.argv[2] || resolve(scriptRoot, "../../Mivan-Frontend"));
const output = resolve(process.argv[3] || resolve(scriptRoot, "../content/fixtures/mivan-seed.json"));
const { products, routes, homeFilms, families, information, labels, notices, brand, more } =
  await import(pathToFileURL(resolve(root, "app/data.js")).href);
const { articles } = await import(pathToFileURL(resolve(root, "app/articles.js")).href);
const { copy, pages, familyImage, taste } = await import(pathToFileURL(resolve(root, "app/editorial.js")).href);
const locales = ["en", "ar"];
const pair = (en, ar) => ({ en, ar });
const localized = (fn) => Object.fromEntries(locales.map(l => [l, fn(l)]));
const optional = (v) => v == null ? "" : v;
const asset = n => n ? "/media/" + n.replace(/^\/media\//, "") : "";
const productPath = p => "drinks/" + p.group + "/" + p.slug;
const byProductPath = new Map(products.map(p => [productPath(p), p]));
const byArticlePath = new Map(articles.map(a => ["articles/" + a.slug, a]));

const entries = [];
const keys = new Set();
const assetLabels = new Map();

function noteAsset(path, label) {
  if (typeof path !== "string" || !path.startsWith("/media/")) return;
  if (!/^\/media\/[A-Za-z0-9._-]+$/.test(path)) {
    throw new Error("Unexpected frontend asset path: " + path);
  }
  if (!assetLabels.has(path)) assetLabels.set(path, label);
}

function collectAssets(value, label) {
  if (typeof value === "string") noteAsset(value, label);
  else if (Array.isArray(value)) value.forEach(v => collectAssets(v, label));
  else if (value && typeof value === "object") {
    Object.values(value).forEach(v => collectAssets(v, label));
  }
}

function add(module, id, label, fields, path = "") {
  const key = module + ":" + id;
  if (keys.has(key)) throw new Error("Duplicate source key " + key);
  if (!label.en?.trim() || !label.ar?.trim()) throw new Error("Missing bilingual title " + key);
  keys.add(key);
  path = optional(path);
  noteAsset(path, label);
  collectAssets(fields, label);
  entries.push({ key, module, en: label.en, ar: label.ar, fields, asset: path });
}

// Mirrors the current frontend titleFor helper (not invented SEO metadata).
function titleFor(l, r) {
  if (pages[r]) return pages[r].title[l];
  if (byArticlePath.has(r)) return byArticlePath.get(r)[l].title;
  if (byProductPath.has(r)) return byProductPath.get(r).n[l];
  return Object.fromEntries([
    ...["drinks", "story", "articles", "trade", "contact"].map(k => [k, labels[l][k]]),
    ...more(l),
    ["", "Mivan"],
    ["production", l === "en" ? "Production" : "الإنتاج"],
    ["privacy", l === "en" ? "Privacy" : "الخصوصية"],
    ["terms", l === "en" ? "Terms" : "الشروط"],
    ["cookies", l === "en" ? "Cookies" : "ملفات تعريف الارتباط"],
    ["sitemap", l === "en" ? "Sitemap" : "خريطة الموقع"],
  ])[r] ?? families[r.split("/").pop()]?.[l] ?? "Mivan";
}

if (new Set(routes).size !== routes.length) throw new Error("Duplicate frontend route");

// Pages precede all referencing blocks, product entries and menus.
for (const path of routes) {
  add("Pages", path, localized(l => titleFor(l, path)), { path, sections: [] });
}
for (const [slug, name] of Object.entries(families)) {
  add("Categories", slug, name, { slug });
}

for (const [position, p] of products.entries()) {
  const mediaPaths = [asset("cut-" + p.asset + ".webp")];
  add("Products", p.slug, p.n, {
    slug: p.slug, group: p.group, asset: p.asset,
    n: p.n, sub: p.sub, desc: p.desc, pack: p.pack,
    color: p.color, media: mediaPaths,
    // Source's original order is maintained without fabricated attributes.
    i: position,
  }, mediaPaths[0]);
  add("Flavors", p.slug, p.sub, { product: p.slug });
  add("Packaging", p.slug, p.pack, { product: p.slug });
  add("Specifications", p.slug, p.n, {
    product: p.slug, ingredients: null, nutrition: null,
  });
}

function section(path, position, label, body, image = "", ctaPath, ctaLabel) {
  const fields = { path, position, blockType: "editorial", body };
  if (ctaPath !== undefined) { fields.ctaPath = ctaPath; fields.cta = ctaLabel; }
  add("Sections", path + ":" + position, label, fields, image);
}
for (const [position, f] of homeFilms.entries()) {
  const videoFields = {
    id: f.id, art: f.art,
    en: f.en, ar: f.ar,
    position: position + 1,
    mobile: asset("film-" + f.art + "-mobile.mp4"),
    poster: asset("film-" + f.art + ".webp"),
    mobilePoster: asset("film-" + f.art + "-mobile.webp"),
  };
  add("Videos", f.art, localized(l => f[l][1]), videoFields,
      asset("film-" + f.art + ".mp4"));
  section("", position + 1, localized(l => f[l][1]), localized(l => f[l][0]),
          videoFields.poster, f.id, localized(l => f[l][2]));
}

for (const path of routes.filter(p => p !== "")) {
  const p = byProductPath.get(path);
  const a = byArticlePath.get(path);
  const infoEn = information("en", path);
  if (infoEn) {
    section(path, 1, localized(l => information(l, path)[1]),
      localized(l => information(l, path)[2]), asset(infoEn[0]), infoEn[3],
      localized(l => information(l, path)[4]));
  } else if (notices[path]) {
    // Exactly the frontend preview notices; never treat them as final legal approval.
    section(path, 1, localized(l => titleFor(l, path)),
      pair(notices[path][0], notices[path][1]));
    section(path, 2, copy[path], copy[path + "Note"]);
  } else if (p) {
    section(path, 1, p.n, p.desc, asset("cut-" + p.asset + ".webp"));
    section(path, 2, taste[p.asset], p.sub);
  } else if (a) {
    section(path, 1, localized(l => a[l].title), localized(l => a[l].intro), asset(a.image));
  } else if (path === "drinks") {
    section(path, 1, localized(l => titleFor(l, path)), copy.story,
      asset(familyImage("sparkling")));
  } else if (path.startsWith("drinks/")) {
    const group = path.split("/")[1];
    if (families[group]) section(path, 1, families[group], copy[group], asset(familyImage(group)));
  }
}

for (const a of articles) {
  add("Articles", a.slug, localized(l => a[l].title), {
    slug: a.slug, image: asset(a.image), en: a.en, ar: a.ar, link: a.link,
  }, asset(a.image));
}

const headerLinks = [
  "drinks", ...Object.keys(families).flatMap(g => ["drinks/" + g,
    ...products.filter(p => p.group === g).map(productPath)]),
  "story", "production", "quality", "experience", "articles", "gallery",
  "trade", "trade/distribution", "trade/export", "catalogs", "contact",
];
const footerLinks = [
  "drinks", "story", "articles", "trade", "contact", ...more("en").map(([k]) => k),
  "experience", "privacy", "terms", "cookies", "sitemap",
];
for (const [location, menu, title] of [
  ["header", headerLinks, pair("Header", "الرأس")],
  ["footer", footerLinks, pair("Footer", "التذييل")],
]) {
  if (menu.some(p => !routes.includes(p))) throw new Error("Menu contains unknown path");
  add("Menus", location, title, { location, links: menu });
}
add("Settings", "site", brand, {
  brand, labels, logo: asset("mivan-crest.webp"), links: [],
});
for (const module of ["Factory", "Production"]) {
  add(module, "production", localized(l => information(l, "production")[2]),
    { path: "production", stages: [] });
}

for (const path of routes) {
  const p = byProductPath.get(path);
  const a = byArticlePath.get(path);
  // Only use descriptions sourced from real copy; no generic fallback or fabricated
  // marketing language. Unavailable descriptions stay blank until reviewed.
  const description = localized(l => a?.[l].intro || p?.desc[l] ||
    information(l, path)?.[2] || "");
  add("SEO", path, localized(l => titleFor(l, path) + " | Golden Wave"), {
    path, description, canonicalPath: path,
    socialImage: asset(a?.image || (p ? "cut-" + p.asset + ".webp" : "mivan-original-editorial.webp")),
    indexable: path !== "trade/thank-you",
  });
}

// Catalogues/certificates, approved contact channels and product pack sizes,
// nutrition/ingredient values, article dates are intentionally not invented.
// Asset manifest contains actual file byte counts, never binary content.
const sourceAssets = [];
for (const [path, label] of [...assetLabels.entries()].sort(([a],[b]) => a.localeCompare(b))) {
  const file = resolve(root, "public", path.slice(1));
  const size = (await stat(file)).size;
  if (!size) throw new Error("Empty referenced source asset: " + path);
  sourceAssets.push({ path, bytes: size, en: label.en, ar: label.ar });
}

const revision = execFileSync("git", ["-C", root, "rev-parse", "HEAD"], { encoding: "utf8" }).trim();
const tree = execFileSync("git", ["-C", root, "rev-parse", "HEAD^{tree}"], { encoding: "utf8" }).trim();
const data = { format: 1, source: { repository: "MErfanPld/Mivan-Frontend", revision, tree },
  entries, sourceAssets };
await writeFile(output, JSON.stringify(data, null, 2) + "\n", "utf8");
const modules = {};
for (const entry of entries) modules[entry.module] = (modules[entry.module] || 0) + 1;
console.log(JSON.stringify({ output, entries: entries.length, sourceAssets: sourceAssets.length, modules }));
