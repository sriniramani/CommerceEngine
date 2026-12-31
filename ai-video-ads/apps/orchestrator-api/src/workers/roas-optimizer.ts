// Hourly budget rules. Plain arithmetic, so every decision can be explained.
import type { Db } from "@ads/db/index.ts";
import type { MetaAds } from "../adapters/meta-marketing.ts";

export const RULES = {
  minSpendCents: 5_000,
  killRoas: 1.2,
  scaleRoas: 3,
  multiplier: 1.25,
  maxDailyBudgetCents: 500_000,
  /** Without a rest, an hourly job would raise a budget 25% every hour: 212 times in a day. */
  restHours: 24,
};
export type Action = "PAUSE" | "SCALE_UP" | "HOLD" | "SKIPPED_LOW_SPEND";
export interface Decision { campaignId: string; creativeId: string; campaign: string; platform: string; roas: number; action: Action; reason: string; budgetCents: number }

export function decide(spendCents: number, roas: number, rested: boolean, budgetCents: number, r = RULES): { action: Action; reason: string } {
  const x = roas.toFixed(2);
  if (spendCents < r.minSpendCents) return { action: "SKIPPED_LOW_SPEND", reason: `Spent $${(spendCents / 100).toFixed(2)}. We judge from $${r.minSpendCents / 100}.` };
  if (roas < r.killRoas) return { action: "PAUSE", reason: `Earns $${x} for each $1. The floor is $${r.killRoas.toFixed(2)}.` };
  if (roas < r.scaleRoas) return { action: "HOLD", reason: `Earns $${x} for each $1, between the floor and the $${r.scaleRoas.toFixed(2)} we raise at.` };
  if (budgetCents >= r.maxDailyBudgetCents) return { action: "HOLD", reason: `Earns $${x} for each $1, and the budget is at its ceiling.` };
  if (!rested) return { action: "HOLD", reason: `Earns $${x} for each $1. The budget was raised in the last ${r.restHours} hours.` };
  return { action: "SCALE_UP", reason: `Earns $${x} for each $1.` };
}

export async function optimize(db: Db, meta: MetaAds, r = RULES): Promise<Decision[]> {
  const rows = await db.query(
    `SELECT cc.campaign_id, cc.creative_id, cc.external_ad_id, cc.spend_cents, cc.current_roas, c.name, c.platform, c.daily_budget_cents, c.external_adset_id,
            (c.scaled_at IS NULL OR c.scaled_at < NOW() - make_interval(hours => $1)) AS rested
     FROM campaign_creatives cc JOIN ad_campaigns c ON c.id = cc.campaign_id
     WHERE c.status = 'active' AND cc.active ORDER BY c.created_at, cc.current_roas DESC`, [r.restHours]);
  const out: Decision[] = [];
  const raised = new Set<string>();
  for (const x of rows) {
    let budget = Number(x.daily_budget_cents);
    const roas = Number(x.current_roas);
    const { action, reason } = decide(Number(x.spend_cents), roas, x.rested && !raised.has(x.campaign_id), budget, r);
    const isMeta = x.platform === "meta";
    if (action === "PAUSE") {
      if (isMeta && x.external_ad_id) await meta.setStatus(x.external_ad_id, "PAUSED");
      await db.query("UPDATE campaign_creatives SET active = FALSE, updated_at = NOW() WHERE campaign_id = $1 AND creative_id = $2", [x.campaign_id, x.creative_id]);
      // One weak video doesn't stop the others. The campaign stops with its last video.
      await db.query(`UPDATE ad_campaigns SET status = 'paused', updated_at = NOW() WHERE id = $1
        AND NOT EXISTS (SELECT 1 FROM campaign_creatives WHERE campaign_id = $1 AND active)`, [x.campaign_id]);
    } else if (action === "SCALE_UP") {
      budget = Math.min(Math.round(budget * r.multiplier), r.maxDailyBudgetCents);
      if (isMeta && x.external_adset_id) await meta.setDailyBudget(x.external_adset_id, budget);
      await db.query("UPDATE ad_campaigns SET daily_budget_cents = $1, scaled_at = NOW(), updated_at = NOW() WHERE id = $2", [budget, x.campaign_id]);
      raised.add(x.campaign_id);
    }
    await db.query("INSERT INTO optimizer_decisions (campaign_id, creative_id, action, roas, reason, budget_cents) VALUES ($1,$2,$3,$4,$5,$6)", [x.campaign_id, x.creative_id, action, roas, reason, budget]);
    out.push({ campaignId: x.campaign_id, creativeId: x.creative_id, campaign: x.name, platform: x.platform, roas, action, reason, budgetCents: budget });
  }
  return out;
}
