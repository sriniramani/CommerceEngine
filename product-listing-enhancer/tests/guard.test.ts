import { describe, expect, it } from "vitest";
import { catalog } from "../src/catalog.ts";
import { EnhancedProductPage } from "../src/schemas/enhanced-page.ts";
import { normalize, readSku, servingUnit } from "../src/schemas/sku.ts";
import { fdaFtcGuard, guardPage } from "../src/services/compliance.ts";
import { checkLine, factPage, merge, peersOf, type Copy } from "../src/services/gemini-content.ts";
import { heldSources } from "../src/services/tavily-research.ts";
import { shopify } from "../src/renderers/markdown-export.ts";
import { calcium, sample } from "./helpers.ts";

const draftOf = (s: ReturnType<typeof sample>) => factPage(s, heldSources(s), []).draft;

describe("fdaFtcGuard", () => {
  it.each(["Cures insomnia", "helps PREVENT colds", "treats high blood pressure", "Relieves arthritis pain", "Fights the flu", "reverses diabetes", "a natural remedy", "lowers high cholesterol", "Clinically proven", "Doctor-recommended", "FDA approved", "the #1 choice", "guaranteed results", "20% off", "Alzheimer’s support", "replaces your medication"])("stops: %s", (t) => expect(fdaFtcGuard(t)).not.toEqual([]));
  it.each(["helps to maintain normal nerve and muscle function", "supports a healthy immune system", "One package lasts about 50 days", "Take it in the evening"])("allows: %s", (t) => expect(fdaFtcGuard(t)).toEqual([]));
  it("doesn't count the product's own name", () => expect(fdaFtcGuard("Cold Relief Tea, 20 bags", ["Cold Relief Tea"])).toEqual([]));
  it("takes bad lines off a page and keeps the rest", () => {
    const s = sample(), d = draftOf(s), bad = { text: "Cures arthritis", sourceId: null };
    const { page, changes } = guardPage({ ...d, images: [], hero: { ...d.hero, headline: "Beat depression", keyBenefits: [bad, ...d.hero.keyBenefits] }, faq: [{ question: "Does it treat gout?", answer: "Yes.", sourceId: null }, ...d.faq].slice(0, 7) }, s);
    expect(page.hero.headline).toBe(s.title);
    expect(page.hero.keyBenefits).toEqual(d.hero.keyBenefits);
    expect(changes.map((c) => c.action)).toEqual(["rewritten", "removed", "removed"]);
    expect(guardPage(page, s).changes).toEqual([]);
  });
});

describe("the page from facts", () => {
  it("passes the guard for every product in the catalog, and every claim has its source", () => {
    for (const s of catalog) {
      const passages = heldSources(s), { page } = guardPage({ ...factPage(s, passages, []).draft, images: [] }, s);
      const sources = passages.map(({ id, label, url, text, retrievedAt }) => ({ id, label, url, quote: text, retrievedAt }));
      const ok = EnhancedProductPage.safeParse({ ...page, sources });
      expect(ok.error?.issues, s.sku).toBeUndefined();
      expect(guardPage(page, s).changes, s.sku).toEqual([]);
      for (const b of page.hero.keyBenefits) expect(b.sourceId, s.sku).toMatch(/^nih-/);
    }
  });
  it("leaves out a source's sentence that names a disease, and says so", () => {
    const s = calcium(), { changes } = guardPage({ ...draftOf(s), images: [] }, s);
    expect(changes.some((c) => c.why.includes("osteoporosis"))).toBe(true);
  });
  it("compares with products that have the same ingredients", () => {
    const s = calcium(), peers = peersOf(s, catalog);
    expect(peers.length).toBeGreaterThan(0);
    expect(peers.every((p) => p.sku !== s.sku && !p.blocked)).toBe(true);
  });
});

describe("the page schema", () => {
  const page = () => { const s = sample(); return { ...draftOf(s), images: [], sources: heldSources(s).map(({ id, label, url, text, retrievedAt }) => ({ id, label, url, quote: text, retrievedAt })) }; };
  it("accepts a good page", () => expect(EnhancedProductPage.safeParse(page()).success).toBe(true));
  it("refuses a claim with an unknown source", () => { const p = page(); p.hero.keyBenefits = [{ text: "Good for you", sourceId: "nowhere" }]; expect(EnhancedProductPage.safeParse(p).success).toBe(false); });
  it("refuses a supplement without the FDA statement", () => expect(EnhancedProductPage.safeParse({ ...page(), disclaimers: ["Hello"] }).success).toBe(false));
  it("refuses eight questions and a crooked table", () => {
    const p = page();
    expect(EnhancedProductPage.safeParse({ ...p, faq: Array(8).fill(p.faq[0]) }).success).toBe(false);
    expect(EnhancedProductPage.safeParse({ ...p, comparison: { columns: ["a", "b"], rows: [{ label: "x", cells: ["1"] }] } }).success).toBe(false);
  });
});

describe("lines from the model", () => {
  const s = sample(), passages = [...heldSources(s), { id: "web-1", label: "A shop", url: "https://shop.example/x", text: "Creatine gives you energy all day long", retrievedAt: "", use: "shopping" as const }];
  const quote = "creatine supplementation increases intramuscular creatine concentrations";
  const line = { text: "Creatine can raise the amount of creatine in muscle", sourceId: "nih-1", quote };
  it("accepts a line with a real quote", () => expect(checkLine(line, s, passages)).toBe(""));
  it.each([
    [{ sourceId: "web-9" }, "don't have"], [{ sourceId: "web-1", quote: "Creatine gives you energy all day long" }, "may not support"],
    [{ quote: "creatine makes everyone stronger in two weeks" }, "not in the source"], [{ quote: "creatine" }, "not in the source"],
    [{ text: "Raises muscle creatine by 40%" }, "40"], [{ text: "Creatine treats weakness" }, "treatment word"],
  ])("refuses %j", (change, why) => expect(checkLine({ ...line, ...change }, s, passages)).toContain(why));
  it("can't change a fact, and can't put a benefit in the headline", () => {
    const d = draftOf(s), copy: Copy = { headline: "Creatine that boosts your training", subheadline: "300 scoops of power", keyBenefits: [line, { ...line, quote: "made up words that are nowhere" }], ingredientNotes: [], pairsWellWith: [], faq: [] };
    const out = merge(d, copy, s, passages);
    expect(out.draft.hero).toMatchObject({ headline: d.hero.headline, subheadline: d.hero.subheadline, keyBenefits: [{ text: line.text, sourceId: "nih-1" }] });
    expect({ ...out.draft, hero: 0, faq: 0, facts: out.draft.facts.rows.map((r) => r.amount) }).toEqual({ ...d, hero: 0, faq: 0, facts: d.facts.rows.map((r) => r.amount) });
    expect(out.changes).toHaveLength(3);
  });
});

describe("what goes in", () => {
  it.each([[5, "Grams", 5000, "mg"], [400, "mcg DFE", 400, "mcg DFE"], [2000, "IU", 2000, "IU"], [0.1, "g", 100, "mg"], [10, "Billion CFU", 10, "Billion CFU"]] as const)("%d %s", (n, unit, value, out) => expect(normalize(n, unit)).toEqual({ value, unit: out }));
  it.each([["1.4 Grams [1 scoop]", 1, "scoop"], ["2 Veg Capsules", 2, "capsule"], ["1 Gummy(ies)", 1, "gummy"], ["15 mL [1 Tablespoon]", 1, "serving"], ["2.5 Grams [1/2-1 scoop]", 1, "serving"]] as const)("%s", (t, count, name) => expect(servingUnit(t)).toEqual({ count, name }));
  it("reads back its own Shopify export, and ignores Shopify's free text", () => {
    const s = sample(), d = { ...draftOf(s), images: [], sources: [{ id: "label", label: "x", url: "", quote: "", retrievedAt: "" }] };
    const raw = JSON.parse(JSON.stringify({ ...shopify(d, s), body_html: "<p>Cures everything</p>" }));
    const back = readSku(raw);
    expect(back).toMatchObject({ sku: s.sku, priceCents: s.priceCents, servingRules: s.servingRules, limits: s.limits, warnings: s.warnings });
    expect(JSON.stringify(back)).not.toContain("Cures");
  });
  it("refuses serving rules in the wrong order", () => expect(() => readSku({ ...sample(), servingRules: { min: 3, max: 2, dailyLimit: 5 } })).toThrow());
});
