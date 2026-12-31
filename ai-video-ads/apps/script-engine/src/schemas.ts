import { z } from "zod";

const hex = z.string().regex(/^#[0-9A-Fa-f]{6}$/);

export const BrandKit = z.object({
  brandName: z.string().min(1),
  primaryColor: hex,
  secondaryColor: hex,
  accentColor: hex,
  backgroundColor: hex,
  fontFamily: z.string().default("Inter"),
  logoUrl: z.string().min(1),
  fdaDisclaimer: z.string().min(20),
});
export type BrandKit = z.infer<typeof BrandKit>;

/** Something a viewer could check. The quote is copied from the source, word for word. */
export const Evidence = z.object({
  id: z.string(),
  label: z.string(),
  quote: z.string(),
  url: z.url(),
});
export type Evidence = z.infer<typeof Evidence>;

export const Product = z.object({
  sku: z.string(),
  brand: z.string(),
  name: z.string(),
  category: z.string(),
  size: z.string(),
  capsules: z.number().int().positive(),
  priceCents: z.number().int().positive(),
  priceDate: z.string(),
  productUrl: z.url(),
  imageFile: z.string(),
  ingredient: z.object({ nutrient: z.string(), form: z.string(), formMg: z.number(), nutrientMg: z.number() }),
  /** A certification mark printed on the label, as the product photo shows it. */
  labelMark: z.string().nullable(),
  labelWarning: z.string(),
  /** Structure and function claims. Each one must be a part of its evidence's quote. */
  approvedClaims: z.array(z.object({ id: z.string(), text: z.string(), evidenceId: z.string() })).min(1),
  evidence: z.array(Evidence).min(1),
  /** Lab report for the lot. Stays null until we hold one: a missing report is never made up. */
  coaUrl: z.url().nullable(),
});
export type Product = z.infer<typeof Product>;

export const Competitor = z.object({
  competitorName: z.string(),
  hookSummary: z.string(),
  identifiedGaps: z.array(z.string()),
  simulated: z.boolean(),
});
export type Competitor = z.infer<typeof Competitor>;

export { TIMES } from "./times.ts";

export const Scene = z.object({
  sceneNumber: z.number().int().describe("1 to 4"),
  visualDescription: z.string(),
  voiceover: z.string().describe("Spoken words. Write numbers as digits."),
  headline: z.string().describe("At most 34 characters"),
  subheadline: z.string().describe("At most 90 characters"),
  claimIds: z.array(z.string()).describe("Ids of the approved claims this scene states"),
  evidenceId: z.string().nullable().describe("Id of the evidence shown on screen, or null"),
});
export type Scene = z.infer<typeof Scene>;

export const Storyboard = z.object({
  hookType: z.string(),
  scenes: z.array(Scene).describe("Exactly 4 scenes: hook, why buy, benefits, the win"),
  /** The last scene says "scan" on a TV and "tap" on a phone. */
  phoneCallToAction: z.string().describe("Scene 4 voiceover for a phone, where the viewer taps"),
});
export type Storyboard = z.infer<typeof Storyboard>;
