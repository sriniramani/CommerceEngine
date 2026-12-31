import type { BrandKit, Product, Storyboard } from "../../script-engine/src/schemas.ts";

export type Ratio = "9:16" | "16:9";
export interface Word { text: string; start: number; end: number }
export interface Voice { file: string; seconds: number; words: Word[] }
export type AdProps = {
  product: Product;
  brand: BrandKit;
  board: Storyboard;
  /** One entry for each scene. Null means the scene is silent and shows its words only. */
  voices: (Voice | null)[];
};
/** JSON with its keys in order. PostgreSQL stores keys in its own order, and a cache key must not care. */
export const stable = (v: unknown): string =>
  JSON.stringify(v, (_k, x) => (x && typeof x === "object" && !Array.isArray(x) ? Object.fromEntries(Object.entries(x).sort(([a], [b]) => (a < b ? -1 : 1))) : x));
export const FPS = 30;
export const COMPOSITION = { "9:16": "SupplementAdVertical", "16:9": "SupplementAdCTV" } as const;
/** What is said in each scene. Only the last one differs between a TV and a phone. */
export const spoken = (b: Storyboard, r: Ratio) => b.scenes.map((s, i) => (i === 3 && r === "9:16" ? b.phoneCallToAction : s.voiceover));
