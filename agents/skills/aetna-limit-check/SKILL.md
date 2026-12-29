---
name: aetna-limit-check
description: Checks an order against the Aetna Better Health covered list and quantity limits. Use when the plan is Aetna.
metadata:
  version: "1.0.0"
  entrypoint: aetna
  inputs: [cart, plan]
  sources: "otc-il_limits.pdf"
  gate: block
---

# Aetna limit check

Run the code. Don't work out the answer yourself: the result must come from the data files.

## Steps

1. Match each item to a covered line. Anything else is not covered.
2. Add up grouped limits such as 84 days of nicotine patches a year.
3. Send covered items to a clinician, because Aetna requires a prescription for every product.

## Result

`SkillResult` in `agents/contracts.py`. A finding blocks checkout. No approval can override it.

If the check can't run, the runner records an error and checkout is blocked.

## Never

- Let a clinician approval override a quantity limit.
- Present HealthSpring prices as Aetna prices.
