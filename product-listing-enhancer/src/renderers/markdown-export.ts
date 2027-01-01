import type { EnhancedProductPage } from "../schemas/enhanced-page.ts";
import type { Sku } from "../schemas/sku.ts";

const esc = (s: string) => s.replace(/([\\`*_[\]<>|])/g, "\\$1").replace(/\n/g, " ");

export function markdown(p: EnhancedProductPage): string {
  const no = new Map(p.sources.map((s, i) => [s.id, i + 1]));
  const ref = (id: string | null) => (id && no.has(id) ? ` [${no.get(id)}]` : "");
  const list = (title: string, rows: { text: string; sourceId: string | null }[]) => (rows.length ? [`## ${title}`, "", ...rows.map((c) => `- ${esc(c.text)}${ref(c.sourceId)}`), ""] : []);
  const table = (head: string[], rows: string[][]) => [`| ${head.map(esc).join(" | ")} |`, `|${head.map(() => "---").join("|")}|`, ...rows.map((r) => `| ${r.map(esc).join(" | ")} |`), ""];
  return [
    `# ${esc(p.hero.headline)}`, "", ...(p.hero.subheadline ? [esc(p.hero.subheadline), ""] : []),
    ...(p.simulated ? ["**Sample product. It does not exist.**", ""] : []),
    ...list("Why buy", p.hero.whyBuy), ...list("Key benefits", p.hero.keyBenefits), ...list("How you win", p.hero.howYouWin),
    ...(p.facts.rows.length ? ["## What's inside", "", ...table(["Ingredient", "One serving", "Daily value"], p.facts.rows.map((r) => [r.name, r.amount, r.dailyValue])), ...p.facts.rows.flatMap((r) => (r.note ? [`- **${esc(r.name)}:** ${esc(r.note.text)}${ref(r.note.sourceId)}`] : []))] : []),
    "## What to expect", "", ...p.timeline.map((t) => `- **${t.when}:** ${esc(t.text)}${ref(t.sourceId)}`), "",
    ...(p.comparison.columns.length > 1 ? ["## Compare", "", ...table(["", ...p.comparison.columns], p.comparison.rows.map((r) => [r.label, ...r.cells]))] : []),
    ...list("Goes well with", p.stack.pairs), ...list("Ask first", p.stack.cautions),
    "## Questions", "", ...p.faq.flatMap((f) => [`### ${esc(f.question)}`, "", `${esc(f.answer)}${ref(f.sourceId)}`, ""]),
    ...(p.warnings.length ? ["## Warnings", "", ...p.warnings.flatMap((w) => [esc(w), ""])] : []),
    ...p.disclaimers.flatMap((d) => [`*${esc(d)}*`, ""]),
    "## Sources", "", ...p.sources.map((s, i) => `${i + 1}. ${esc(s.label)}${s.url ? `: <${s.url}>` : ""}`), "",
  ].join("\n");
}

/** Shopify product fields and metafields. `readSku` can read them back, apart from the page's words. */
export function shopify(p: EnhancedProductPage, sku: Sku) {
  const json = (key: string, value: unknown) => ({ namespace: "listing", key, type: "json", value: JSON.stringify(value) });
  return {
    title: p.title, vendor: p.brand, product_type: p.category, status: "draft",
    variants: [{ sku: p.sku, price: (p.price.cents / 100).toFixed(2), barcode: p.gtin || null }],
    images: p.images.map((i) => ({ src: i.file, alt: i.alt })),
    metafields: [
      ...(["servingSize", "servingsPerContainer", "servingRules", "weightRule", "ingredients", "otherIngredients", "directions", "warnings", "limits", "evidence", "askFirst", "sources", "size", "kind", "blocked", "forChildren"] as const).map((k) => json(k, sku[k])),
      json("page_hero", p.hero), json("page_faq", p.faq), json("page_disclaimers", p.disclaimers),
    ],
  };
}
