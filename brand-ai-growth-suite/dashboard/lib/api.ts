"use client";
import { useCallback, useEffect, useState } from "react";

export type Scores = { seo: number; aeo: number; geo: number; overall: number };
export type Status =
  | "pending_hitl" | "judging" | "approved" | "publishing" | "published" | "rejected" | "check_platform";
export type Overview = {
  mode: "live" | "demo"; brand: string; person: string; programs: Record<string, string>;
  products: {
    sku: string; name: string; rank: number; units: number; price: number; leader: string | null;
    ours: Scores | null; theirs: Scores | null; projected: Scores | null;
    change: number | null;
  }[];
  progress: { day: string; ours: number | null; leader: number | null }[];
  status: Partial<Record<Status, number>>; log_intact: boolean;
};
export type Row = {
  id: number; sku: string; program: string; channel: string; title: string; status: Status;
  score: number; flags: string[]; rewrites: number; updated_at: string;
};
export type Json = string | number | boolean | null | Json[] | { [k: string]: Json };
export type Judgement = {
  revision: number; model: string; overall: number; impact: number; conversion: number;
  authenticity: number; passed: boolean; flags: string[]; rule_flags: string[]; critique: string;
  text: string;
};
export type Asset = Row & {
  product: string; draft: { [k: string]: Json }; markdown: string; schema: Json; payload: Json;
  strategy: {
    goal: string; budget_allocation: { name: string; percent: number }[];
    target_audience_or_hints: string[]; key_differentiator: string; expected_kpis: string[];
  } | null;
  before: Record<string, Json> | null; budget: number | null; images: string[]; videos: string[];
  advice: string[]; missing: string[]; simulated: boolean;
  snapshot: { items: { [k: string]: Json }[]; note: string } | null;
  targets: { target: string; status: string; folder: string | null }[]; judgements: Judgement[];
};

export async function call<T>(path: string, body?: unknown): Promise<T> {
  const answer = await fetch(`/api/${path}`, body === undefined ? undefined : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  const data = await answer.json().catch(() => null);
  if (!answer.ok) {
    const why = data?.detail;
    throw new Error(typeof why === "string" ? why : `The service answered with error ${answer.status}.`);
  }
  return data as T;
}

export function useApi<T>(path: string | null) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    if (!path) return;
    try {
      setData(await call<T>(path));
      setError("");
    } catch (e) {
      setError(e instanceof Error ? e.message : "The service can't be reached.");
    }
  }, [path]);
  useEffect(() => { setData(null); void load(); }, [load]);
  return { data, error, load };
}

export const CHANNELS: Record<string, string> = {
  pdp: "Product page", blog: "Blog", reddit: "Reddit", facebook: "Facebook", youtube: "YouTube",
  syndication: "Articles", feed: "Product feed", chatgpt: "ChatGPT ads", meta: "Meta ads",
  google: "Google ads", offsite: "Off-site",
};
export const STATUS: Record<Status, string> = {
  pending_hitl: "Needs review", judging: "Being rewritten", approved: "Approved",
  publishing: "Being sent", published: "Published", rejected: "Rejected",
  check_platform: "Check the platform",
};
export const label = (key: string) => {
  const t = key.replaceAll("_", " ");
  return t.charAt(0).toUpperCase() + t.slice(1);
};
/** Only web addresses become links. The text comes from other people's pages. */
export const safe = (url: string) => (/^https?:\/\//.test(url) ? url : undefined);
