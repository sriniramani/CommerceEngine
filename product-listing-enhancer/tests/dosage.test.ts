import { describe, expect, it } from "vitest";
import { catalog } from "../src/catalog.ts";
import { DosageResult, Shopper } from "../src/schemas/dosage-calculator.ts";
import { calculate, ceiling, explain, type Shopper as Input } from "../src/services/dosage-engine.ts";
import { dose, magnesium, sample } from "./helpers.ts";

const adult: Input = { age: 40, weight: 80, weightUnit: "kg" };
const creatine = dose(sample());

describe("how much to take", () => {
  it("starts at the label's smallest amount", () => {
    expect(calculate(creatine, adult)).toMatchObject({ status: "ok", recommendedDailyServings: 3, amountText: "3 scoops a day" });
  });
  it("uses body weight where a source gives a rule, and stays inside the label", () => {
    const at = (weight: number) => calculate(creatine, { ...adult, weight, goal: "performance" }).recommendedDailyServings;
    expect([at(25), at(30), at(39.9), at(45), at(50), at(200)]).toEqual([3, 3, 3, 4, 5, 5]);
  });
  it("gives the same answer in pounds and kilograms", () => {
    const kg = calculate(creatine, { ...adult, weight: 45.5, goal: "recovery" });
    const lbs = calculate(creatine, { ...adult, weight: 45.5 / 0.45359237, weightUnit: "lbs", goal: "recovery" });
    expect(lbs).toEqual(kg);
    expect(kg.recommendedDailyServings).toBe(4);
  });
  it("stops at the adult daily limit even when the label allows more", () => {
    const p = dose(magnesium());
    expect(p.servingRules!.max).toBe(2);
    expect(ceiling(p)).toMatchObject({ servings: 1 });
    expect(calculate(p, adult).reasons.join(" ")).toContain("adult daily limit for magnesium");
  });
  it("gives nothing when the label's smallest amount is over the limit", () => {
    const p = { ...dose(magnesium()), limits: [{ nutrient: "Magnesium", perServingMg: 400, limitMg: 350 }] };
    expect(calculate(p, adult)).toMatchObject({ status: "not_for_you", recommendedDailyServings: null, order: null });
  });
  it("never suggests part of a capsule", () => {
    const p = { ...creatine, unit: { count: 2, name: "capsule" }, servingRules: { min: 0.5, max: 2, dailyLimit: 2 }, weightRule: { ...creatine.weightRule!, mgPerServing: 5000 } };
    expect(calculate(p, { ...adult, weight: 42, goal: "performance" }).amountText).toBe("1 capsule a day");
  });
  it("never passes the label or a daily limit, for any product and shopper", () => {
    let checked = 0;
    for (const s of catalog) for (const weight of [45, 82, 150]) for (const goal of ["general_wellness", "performance"] as const) {
      const p = dose(s), r = calculate(p, { ...adult, weight, goal });
      DosageResult.parse(r);
      if (r.status !== "ok") { expect(r.recommendedDailyServings).toBeNull(); continue; }
      checked++;
      expect(r.recommendedDailyServings!).toBeGreaterThanOrEqual(p.servingRules!.min - 0.01);
      expect(r.recommendedDailyServings!).toBeLessThanOrEqual(Math.min(p.servingRules!.max, p.servingRules!.dailyLimit) + 0.01);
      for (const l of p.limits) if (l.perServingMg) expect(l.perServingMg * r.recommendedDailyServings!).toBeLessThanOrEqual(l.limitMg * 1.002);
    }
    expect(checked).toBeGreaterThan(3000);
  });
});

describe("who gets no amount", () => {
  it.each([0, 12, 17])("age %i", (age) => expect(calculate(creatine, { ...adult, age })).toMatchObject({ status: "not_for_you", recommendedDailyServings: null, order: null }));
  it("18 is an adult", () => expect(calculate(creatine, { ...adult, age: 18 }).status).toBe("ok"));
  it.each(["pregnantOrNursing", "takesMedicine", "hasCondition"] as const)("%s", (flag) => {
    const r = calculate(creatine, { ...adult, [flag]: true });
    expect(r).toMatchObject({ status: "ask_first", recommendedDailyServings: null, order: null });
    expect(r.redFlags).toHaveLength(1);
  });
  it("a product for children, a blocked one, and one without clear directions", () => {
    expect(calculate({ ...creatine, forChildren: true }, adult).status).toBe("ask_first");
    expect(calculate({ ...creatine, blocked: "Recalled." }, adult)).toMatchObject({ status: "not_for_you", message: "Recalled." });
    expect(calculate({ ...creatine, servingRules: null }, adult).status).toBe("no_amount");
  });
  it.each([NaN, 0, -5, 900])("a weight of %s", (weight) => expect(calculate(creatine, { ...adult, weight }).status).toBe("no_amount"));
  it("the request is checked too", () => {
    expect(Shopper.safeParse({ ...adult, frequencyDaysPerWeek: 8 }).success).toBe(false);
    expect(Shopper.safeParse({ ...adult, supplyHorizonDays: 0 }).success).toBe(false);
  });
});

describe("how many to order", () => {
  const order = (s: Partial<Input>, per = 150) => calculate({ ...creatine, servingsPerContainer: per }, { ...adult, ...s }).order!;
  it("follows the formula", () => {
    expect(order({ frequencyDaysPerWeek: 5, supplyHorizonDays: 60 })).toEqual({ weeklyServings: 15, servingsNeeded: 129, unitsToOrder: 1, totalCents: 1899, costPerServingCents: 12.66, daysOfSupply: 70, tip: "Order again in about 63 days." });
  });
  it("rounds containers up, and only when needed", () => {
    expect(order({}, 90).unitsToOrder).toBe(1); // 3 a day for 30 days is exactly 90
    expect(order({}, 89).unitsToOrder).toBe(2);
    for (const d of [1, 2, 3, 4, 5, 6, 7]) expect(order({ frequencyDaysPerWeek: d, supplyHorizonDays: 70 }).servingsNeeded).toBe(3 * d * 10);
  });
  it("gives no order when the package size isn't known", () => expect(calculate({ ...creatine, servingsPerContainer: null }, adult)).toMatchObject({ status: "ok", order: null }));
});

describe("the explanation", () => {
  const r = calculate(creatine, adult);
  it("accepts new words with the same numbers", async () => expect(await explain(r, async (t) => `Good news! ${t}`)).toMatch(/^Good news!/));
  it("refuses a changed number, and survives a failing model", async () => {
    const plain = await explain(r);
    expect(await explain(r, async (t) => t.replace("3 scoops", "9 scoops"))).toBe(plain);
    expect(await explain(r, async () => { throw new Error("down"); })).toBe(plain);
  });
  it("never shows a model the shopper's details", async () => {
    let seen = "";
    await explain(calculate(creatine, { ...adult, age: 67, weight: 93 }), async (t) => (seen = t));
    expect(seen).not.toMatch(/67|93/);
  });
});
