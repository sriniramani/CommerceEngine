---
name: healthspring-benefit-check
description: Checks an order against the HealthSpring allowance, Medicare Part B/D and dual-purpose rules. Use when the plan is HealthSpring.
metadata:
  version: "1.0.0"
  entrypoint: healthspring
  inputs: [cart, plan, allowance_cents]
  sources: "otc-booklet.pdf"
  gate: clinician
---

# Healthspring benefit check

Run the code. Don't work out the answer yourself: the result must come from the data files.

## Steps

1. Total the cart in whole cents from catalog prices.
2. Split the total between allowance and out of pocket.
3. Flag * items for confirmation and send dual-purpose items to a clinician.

## Result

`SkillResult` in `agents/contracts.py`. A finding holds checkout until a clinician (or AME) approves this exact cart.

If the check can't run, the runner records an error and checkout is blocked.

## Never

- Quote a price that is not in the catalog.
- Say an allowance rolls over.
