// Competitor scout. Offline it reads made-up ads from data/competitors.json, marked simulated.
// With keys it reads two official APIs. It never scrapes a page.
import { readFileSync } from "node:fs";
import type { Db } from "@ads/db/index.ts";
import type { Competitor, Product } from "@ads/script-engine/schemas.ts";

export interface FoundAd {
  source_platform: "meta_ad_lib" | "youtube_shorts";
  competitor_name: string;
  video_url: string;
  transcript: string | null;
  hook_summary: string | null;
  cta_text: string | null;
  duration_seconds: number | null;
  performance_score: number | null;
  simulated: boolean;
}

/** What the ad leaves out. With no transcript there is nothing to judge, so there are no gaps. */
export function findGaps(transcript: string | null, p: Product): string[] {
  if (!transcript) return [];
  const t = transcript.toLowerCase();
  const gaps: string[] = [];
  if (!t.includes(p.ingredient.form.toLowerCase())) gaps.push(`Doesn't name the form of ${p.ingredient.nutrient.toLowerCase()}`);
  if (!/\b(elemental|of which)\b/.test(t) && /\d+\s*(mg|milligrams)/.test(t)) gaps.push("Gives one big number, not the amount of the nutrient itself");
  if (!/\b(nih|study|studies|source|nsf|usp|lab report|certificate)\b/.test(t)) gaps.push("Cites no source");
  return gaps;
}

async function getJson(url: string, headers: Record<string, string> = {}): Promise<any> {
  const r = await fetch(url, { headers, signal: AbortSignal.timeout(20_000) });
  if (!r.ok) throw new Error(`${new URL(url).hostname} answered ${r.status}`);
  return r.json();
}

async function youtube(topic: string, key: string): Promise<FoundAd[]> {
  const q = new URLSearchParams({ part: "snippet", q: `${topic} supplement`, type: "video", videoDuration: "short", maxResults: "15" });
  const found = await getJson(`https://www.googleapis.com/youtube/v3/search?${q}`, { "x-goog-api-key": key });
  const ids = found.items.map((x: any) => x.id.videoId).join(",");
  if (!ids) return [];
  const more = await getJson(`https://www.googleapis.com/youtube/v3/videos?part=snippet,contentDetails,statistics&id=${ids}`, { "x-goog-api-key": key });
  return more.items.flatMap((v: any): FoundAd[] => {
    const [, m = "0", s = "0"] = /^PT(?:(\d+)M)?(?:(\d+)S)?$/.exec(v.contentDetails.duration) ?? [];
    const seconds = Number(m) * 60 + Number(s);
    if (!seconds || seconds > 30) return [];
    // YouTube gives no transcript of other people's videos, so the title stands in for the hook.
    return [{ source_platform: "youtube_shorts", competitor_name: v.snippet.channelTitle, video_url: `https://www.youtube.com/shorts/${v.id}`,
      transcript: null, hook_summary: v.snippet.title, cta_text: null, duration_seconds: seconds,
      performance_score: Math.min(10, Math.log10(1 + Number(v.statistics.viewCount ?? 0))), simulated: false }];
  });
}

async function metaLibrary(topic: string, token: string): Promise<FoundAd[]> {
  const q = new URLSearchParams({ search_terms: topic, ad_reached_countries: '["US"]', ad_type: "ALL", media_type: "VIDEO", limit: "15",
    fields: "id,page_name,ad_creative_bodies,ad_creative_link_titles" });
  const found = await getJson(`https://graph.facebook.com/${process.env.META_API_VERSION ?? "v27.0"}/ads_archive?${q}`, { authorization: `Bearer ${token}` });
  return found.data.map((a: any): FoundAd => ({ source_platform: "meta_ad_lib", competitor_name: a.page_name,
    video_url: `https://www.facebook.com/ads/library/?id=${a.id}`, transcript: null, hook_summary: a.ad_creative_bodies?.[0] ?? null,
    cta_text: a.ad_creative_link_titles?.[0] ?? null, duration_seconds: null, performance_score: null, simulated: false }));
}

export async function scan(db: Db, p: Product): Promise<number> {
  const { YOUTUBE_API_KEY: yt, META_AD_LIBRARY_TOKEN: meta } = process.env;
  const topic = p.ingredient.nutrient.toLowerCase();
  const ads: FoundAd[] = yt || meta
    ? (await Promise.all([yt ? youtube(topic, yt) : [], meta ? metaLibrary(topic, meta) : []])).flat()
    : JSON.parse(readFileSync(new URL("../../../data/competitors.json", import.meta.url), "utf8"))[p.category] ?? [];
  for (const a of ads)
    await db.query(
      `INSERT INTO competitor_videos (source_platform, competitor_name, category, video_url, transcript, hook_summary, cta_text,
         duration_seconds, performance_score, identified_gaps, simulated) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11)
       ON CONFLICT (video_url) DO UPDATE SET transcript = EXCLUDED.transcript, performance_score = EXCLUDED.performance_score,
         identified_gaps = EXCLUDED.identified_gaps, captured_at = NOW()`,
      [a.source_platform, a.competitor_name, p.category, a.video_url, a.transcript, a.hook_summary, a.cta_text, a.duration_seconds,
        a.performance_score, findGaps(a.transcript, p), a.simulated]);
  return ads.length;
}

export async function topCompetitor(db: Db, category: string): Promise<Competitor | null> {
  const [r] = await db.query("SELECT * FROM competitor_videos WHERE category = $1 ORDER BY performance_score DESC NULLS LAST LIMIT 1", [category]);
  return r ? { competitorName: r.competitor_name, hookSummary: r.hook_summary ?? "", identifiedGaps: r.identified_gaps, simulated: r.simulated } : null;
}
