// The products this step starts from: every item in both CommerceEngine product lists.
import { readFileSync } from "node:fs";
import path from "node:path";
import { APP, Refused } from "./config.ts";
import { readSku, Sku } from "./schemas/sku.ts";

export const catalog: readonly Sku[] = (JSON.parse(readFileSync(path.join(APP, "data/catalog.json"), "utf8")) as unknown[]).map((r) => Sku.parse(r));
const bySku = new Map(catalog.map((s) => [s.sku, s]));

export function find(sku: string): Sku {
  const found = bySku.get(sku.trim().toUpperCase());
  if (!found) throw new Refused(404, `There is no product ${sku} in the catalog.`);
  return found;
}
export const fromFile = (file: string): Sku => readSku(JSON.parse(readFileSync(file, "utf8")));
