// One SKU in, one folder out: output/<sku>/. The page stays a draft until a person approves it.
import { createHash } from "node:crypto";
import { copyFile, mkdir, readFile, rename, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { config, missingKeys, Refused } from "./config.ts";
import { catalog } from "./catalog.ts";
import { htmlPage, FONT } from "./renderers/html-page.ts";
import { jsonLd } from "./renderers/jsonld.ts";
import { markdown, shopify } from "./renderers/markdown-export.ts";
import { allClaims, EnhancedProductPage } from "./schemas/enhanced-page.ts";
import type { Sku } from "./schemas/sku.ts";
import { fdaFtcGuard, guardPage, type Change } from "./services/compliance.ts";
import { peersOf, PROMPT_VERSION, write, type GeminiLike } from "./services/gemini-content.ts";
import { enhanceImages, type loadPhoto } from "./services/gemini-image.ts";
import { research, type TavilyLike } from "./services/tavily-research.ts";

export const STEPS = ["Research", "Write", "Check claims", "Pictures", "Build page"] as const;
export interface Options {
  dryRun: boolean; outDir?: string; onStep?: (step: (typeof STEPS)[number]) => void;
  tavily?: TavilyLike; gemini?: GeminiLike; load?: typeof loadPhoto;
}
export interface Result { folder: string; page: EnhancedProductPage; changes: Change[]; notes: string[]; writer: string }

const save = (v: unknown) => `${JSON.stringify(v, null, 2)}\n`;

export async function enhance(sku: Sku, o: Options): Promise<Result> {
  if (sku.blocked) throw new Refused(409, `${sku.sku} can't have a page. ${sku.blocked}`);
  const missing = missingKeys();
  if (!o.dryRun && missing.length && !(o.tavily && o.gemini)) throw new Refused(409, `A live run needs ${missing.join(" and ")} in .env. Use --dry-run to try it without keys.`);

  o.onStep?.("Research");
  const found = await research(sku, { dryRun: o.dryRun, client: o.tavily });
  o.onStep?.("Write");
  const written = await write(sku, found.passages, peersOf(sku, catalog), { dryRun: o.dryRun, client: o.gemini });
  o.onStep?.("Check claims");
  const checked = guardPage({ ...written.draft, images: [] }, sku);
  const changes = [...written.changes, ...checked.changes];
  o.onStep?.("Pictures");
  const pictures = await enhanceImages(sku, { dryRun: o.dryRun, client: o.gemini, load: o.load });
  o.onStep?.("Build page");

  // Only sources that a line on the page uses are listed. The label and price are always used.
  const used = new Set<string | null>(["label", "store", ...allClaims(checked.page).map((c) => c.sourceId)]);
  if (sku.weightRule) used.add("weight-rule");
  const names = [sku.title, sku.brand];
  const sources = found.passages.filter((s) => used.has(s.id)).map((s) => {
    const quote = s.id.startsWith("web-") || s.text.length > 600 ? "" : s.text;
    return { id: s.id, label: s.label, url: s.url, quote: fdaFtcGuard(quote, names).length ? "" : quote, retrievedAt: s.retrievedAt };
  });
  const page = EnhancedProductPage.parse({ ...checked.page, sources, images: pictures.images });
  const left = guardPage(page, sku).changes;
  if (left.length) throw new Error(`The checked page still breaks a rule: ${left[0]!.why}`);

  const at = new Date().toISOString();
  const byId = new Map(sources.map((s) => [s.id, s]));
  const claims = allClaims(page).map((c) => {
    const s = c.sourceId ? byId.get(c.sourceId) : undefined;
    return { where: c.where, text: c.text, sourceId: c.sourceId, url: s?.url ?? null, retrievedAt: s?.retrievedAt ?? null, ...(s ? {} : { flag: "General advice, not a claim about the product" }) };
  });
  const files = new Map<string, string | Buffer>([
    ["index.html", await htmlPage(page, sku)],
    ["product.json", save({ page, shopify: shopify(page, sku), made: { at, writer: written.writer, promptVersion: written.writer === "template" ? null : PROMPT_VERSION, dryRun: o.dryRun } })],
    ["product.md", markdown(page)],
    ["schema.json", save(jsonLd(page))],
    ["sources.json", save({ sku: sku.sku, sources, claims, leftOut: changes, notes: [...found.notes, ...pictures.notes] })],
    ["images/manifest.json", save(pictures.log)],
    ...pictures.files,
  ]);

  // Written beside the old folder and then swapped, so a failed run never leaves half a page.
  const root = o.outDir ?? config.PRODUCT_PAGES, folder = path.join(root, sku.sku), fresh = path.join(root, `.${sku.sku}-${process.pid}-${Date.now()}`);
  try {
    await mkdir(path.join(fresh, "images"), { recursive: true });
    for (const [name, data] of files) await writeFile(path.join(fresh, name), data);
    await copyFile(FONT, path.join(fresh, "inter.woff2"));
    await rm(folder, { recursive: true, force: true });
    await rename(fresh, folder);
  } finally { await rm(fresh, { recursive: true, force: true }); }
  return { folder, page, changes, notes: [...found.notes, ...pictures.notes], writer: written.writer };
}

export interface Review { status: "approved" | "rejected"; reviewer: string; at: string; note: string; sha256: string }

export type State = "none" | "draft" | "approved" | "rejected";
export const folderOf = (sku: string, root = config.PRODUCT_PAGES) => path.join(root, sku);

/** An approval counts only for the exact files that were approved. */
export async function stateOf(sku: string, root?: string): Promise<{ state: State; review: Review | null }> {
  const at = folderOf(sku, root);
  const [data, html, saved] = await Promise.all(["product.json", "index.html", "review.json"].map((f) => readFile(path.join(at, f)).catch(() => null)));
  if (!data || !html) return { state: "none", review: null };
  if (!saved) return { state: "draft", review: null };
  const r = JSON.parse(saved.toString("utf8")) as Review;
  return r.sha256 === createHash("sha256").update(data).update(html).digest("hex") ? { state: r.status, review: r } : { state: "draft", review: null };
}

/** A person's decision. The seal covers the page and its data, so a later edit cancels the approval. */
export async function review(sku: Sku, d: { approve: boolean; reviewer: string; labelChecked: boolean; note?: string }, root?: string): Promise<Review> {
  const at = folderOf(sku.sku, root);
  const [data, html] = await Promise.all([readFile(path.join(at, "product.json")), readFile(path.join(at, "index.html"))]).catch(() => { throw new Refused(404, `${sku.sku} has no page yet.`); });
  if (d.approve) {
    if (sku.blocked) throw new Refused(409, `${sku.sku} can't be approved. ${sku.blocked}`);
    if (!d.labelChecked) throw new Refused(409, "Check first that the photo shows this exact product, and that its label is the same in each picture.");
    const page = EnhancedProductPage.parse(JSON.parse(data.toString("utf8")).page);
    const broken = guardPage(page, sku).changes;
    if (broken.length) throw new Refused(409, `The page breaks a rule: ${broken[0]!.why}.`);
    for (const i of page.images) {
      const same = createHash("sha256").update(await readFile(path.join(at, i.file))).digest("hex") === i.sha256;
      if (!same) throw new Refused(409, `${i.file} changed after the page was made. Make the page again.`);
    }
  }
  const out: Review = { status: d.approve ? "approved" : "rejected", reviewer: d.reviewer, at: new Date().toISOString(), note: d.note ?? "", sha256: createHash("sha256").update(data).update(html).digest("hex") };
  await writeFile(path.join(at, "review.json"), save(out));
  return out;
}
