import { z } from "zod";
import { Goal } from "./sku.ts";

export const Shopper = z.object({
  age: z.number().int().min(0).max(120),
  weight: z.number().positive().max(1000),
  weightUnit: z.enum(["lbs", "kg"]),
  goal: Goal.default("general_wellness"),
  frequencyDaysPerWeek: z.number().int().min(1).max(7).default(7),
  supplyHorizonDays: z.number().int().min(1).max(365).default(30),
  pregnantOrNursing: z.boolean().default(false),
  takesMedicine: z.boolean().default(false),
  hasCondition: z.boolean().default(false),
});

export const DosageResult = z.object({
  status: z.enum(["ok", "ask_first", "not_for_you", "no_amount"]),
  message: z.string(),
  recommendedDailyServings: z.number().positive().nullable(),
  amountText: z.string(),
  reasons: z.array(z.string()),
  redFlags: z.array(z.string()),
  order: z.object({
    weeklyServings: z.number(), servingsNeeded: z.number().int(), unitsToOrder: z.number().int().positive(),
    totalCents: z.number().int(), costPerServingCents: z.number(), daysOfSupply: z.number().int(), tip: z.string(),
  }).nullable(),
  disclaimer: z.string(),
});
