// What the program is given for one product: a record from our catalog, or a Shopify product.
import { z } from "zod";

export const GOALS = ["general_wellness", "recovery", "performance", "targeted_support"] as const;
export const Goal = z.enum(GOALS);
export type Goal = z.infer<typeof Goal>;

const Ingredient = z.object({
  name: z.string().min(1),
  amount: z.number().nonnegative().nullable(),
  unit: z.string().default(""),
  dailyValue: z.string().nullish(),
});
export type Ingredient = z.infer<typeof Ingredient>;

/** Words copied from a source, and how sure that source is. */
const Evidence = z.object({
  ingredient: z.string(),
  strength: z.enum(["nutrient", "some", "unclear", "not_shown"]),
  quote: z.string().min(1),
  url: z.url(),
  topic: z.string().default(""),
});

/** Servings a day, as the label gives them. `dailyLimit` is the label's own "do not exceed". */
const ServingRules = z.object({ min: z.number().positive(), max: z.number().positive(), dailyLimit: z.number().positive() })
  .refine((r) => r.min <= r.max && r.max <= r.dailyLimit, "min, max and dailyLimit must rise in that order");

/** An amount for each kg of body weight. It needs a source, and it can never pass the label. */
const WeightRule = z.object({
  mgPerKg: z.number().positive(), mgPerServing: z.number().positive(), ingredient: z.string(),
  goals: z.array(Goal).min(1), quote: z.string().min(1), label: z.string(), url: z.url(),
});

export const Sku = z.object({
  sku: z.string().regex(/^[A-Za-z0-9-]{1,40}$/),
  title: z.string().min(1).max(300),
  brand: z.string().default(""),
  category: z.string().default(""),
  kind: z.enum(["supplement", "otc"]).default("supplement"),
  size: z.string().default(""),
  priceCents: z.number().int().positive(),
  priceSource: z.string().default(""),
  inStock: z.boolean().nullable().default(null),
  productUrl: z.union([z.url({ protocol: /^https$/ }), z.literal("")]).default(""),
  gtin: z.string().default(""),
  /** A path inside the repository or an https address. Empty: a drawn stand-in is used. */
  image: z.string().default(""),
  /** Why it may not be sold, or "". */
  blocked: z.string().default(""),
  forChildren: z.boolean().default(false),
  simulated: z.boolean().default(false),
  servingSize: z.string().default(""),
  servingsPerContainer: z.number().positive().nullable().default(null),
  servingRules: ServingRules.nullable().default(null),
  weightRule: WeightRule.nullable().default(null),
  ingredients: z.array(Ingredient).default([]),
  otherIngredients: z.string().default(""),
  directions: z.string().default(""),
  warnings: z.array(z.string()).default([]),
  labelMarks: z.array(z.string()).default([]),
  limits: z.array(z.object({ nutrient: z.string(), perServingMg: z.number().nullable(), limitMg: z.number().positive() })).default([]),
  evidence: z.array(Evidence).default([]),
  /** Finishes the sentence "someone who ...". */
  askFirst: z.array(z.string()).default([]),
  sources: z.array(z.object({ id: z.string(), label: z.string(), url: z.string() })).min(1),
});
export type Sku = z.infer<typeof Sku>;

const SCALE: Record<string, [number, string]> = {
  g: [1000, "mg"], gram: [1000, "mg"], grams: [1000, "mg"], mg: [1, "mg"], milligram: [1, "mg"], milligrams: [1, "mg"],
  mcg: [1, "mcg"], "µg": [1, "mcg"], ug: [1, "mcg"], microgram: [1, "mcg"], micrograms: [1, "mcg"], iu: [1, "IU"],
};

/** mg, mcg or IU. Other units, such as CFU and kcal, stay as the label prints them. */
export function normalize(amount: number | null, unit: string): { value: number; unit: string } | null {
  if (amount === null) return null;
  const [first = "", ...rest] = unit.trim().split(" ");
  const known = SCALE[first.toLowerCase()];
  if (!known) return { value: amount, unit: unit.trim() };
  // "mcg DFE" is not the same as "mcg", so the extra word stays.
  return { value: +(amount * known[0]).toPrecision(12), unit: [known[1], ...rest].join(" ") };
}

/** What a shopper counts: "1.4 Grams [1 scoop]" is 1 scoop, "2 Veg Capsules" is 2 capsules. */
export function servingUnit(size: string): { count: number; name: string } {
  const m = /(\d+) (?:[a-z-]+ )*?(capsule|tablet|caplet|softgel|gumm(?:y|ies?)|vegcap|lozenge|scoop|packet|stick|chew)/i.exec(size);
  const count = Number(m?.[1]);
  if (!m || !count || /\d\s*(?:-|to|\/)\s*\d+ (?:[a-z-]+ )*(?:scoop|capsule|tablet)/i.test(size)) return { count: 1, name: "serving" };
  const word = m[2]!.toLowerCase();
  return { count, name: word.startsWith("gumm") ? "gummy" : word === "vegcap" ? "capsule" : word };
}

const Shopify = z.object({
  title: z.string(), vendor: z.string().default(""), product_type: z.string().default(""),
  variants: z.array(z.object({ sku: z.string(), price: z.string(), barcode: z.string().nullish(), title: z.string().default("") })).min(1),
  images: z.array(z.object({ src: z.string() })).default([]),
  metafields: z.array(z.object({ namespace: z.string(), key: z.string(), value: z.string() })).default([]),
});

/**
 * Read a record of ours or a Shopify product. Shopify has no fields for label facts, so those come
 * from metafields in the "listing" namespace. Its free-text description is never read as a fact.
 */
export function readSku(raw: unknown): Sku {
  const shop = Shopify.safeParse(raw);
  if (!shop.success) return Sku.parse(raw);
  const p = shop.data, v = p.variants[0]!;
  const facts: Record<string, unknown> = {};
  for (const m of p.metafields) if (m.namespace === "listing") facts[m.key] = JSON.parse(m.value);
  return Sku.parse({
    sources: [{ id: "label", label: "The seller's product record", url: "" }], priceSource: "Shopify", ...facts,
    sku: v.sku, title: p.title, brand: p.vendor, category: p.product_type, gtin: v.barcode ?? "",
    priceCents: Math.round(Number(v.price) * 100), image: p.images[0]?.src ?? "",
    size: facts.size ?? (v.title === "Default Title" ? "" : v.title),
  });
}
