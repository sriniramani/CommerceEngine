import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { openDb } from "@ads/db/index.ts";
import { MockMeta } from "@ads/orchestrator-api/adapters/meta-marketing.ts";
import { AdsPlatform } from "@ads/orchestrator-api/platform.ts";
import { renderKey } from "@ads/render-worker/render.ts";
import { BrandKit, Product } from "@ads/script-engine/schemas.ts";

for (const k of ["ANTHROPIC_API_KEY", "ADS_WRITER", "ELEVENLABS_API_KEY", "YOUTUBE_API_KEY", "META_AD_LIBRARY_TOKEN", "DATABASE_URL"]) delete process.env[k];
const read = (f: string) => JSON.parse(readFileSync(new URL(`../data/${f}`, import.meta.url), "utf8"));
export const product = () => Product.parse(read("products.json")[0]);
export const brand = () => BrandKit.parse(read("brand-kit.json"));
export const SKU = "SUP-0064";

/** The whole platform with an in-memory database and a renderer that only writes a small file. */
export async function platform() {
  const db = await openDb();
  const meta = new MockMeta();
  const rendered: string[] = [];
  const outDir = mkdtempSync(path.join(tmpdir(), "ads-"));
  process.once("exit", () => rmSync(outDir, { recursive: true, force: true }));
  const ads = new AdsPlatform({ db, meta, baseUrl: "https://ads.test", outDir, renderer: async (props, ratio, out) => {
    const name = path.join(out, renderKey(props, ratio));
    rendered.push(ratio);
    writeFileSync(`${name}.mp4`, "x".repeat(3_750_000));
    writeFileSync(`${name}.jpg`, "x");
    return { video: `${name}.mp4`, poster: `${name}.jpg`, reused: false };
  } });
  await ads.seed();
  return { db, meta, ads, rendered };
}
export async function running() {
  const p = await platform();
  await p.ads.scanCompetitors(SKU);
  const made = await p.ads.generate(SKU, ["16:9", "9:16"]);
  for (const m of made) await p.ads.review(m.id, true, "Test reviewer");
  const campaigns = await p.ads.launch({ sku: SKU, platforms: ["meta", "ctv_roku", "ctv_firetv", "ctv_samsung"], dailyBudgetCents: 20_000 });
  for (const c of campaigns) await p.ads.start(c.id);
  return { ...p, made, campaigns };
}
