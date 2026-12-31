// The steps of the platform, one function each. The server and the demo both call these.
import { createHash } from "node:crypto";
import { readFileSync, statSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import type { Db, Row } from "@ads/db/index.ts";
import { scan, topCompetitor } from "@ads/intel-worker/scout.ts";
import { stable, type AdProps, type Ratio } from "@ads/render-worker/props.ts";
import { buildProps, render, renderKey, type Rendered } from "@ads/render-worker/render.ts";
import { checkStoryboard } from "@ads/script-engine/claims.ts";
import { defaultWriter, generateStoryboard } from "@ads/script-engine/generate-storyboard.ts";
import { BrandKit, Product } from "@ads/script-engine/schemas.ts";
import type { MetaAds } from "./adapters/meta-marketing.ts";
import { optimize } from "./workers/roas-optimizer.ts";
import { buildDeal, buildVast, type AdEvent } from "./services/vast.ts";

const data = (f: string) => JSON.parse(readFileSync(new URL(`../../../data/${f}`, import.meta.url), "utf8"));
export const ROOT = fileURLToPath(new URL("../../../", import.meta.url));
export const PLATFORMS = ["meta", "ctv_roku", "ctv_firetv", "ctv_samsung"] as const;
export type Platform = (typeof PLATFORMS)[number];
export type Renderer = (p: AdProps, r: Ratio, out: string, log: (s: string) => void) => Promise<Rendered>;

/** A request that cannot be carried out, with words for the person who made it. */
export class Refused extends Error {
  code: number;
  constructor(code: number, message: string) { super(message); this.code = code; }
}

export interface Options { db: Db; meta: MetaAds; baseUrl: string; outDir?: string; renderer?: Renderer; log?: (s: string) => void }

export class AdsPlatform {
  readonly db: Db;
  readonly meta: MetaAds;
  readonly baseUrl: string;
  readonly outDir: string;
  private renderer: Renderer;
  private log: (s: string) => void;
  private running = new Map<string, Promise<unknown>>();

  constructor(o: Options) {
    this.db = o.db; this.meta = o.meta; this.baseUrl = o.baseUrl.replace(/\/$/, "");
    this.outDir = o.outDir ?? path.join(ROOT, "out"); this.renderer = o.renderer ?? render; this.log = o.log ?? (() => {});
  }

  async seed(): Promise<void> {
    for (const raw of data("products.json")) {
      const p = Product.parse(raw);
      await this.db.query("INSERT INTO products (sku, data) VALUES ($1, $2) ON CONFLICT (sku) DO UPDATE SET data = EXCLUDED.data, updated_at = NOW()", [p.sku, JSON.stringify(p)]);
    }
    const b = BrandKit.parse(data("brand-kit.json"));
    await this.db.query(
      `INSERT INTO brand_kits (brand_name, primary_color, secondary_color, accent_color, background_color, font_family, logo_svg_url, fda_disclaimer)
       VALUES ($1,$2,$3,$4,$5,$6,$7,$8) ON CONFLICT (brand_name) DO UPDATE SET primary_color = EXCLUDED.primary_color, secondary_color = EXCLUDED.secondary_color,
         accent_color = EXCLUDED.accent_color, background_color = EXCLUDED.background_color, logo_svg_url = EXCLUDED.logo_svg_url,
         fda_disclaimer = EXCLUDED.fda_disclaimer, updated_at = NOW()`,
      [b.brandName, b.primaryColor, b.secondaryColor, b.accentColor, b.backgroundColor, b.fontFamily, b.logoUrl, b.fdaDisclaimer]);
  }

  async product(sku: string): Promise<Product> {
    const [r] = await this.db.query("SELECT data FROM products WHERE sku = $1", [sku]);
    if (!r) throw new Refused(404, `There is no product ${sku}.`);
    return Product.parse(r.data);
  }

  private async brand(): Promise<{ id: string; kit: BrandKit }> {
    const [r] = await this.db.query("SELECT * FROM brand_kits ORDER BY created_at LIMIT 1");
    if (!r) throw new Refused(409, "There is no brand kit yet.");
    return { id: r.id, kit: BrandKit.parse({ brandName: r.brand_name, primaryColor: r.primary_color, secondaryColor: r.secondary_color, accentColor: r.accent_color,
      backgroundColor: r.background_color, fontFamily: r.font_family, logoUrl: r.logo_svg_url, fdaDisclaimer: r.fda_disclaimer }) };
  }

  async scanCompetitors(sku: string): Promise<number> { return scan(this.db, await this.product(sku)); }

  /** Writes, checks and renders. The same inputs give the creative we already have, at no cost. */
  async generate(sku: string, ratios: Ratio[]): Promise<{ id: string; ratio: Ratio; reused: boolean }[]> {
    // Two requests for one SKU wait for each other, so neither pays for what the other is making.
    const before = this.running.get(sku) ?? Promise.resolve();
    const job = before.catch(() => {}).then(() => this.generateNow(sku, ratios));
    this.running.set(sku, job);
    return job;
  }

  private async generateNow(sku: string, ratios: Ratio[]) {
    const product = await this.product(sku);
    const brand = await this.brand();
    const competitor = await topCompetitor(this.db, product.category);
    const writer = defaultWriter();
    const script = createHash("sha256").update(stable([product, brand.kit, competitor, writer.name])).digest("hex");
    const [sibling] = await this.db.query("SELECT storyboard_json, written_by FROM video_creatives WHERE product_sku = $1 AND storyboard_json->>'script' = $2 AND compliance_status <> 'rejected' LIMIT 1", [sku, script]);
    let board = sibling?.storyboard_json.board;
    if (!board) {
      const w = await generateStoryboard(product, brand.kit, competitor, writer);
      board = w.board;
      this.log(`Storyboard by ${w.writtenBy}, draft ${w.attempts}, passed the claims firewall`);
    }
    const out: { id: string; ratio: Ratio; reused: boolean }[] = [];
    for (const ratio of ratios) {
      const props = await buildProps(product, brand.kit, board, ratio);
      const hash = createHash("sha256").update(script + renderKey(props, ratio)).digest("hex");
      const [had] = await this.db.query("SELECT id FROM video_creatives WHERE params_hash = $1", [hash]);
      if (had) { out.push({ id: had.id, ratio, reused: true }); continue; }
      const file = await this.renderer(props, ratio, this.outDir, this.log);
      const used = new Set(board.scenes.map((s: { evidenceId: string | null }) => s.evidenceId));
      const [made] = await this.db.query(
        `INSERT INTO video_creatives (product_sku, brand_kit_id, aspect_ratio, params_hash, written_by, storyboard_json, citations, coa_url, rendered_video_url, thumbnail_url)
         VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10) RETURNING id`,
        [sku, brand.id, ratio, hash, writer.name, JSON.stringify({ script, board }), JSON.stringify(product.evidence.filter((e) => used.has(e.id))), product.coaUrl,
          `/media/${path.basename(file.video)}`, `/media/${path.basename(file.poster)}`]);
      out.push({ id: made!.id, ratio, reused: file.reused });
    }
    return out;
  }

  /** A person decides. The firewall runs again first, because the product record may have changed. */
  async review(id: string, approve: boolean, reviewer: string): Promise<Row> {
    const [c] = await this.db.query("SELECT * FROM video_creatives WHERE id = $1", [id]);
    if (!c) throw new Refused(404, "There is no such creative.");
    const problems = checkStoryboard(c.storyboard_json.board, await this.product(c.product_sku));
    const status = approve && !problems.length ? "approved" : "rejected";
    const [r] = await this.db.query(
      `UPDATE video_creatives SET compliance_status = $2, compliance_violations = $3, reviewed_by = $4, reviewed_at = NOW(), updated_at = NOW() WHERE id = $1 RETURNING id, compliance_status, compliance_violations`,
      [id, status, problems, reviewer]);
    if (approve && problems.length) throw new Refused(409, `It can't be approved: ${problems.join(" ")}`);
    return r!;
  }

  /** Makes campaigns in draft. Nothing runs until somebody calls `start`. */
  async launch(o: { sku: string; platforms: Platform[]; dailyBudgetCents: number }): Promise<Row[]> {
    const product = await this.product(o.sku);
    const out: Row[] = [];
    for (const platform of new Set(o.platforms)) {
      const ratio = platform === "meta" ? "9:16" : "16:9";
      const [c] = await this.db.query("SELECT * FROM video_creatives WHERE product_sku = $1 AND aspect_ratio = $2 AND compliance_status = 'approved' ORDER BY reviewed_at DESC LIMIT 1", [o.sku, ratio]);
      if (!c) throw new Refused(409, `There is no approved ${ratio} video of ${o.sku} for ${platform}.`);
      const [open] = await this.db.query(
        `SELECT c.* FROM ad_campaigns c JOIN campaign_creatives cc ON cc.campaign_id = c.id WHERE c.platform = $1 AND cc.creative_id = $2 AND c.status IN ('draft','active')`, [platform, c.id]);
      if (open) { out.push(open); continue; }
      const name = `${product.name} - ${platform}`;
      const board = c.storyboard_json.board;
      const ad = platform === "meta" ? await this.meta.launchVideoAd({
        name, videoFile: path.join(this.outDir, path.basename(c.rendered_video_url)), posterUrl: this.baseUrl + c.thumbnail_url,
        primaryText: `${board.scenes[1].voiceover} ${product.labelWarning}`, headline: board.scenes[3].headline, landingPageUrl: product.productUrl, dailyBudgetCents: o.dailyBudgetCents,
      }) : null;
      const [made] = await this.db.query(
        `INSERT INTO ad_campaigns (name, platform, daily_budget_cents, external_campaign_id, external_adset_id, simulated) VALUES ($1,$2,$3,$4,$5,$6) RETURNING *`,
        [name, platform, o.dailyBudgetCents, ad?.campaignId ?? null, ad?.adSetId ?? null, platform === "meta" ? this.meta.simulated : true]);
      await this.db.query("INSERT INTO campaign_creatives (campaign_id, creative_id, external_ad_id, vast_tag_url) VALUES ($1,$2,$3,$4)",
        [made!.id, c.id, ad?.adId ?? null, platform === "meta" ? null : `${this.baseUrl}/v1/vast/${made!.id}/${c.id}.xml`]);
      out.push(made!);
    }
    return out;
  }

  async start(campaignId: string): Promise<Row> {
    const [c] = await this.db.query(
      `SELECT c.*, cc.external_ad_id, v.compliance_status FROM ad_campaigns c JOIN campaign_creatives cc ON cc.campaign_id = c.id JOIN video_creatives v ON v.id = cc.creative_id WHERE c.id = $1`, [campaignId]);
    if (!c) throw new Refused(404, "There is no such campaign.");
    if (c.compliance_status !== "approved") throw new Refused(409, "Its video is no longer approved.");
    if (c.status !== "draft") throw new Refused(409, `The campaign is ${c.status}, so it can't be started.`);
    if (c.platform === "meta") for (const id of [c.external_ad_id, c.external_adset_id, c.external_campaign_id]) await this.meta.setStatus(id, "ACTIVE");
    const [r] = await this.db.query("UPDATE ad_campaigns SET status = 'active', updated_at = NOW() WHERE id = $1 RETURNING id, status", [campaignId]);
    return r!;
  }

  /** Null when there is nothing to show: a stopped campaign must not serve its ad. */
  async vast(campaignId: string, creativeId: string): Promise<string | null> {
    const [r] = await this.db.query(
      `SELECT c.name, v.duration_seconds, v.rendered_video_url, v.product_sku, b.brand_name FROM campaign_creatives cc JOIN ad_campaigns c ON c.id = cc.campaign_id
       JOIN video_creatives v ON v.id = cc.creative_id JOIN brand_kits b ON b.id = v.brand_kit_id
       WHERE cc.campaign_id = $1 AND cc.creative_id = $2 AND cc.active AND c.status = 'active' AND c.platform <> 'meta' AND v.compliance_status = 'approved'`, [campaignId, creativeId]);
    if (!r) return null;
    return buildVast({ campaignId, creativeId, adTitle: r.name, advertiser: r.brand_name, seconds: r.duration_seconds, mediaUrl: this.baseUrl + r.rendered_video_url,
      bytes: statSync(path.join(this.outDir, path.basename(r.rendered_video_url))).size, landingPageUrl: (await this.product(r.product_sku)).productUrl, baseUrl: this.baseUrl });
  }

  /** Counts an event of a pair that exists. Anything else is ignored. */
  async track(event: AdEvent, campaignId: string, creativeId: string): Promise<void> {
    const column = { impression: "impressions", complete: "completions" }[event as string];
    const [known] = await this.db.query("SELECT 1 FROM campaign_creatives WHERE campaign_id = $1 AND creative_id = $2", [campaignId, creativeId]);
    if (!known) return;
    if (column) await this.db.query(`UPDATE campaign_creatives SET ${column} = ${column} + 1, updated_at = NOW() WHERE campaign_id = $1 AND creative_id = $2`, [campaignId, creativeId]);
    await this.db.query(`INSERT INTO ad_events VALUES ($1,$2,$3,1) ON CONFLICT (campaign_id, creative_id, event) DO UPDATE SET total = ad_events.total + 1`, [campaignId, creativeId, event]);
  }

  /** Fills running simulated campaigns with made-up results. It never touches a real campaign. */
  async simulateDelivery(sku: string): Promise<void> {
    const days = data("simulated-delivery.json");
    for (const p of PLATFORMS) {
      const d = days[p];
      await this.db.query(
        `UPDATE campaign_creatives cc SET impressions = $2, completions = $3, spend_cents = $4, attributed_revenue_cents = $5, updated_at = NOW()
         FROM ad_campaigns c, video_creatives v WHERE c.id = cc.campaign_id AND v.id = cc.creative_id AND c.platform = $1 AND v.product_sku = $6 AND c.simulated AND c.status = 'active'`,
        [p, d.impressions, d.completions, d.spend_cents, d.attributed_revenue_cents, sku]);
    }
  }

  optimize() { return optimize(this.db, this.meta); }

  skus(): Promise<Row[]> {
    return this.db.query(`SELECT p.sku, p.data->>'name' AS name, p.data->>'brand' AS brand, COUNT(v.id)::int AS videos,
      COUNT(v.id) FILTER (WHERE v.compliance_status = 'approved')::int AS approved FROM products p LEFT JOIN video_creatives v ON v.product_sku = p.sku GROUP BY p.sku ORDER BY p.sku`);
  }

  /** Everything the page shows for one SKU. */
  async overview(sku: string) {
    const product = await this.product(sku);
    const creatives = (await this.db.query("SELECT * FROM video_creatives WHERE product_sku = $1 ORDER BY created_at DESC, aspect_ratio", [sku])).map((c) => ({
      id: c.id as string, ratio: c.aspect_ratio as Ratio, video: c.rendered_video_url as string, poster: c.thumbnail_url as string, writtenBy: c.written_by as string,
      status: c.compliance_status as string, problems: checkStoryboard(c.storyboard_json.board, product), reviewedBy: c.reviewed_by as string | null, board: c.storyboard_json.board as AdProps["board"] }));
    const rows = await this.db.query(
      `SELECT c.*, cc.creative_id, cc.impressions, cc.completions, cc.spend_cents, cc.attributed_revenue_cents, cc.current_roas, cc.vast_tag_url,
         (SELECT row_to_json(d) FROM (SELECT action, reason, budget_cents FROM optimizer_decisions o WHERE o.campaign_id = c.id ORDER BY o.id DESC LIMIT 1) d) AS decision
       FROM ad_campaigns c JOIN campaign_creatives cc ON cc.campaign_id = c.id JOIN video_creatives v ON v.id = cc.creative_id WHERE v.product_sku = $1 ORDER BY c.created_at`, [sku]);
    const campaigns = rows.map((c) => ({
      id: c.id as string, platform: c.platform as Platform, status: c.status as string, simulated: c.simulated as boolean, budgetCents: Number(c.daily_budget_cents),
      impressions: Number(c.impressions), completions: Number(c.completions), spendCents: Number(c.spend_cents), revenueCents: Number(c.attributed_revenue_cents), roas: Number(c.current_roas),
      vastUrl: c.vast_tag_url as string | null, decision: c.decision as { action: string; reason: string; budget_cents: number } | null,
      deal: c.vast_tag_url ? buildDeal({ id: c.id, name: c.name, platform: c.platform, dailyBudgetCents: Number(c.daily_budget_cents) }, c.vast_tag_url) : null }));
    const live = rows.find((c) => c.vast_tag_url && c.status === "active");
    const competitors = await this.db.query("SELECT competitor_name, source_platform, transcript, hook_summary, duration_seconds, identified_gaps, simulated FROM competitor_videos WHERE category = $1 ORDER BY performance_score DESC NULLS LAST", [product.category]);
    return { product, brand: (await this.brand()).kit, creatives, campaigns, competitors: competitors.slice(0, 5), vast: live ? await this.vast(live.id, live.creative_id) : null };
  }
}
export type Overview = Awaited<ReturnType<AdsPlatform["overview"]>>;
