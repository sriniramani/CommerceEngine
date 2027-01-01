// One checked page for one SKU. Every format is made from this object.
import { z } from "zod";

/** A statement and the source it came from. null: general advice, not a claim about the product. */
export const Claim = z.object({ text: z.string().min(1), sourceId: z.string().nullable() });
export type Claim = z.infer<typeof Claim>;

export const Source = z.object({
  id: z.string(), label: z.string(), url: z.string(),
  quote: z.string().default(""),
  retrievedAt: z.string().describe("when we read it, or when our held copy was read"),
});
export type Source = z.infer<typeof Source>;

export const PageImage = z.object({
  file: z.string(), alt: z.string(), kind: z.enum(["hero-studio", "lifestyle-context", "ingredient-callout"]),
  width: z.number().int(), height: z.number().int(), sha256: z.string().regex(/^[0-9a-f]{64}$/), generatedByModel: z.boolean(),
});
export type PageImage = z.infer<typeof PageImage>;

export const EnhancedProductPage = z.object({
  sku: z.string(), title: z.string(), brand: z.string(), category: z.string(), size: z.string(), gtin: z.string(),
  kind: z.enum(["supplement", "otc"]),
  simulated: z.boolean(),
  price: z.object({ cents: z.number().int().positive(), source: z.string(), perServingCents: z.number().nullable() }),
  hero: z.object({
    headline: z.string().min(1).max(300), subheadline: z.string().max(300),
    whyBuy: z.array(Claim).max(5), keyBenefits: z.array(Claim).max(5), howYouWin: z.array(Claim).max(5), trustBadges: z.array(Claim).max(5),
  }),
  facts: z.object({
    servingSize: z.string(), servingsPerContainer: z.number().nullable(), otherIngredients: z.string(),
    rows: z.array(z.object({ name: z.string(), amount: z.string(), dailyValue: z.string(), note: Claim.nullable() })),
  }),
  directions: z.string(),
  timeline: z.array(z.object({ when: z.string(), text: z.string(), sourceId: z.string().nullable() })),
  comparison: z.object({ columns: z.array(z.string()), rows: z.array(z.object({ label: z.string(), cells: z.array(z.string()) })) })
    .refine((t) => t.rows.every((r) => r.cells.length === t.columns.length), "every row needs one cell for each column"),
  stack: z.object({ pairs: z.array(Claim).max(4), cautions: z.array(Claim) }),
  faq: z.array(z.object({ question: z.string(), answer: z.string(), sourceId: z.string().nullable() })).max(7),
  warnings: z.array(z.string()),
  disclaimers: z.array(z.string()).min(1),
  images: z.array(PageImage),
  sources: z.array(Source).min(1),
}).superRefine((p, ctx) => {
  const known = new Set(p.sources.map((s) => s.id));
  for (const { text, sourceId } of allClaims(p)) if (sourceId && !known.has(sourceId)) ctx.addIssue({ code: "custom", message: `"${text}" names source ${sourceId}, which is not on the page` });
  if (p.kind === "supplement" && !p.disclaimers.some((d) => d.includes("not intended to diagnose"))) ctx.addIssue({ code: "custom", message: "A supplement page needs the FDA statement" });
});
export type EnhancedProductPage = z.infer<typeof EnhancedProductPage>;

/** Every statement on the page with the place it stands in. */
export function allClaims(p: Pick<EnhancedProductPage, "hero" | "facts" | "timeline" | "stack" | "faq">): (Claim & { where: string })[] {
  const at = (where: string, list: Claim[]) => list.map((c) => ({ where, ...c }));
  return [
    ...at("Why buy", p.hero.whyBuy), ...at("Benefits", p.hero.keyBenefits), ...at("How you win", p.hero.howYouWin), ...at("Badges", p.hero.trustBadges),
    ...at("Ingredients", p.facts.rows.flatMap((r) => r.note ?? [])),
    ...p.timeline.map((t) => ({ where: "Timeline", text: t.text, sourceId: t.sourceId })),
    ...at("Goes with", p.stack.pairs), ...at("Ask first", p.stack.cautions),
    ...p.faq.map((f) => ({ where: "Questions", text: `${f.question} ${f.answer}`, sourceId: f.sourceId })),
  ];
}
