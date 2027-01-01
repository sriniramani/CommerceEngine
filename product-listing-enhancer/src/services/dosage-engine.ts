// How much to take and how much to order. Fixed rules, no model.
// The product page carries this very file, so the page and the server can't disagree. That is why
// it imports nothing except types.
import type { z } from "zod";
import type { DosageResult as ResultSchema, Shopper as ShopperSchema } from "../schemas/dosage-calculator.ts";
import type { Goal, Sku } from "../schemas/sku.ts";

export type Shopper = z.input<typeof ShopperSchema>;
export type DosageResult = z.infer<typeof ResultSchema>;
export type DoseFacts = Pick<Sku, "priceCents" | "servingsPerContainer" | "servingRules" | "weightRule" | "limits" | "forChildren" | "blocked" | "askFirst"> & { unit: { count: number; name: string } };

export const KG_PER_LB = 0.45359237;
export const ADULT = 18;
export const DISCLAIMER = "This is not medical advice. Follow the label, and ask a pharmacist or doctor if you are not sure.";
const GOAL_NAMES: Record<Goal, string> = { general_wellness: "general wellness", recovery: "recovery", performance: "performance", targeted_support: "targeted support" };

const tidy = (n: number) => +n.toFixed(2);
const many = (n: number, word: string) => `${tidy(n)} ${n === 1 ? word : word === "gummy" ? "gummies" : `${word}s`}`;

/** The most servings a day that the label and every adult daily limit allow. */
export function ceiling(p: DoseFacts): { servings: number; why: string } | null {
  if (!p.servingRules) return null;
  let servings = Math.min(p.servingRules.max, p.servingRules.dailyLimit);
  let why = "";
  for (const l of p.limits) {
    if (!l.perServingMg || l.perServingMg * servings <= l.limitMg * 1.001) continue; // leaves room for rounding on the label
    servings = l.limitMg * 1.001 / l.perServingMg;
    why = `The label allows more, but that would pass the adult daily limit for ${l.nutrient.startsWith("Vitamin") ? l.nutrient.replace("V", "v") : l.nutrient.toLowerCase()}.`;
  }
  const step = 1 / p.unit.count; // nobody can take part of a capsule
  return { servings: Math.floor(servings / step + 1e-9) * step, why };
}

export function calculate(p: DoseFacts, s: Shopper): DosageResult {
  const out: DosageResult = { status: "ok", message: "", recommendedDailyServings: null, amountText: "", reasons: [], redFlags: [], order: null, disclaimer: DISCLAIMER };
  const stop = (status: DosageResult["status"], message: string): DosageResult => ({ ...out, status, message, recommendedDailyServings: null, amountText: "", reasons: [], order: null });
  const kg = s.weightUnit === "lbs" ? s.weight * KG_PER_LB : s.weight;
  const goal = s.goal ?? "general_wellness";

  if (!(s.age >= 0 && s.age <= 120) || !(kg >= 2 && kg <= 400)) return stop("no_amount", "Check the age and weight.");
  if (p.blocked) return stop("not_for_you", p.blocked);
  if (p.forChildren) return stop("ask_first", "This product is for children. Ask a pediatrician or pharmacist for the amount.");
  if (s.age < ADULT) return stop("not_for_you", "We only work out amounts for adults. For anyone under 18, ask a doctor or pharmacist.");

  if (s.pregnantOrNursing) out.redFlags.push("You are pregnant or nursing.");
  if (s.takesMedicine) out.redFlags.push("You take prescription medicine.");
  if (s.hasCondition) out.redFlags.push("You have a health condition.");
  if (out.redFlags.length) return stop("ask_first", "Ask a doctor or pharmacist before you take this. Show them the label.");

  const top = ceiling(p), rules = p.servingRules;
  if (!top || !rules) return stop("no_amount", "The label doesn't give one clear daily amount, so we don't suggest one. Follow the package, or ask a pharmacist.");
  if (top.servings < rules.min - 1e-9) return stop("not_for_you", "The smallest amount on the label is above the adult daily limit. Ask a pharmacist.");

  let servings = rules.min;
  const w = p.weightRule;
  if (w && w.goals.includes(goal)) {
    const aim = kg * w.mgPerKg / w.mgPerServing, step = 1 / p.unit.count;
    servings = Math.min(Math.max(Math.floor(aim / step + 1e-9) * step, rules.min), top.servings);
    out.reasons.push(`For ${GOAL_NAMES[goal]}, a published guide gives ${w.mgPerKg} mg for each kg of body weight. At ${Math.round(kg)} kg that is ${tidy(kg * w.mgPerKg / 1000)} g.`);
    if (aim > top.servings) out.reasons.push(`The limit is ${many(top.servings, "serving")} a day, so we stop there.`);
    if (aim < rules.min) out.reasons.push("The label's smallest amount is higher, so we use that.");
  } else if (rules.min < rules.max) {
    out.reasons.push(`The label gives ${tidy(rules.min)} to ${many(rules.max, "serving")} a day. We start with the lowest.`);
  } else out.reasons.push("This is the amount on the label.");
  if (!w) out.reasons.push("The label doesn't set amounts by weight or goal.");
  if (top.why) out.reasons.push(top.why);
  if (s.age >= 65) out.redFlags.push("Over 65, it is worth asking a pharmacist first.");

  out.recommendedDailyServings = tidy(servings);
  out.amountText = `${many(servings * p.unit.count, p.unit.name)} a day`;
  out.message = `Take ${out.amountText}.`;

  const days = s.frequencyDaysPerWeek ?? 7, horizon = s.supplyHorizonDays ?? 30;
  if (p.servingsPerContainer) {
    const weeklyServings = servings * days;
    // Multiplied first: dividing by 7 first can leave a tiny rest that adds a whole serving.
    const servingsNeeded = Math.ceil(weeklyServings * horizon / 7 - 1e-9);
    const unitsToOrder = Math.ceil(servingsNeeded / p.servingsPerContainer - 1e-9);
    const daysOfSupply = Math.floor(unitsToOrder * p.servingsPerContainer / weeklyServings * 7 + 1e-9);
    out.order = {
      weeklyServings: tidy(weeklyServings), servingsNeeded, unitsToOrder, daysOfSupply,
      totalCents: unitsToOrder * p.priceCents, costPerServingCents: tidy(p.priceCents / p.servingsPerContainer),
      tip: daysOfSupply > horizon * 1.5 ? `This lasts about ${daysOfSupply} days. You don't need a subscription yet.` : `Order again in about ${Math.max(daysOfSupply - 7, 1)} days.`,
    };
  } else out.reasons.push("The package doesn't say how many servings it holds, so we can't work out an order.");
  return out;
}

/**
 * The result in plain sentences. A model may reword it, but it never sees the shopper's age, weight
 * or answers, and its version is used only if every number is still the same.
 */
export async function explain(r: DosageResult, reword?: (text: string) => Promise<string>): Promise<string> {
  const order = r.order && `Order ${r.order.unitsToOrder} for ${r.order.servingsNeeded} servings. ${r.order.tip}`;
  const plain = [r.message, order].filter(Boolean).join(" ");
  if (!reword || r.status !== "ok") return `${plain} ${r.disclaimer}`;
  const numbers = (t: string) => (t.match(/\d+(?:\.\d+)?/g) ?? []).sort().join();
  const text = await reword(plain).catch(() => plain);
  return `${numbers(text) === numbers(plain) ? text.trim() : plain} ${r.disclaimer}`;
}
