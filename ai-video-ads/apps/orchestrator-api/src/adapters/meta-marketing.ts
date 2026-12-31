// Meta Marketing API. Without a token nothing leaves the machine: calls go to a stand-in that is marked simulated.
// Everything is created PAUSED, and a person starts it.
import { openAsBlob } from "node:fs";

export interface MetaConfig { token: string; adAccountId: string; pageId: string; pixelId: string | null }
export interface MetaAds {
  simulated: boolean;
  launchVideoAd(o: { name: string; videoFile: string; posterUrl: string; primaryText: string; headline: string; landingPageUrl: string; dailyBudgetCents: number }): Promise<{ campaignId: string; adSetId: string; adId: string }>;
  /** Works for a campaign, an ad set or an ad. */
  setStatus(id: string, status: "ACTIVE" | "PAUSED"): Promise<void>;
  /** The daily budget sits on the ad set, not on the campaign. */
  setDailyBudget(adSetId: string, cents: number): Promise<void>;
}

export function metaFromEnv(): MetaAds {
  const { META_ACCESS_TOKEN: token, META_AD_ACCOUNT_ID: adAccountId, META_PAGE_ID: pageId, META_PIXEL_ID: pixelId } = process.env;
  return token && adAccountId && pageId ? new LiveMeta({ token, adAccountId, pageId, pixelId: pixelId ?? null }) : new MockMeta();
}

export class MockMeta implements MetaAds {
  simulated = true;
  calls: { call: string; args: unknown }[] = [];
  private id(kind: string) { return `simulated_${kind}_${this.calls.length}_${Date.now().toString(36)}`; }
  async launchVideoAd(o: object) {
    this.calls.push({ call: "launchVideoAd", args: o });
    return { campaignId: this.id("campaign"), adSetId: this.id("adset"), adId: this.id("ad") };
  }
  async setStatus(id: string, status: string) { this.calls.push({ call: "setStatus", args: { id, status } }); }
  async setDailyBudget(adSetId: string, cents: number) { this.calls.push({ call: "setDailyBudget", args: { adSetId, cents } }); }
}

export class LiveMeta implements MetaAds {
  simulated = false;
  private c: MetaConfig;
  private send: typeof fetch;
  constructor(c: MetaConfig, send: typeof fetch = fetch) { this.c = c; this.send = send; }

  private async post(path: string, fields: Record<string, unknown>, file?: Blob): Promise<any> {
    const body = new FormData();
    for (const [k, v] of Object.entries(fields)) body.set(k, typeof v === "string" ? v : JSON.stringify(v));
    if (file) body.set("source", file, "ad.mp4");
    const r = await this.send(`https://graph.facebook.com/${process.env.META_API_VERSION ?? "v27.0"}/${path}`, {
      // The token goes in a header, so it never shows up in a logged address.
      method: "POST", headers: { authorization: `Bearer ${this.c.token}` }, body, signal: AbortSignal.timeout(file ? 300_000 : 30_000),
    });
    const got: any = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(`Meta answered ${r.status}: ${got.error?.message ?? "no reason given"}`);
    return got;
  }

  async launchVideoAd(o: Parameters<MetaAds["launchVideoAd"]>[0]) {
    const act = `act_${this.c.adAccountId.replace(/^act_/, "")}`;
    const video = await this.post(`${act}/advideos`, { name: o.name }, await openAsBlob(o.videoFile, { type: "video/mp4" }));
    const sales = Boolean(this.c.pixelId);
    const campaign = await this.post(`${act}/campaigns`, { name: o.name, objective: sales ? "OUTCOME_SALES" : "OUTCOME_TRAFFIC", status: "PAUSED", special_ad_categories: [], is_adset_budget_sharing_enabled: false });
    const adSet = await this.post(`${act}/adsets`, {
      name: `${o.name} - US adults`, campaign_id: campaign.id, status: "PAUSED", daily_budget: o.dailyBudgetCents, billing_event: "IMPRESSIONS",
      bid_strategy: "LOWEST_COST_WITHOUT_CAP", optimization_goal: sales ? "OFFSITE_CONVERSIONS" : "LINK_CLICKS",
      // The label says not under 18.
      targeting: { geo_locations: { countries: ["US"] }, age_min: 18 },
      ...(sales ? { promoted_object: { pixel_id: this.c.pixelId, custom_event_type: "PURCHASE" } } : {}),
    });
    const creative = await this.post(`${act}/adcreatives`, {
      name: o.name,
      object_story_spec: { page_id: this.c.pageId, video_data: { video_id: video.id, image_url: o.posterUrl, message: o.primaryText, title: o.headline, call_to_action: { type: "SHOP_NOW", value: { link: o.landingPageUrl } } } },
    });
    const ad = await this.post(`${act}/ads`, { name: o.name, adset_id: adSet.id, creative: { creative_id: creative.id }, status: "PAUSED" });
    return { campaignId: campaign.id, adSetId: adSet.id, adId: ad.id };
  }
  async setStatus(id: string, status: string) { await this.post(id, { status }); }
  async setDailyBudget(adSetId: string, cents: number) { await this.post(adSetId, { daily_budget: cents }); }
}
