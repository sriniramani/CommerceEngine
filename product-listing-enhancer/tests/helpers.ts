import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import sharp from "sharp";
import { find, fromFile } from "../src/catalog.ts";
import { APP } from "../src/config.ts";
import type { Sku } from "../src/schemas/sku.ts";
import { servingUnit } from "../src/schemas/sku.ts";

export const sample = (): Sku => fromFile(path.join(APP, "examples/sample-sku.json"));
export const calcium = (): Sku => find("SUP-0127");
export const magnesium = (): Sku => find("SUP-0247"); // its label allows two servings, the daily limit only one
export const dose = (s: Sku) => ({ ...s, unit: servingUnit(s.servingSize) });
export const folder = () => mkdtempSync(path.join(tmpdir(), "listing-"));
/** A dark bottle with a white label on a white background. */
export const photo = () => sharp({ create: { width: 600, height: 800, channels: 3, background: "#fff" } })
  .composite([{ input: Buffer.from('<svg width="600" height="800"><rect x="180" y="100" width="240" height="600" fill="#223344"/><rect x="200" y="300" width="200" height="200" fill="#fff"/></svg>') }]).png().toBuffer();
