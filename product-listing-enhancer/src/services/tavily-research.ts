// Finds sources for one product. Everything a page says later has to point at one of these.
import { tavily } from "@tavily/core";
import { config } from "../config.ts";
import type { Sku } from "../schemas/sku.ts";

/** A source with the text we read. `use` says what the writer may take from it. */
export interface Passage { id: string; label: string; url: string; text: string; retrievedAt: string; use: "facts" | "health" | "shopping" }
export interface Research { passages: Passage[]; notes: string[] }
export type TavilyLike = Pick<ReturnType<typeof tavily>, "search" | "extract">;

/** Only these may support a statement about health. */
const AUTHORITIES = ["ods.od.nih.gov", "nccih.nih.gov", "medlineplus.gov", "pubmed.ncbi.nlm.nih.gov", "pmc.ncbi.nlm.nih.gov", "examine.com"];
const MOST_TEXT = 6000;

const isAuthority = (url: string) => {
  const u = URL.parse(url);
  return u?.protocol === "https:" && AUTHORITIES.some((d) => u.hostname === d || u.hostname.endsWith(`.${d}`));
};

/** What we already hold: the label, the store page and NIH's words, each with its address. */
export function heldSources(sku: Sku, now = new Date().toISOString()): Passage[] {
  const held: Passage[] = sku.sources.map((s) => ({ ...s, text: "", retrievedAt: now, use: "facts" }));
  const byUrl = new Map<string, Passage>();
  for (const e of sku.evidence) {
    const same = byUrl.get(e.url);
    if (same) { if (!same.text.includes(e.quote)) same.text += ` ${e.quote}`; continue; }
    byUrl.set(e.url, { id: `nih-${byUrl.size + 1}`, label: `${e.ingredient}: ${new URL(e.url).hostname.replace("www.", "")}`, url: e.url, text: e.quote, retrievedAt: now, use: "health" });
  }
  const w = sku.weightRule;
  return [...held, ...byUrl.values(), ...(w ? [{ id: "weight-rule", label: w.label, url: w.url, text: w.quote, retrievedAt: now, use: "health" as const }] : [])];
}

export async function research(sku: Sku, o: { dryRun: boolean; client?: TavilyLike }): Promise<Research> {
  const passages = heldSources(sku);
  if (o.dryRun) return { passages, notes: ["Dry run: no web search. The sources are the ones we already hold."] };
  const client = o.client ?? tavily({ apiKey: config.TAVILY_API_KEY });
  const main = sku.evidence[0]?.ingredient ?? sku.ingredients[0]?.name ?? sku.title;
  const fresh = { searchDepth: "advanced", maxAgeHours: config.TAVILY_MAX_AGE_HOURS } as const;
  const searches = await Promise.allSettled([
    client.search(`${main} supplement function in the body, evidence, recommended intake`, { ...fresh, maxResults: 6, includeDomains: AUTHORITIES }),
    client.search(`${main} common questions, when to take it, what to take it with`, { ...fresh, maxResults: 5 }),
    client.search(`${sku.title} compared with alternatives price`, { ...fresh, maxResults: 5 }),
  ]);
  const notes = searches.flatMap((s, i) => (s.status === "rejected" ? [`Search ${i + 1} of 3 failed: ${String(s.reason?.message ?? s.reason).slice(0, 200)}`] : []));
  const found = searches.flatMap((s, i) => (s.status === "fulfilled" ? s.value.results.map((r) => ({ ...r, health: isAuthority(r.url), i })) : []));
  const unique = [...new Map(found.filter((r) => URL.parse(r.url)?.protocol === "https:").map((r) => [r.url, r])).values()];

  const top = unique.filter((r) => r.health).slice(0, 4).map((r) => r.url);
  const full = new Map<string, string>();
  if (top.length) {
    try {
      const pages = await client.extract(top, { extractDepth: "advanced", format: "markdown" });
      for (const p of pages.results) full.set(p.url, p.rawContent);
      for (const f of pages.failedResults) notes.push(`Could not read ${f.url}`);
    } catch (e) { notes.push(`Could not read the top pages: ${(e as Error).message.slice(0, 200)}`); }
  }
  const at = new Date().toISOString();
  const web = unique.map((r, n): Passage => ({
    id: `web-${n + 1}`, label: r.title.slice(0, 160) || new URL(r.url).hostname, url: r.url, text: (full.get(r.url) ?? r.content).slice(0, MOST_TEXT),
    retrievedAt: at, use: r.health ? "health" : "shopping",
  }));
  return { passages: [...passages, ...web], notes };
}
