---
name: duplicate-ingredient-check
description: Finds the same active ingredient in more than one product or in a medicine the member already takes. Use on every cart change.
metadata:
  version: "1.1.0"
  entrypoint: duplicates
  inputs: [cart, medications, unrecognized_medications]
  sources: "Before-You-Combine-OTC-Checklist.pdf page 1"
  gate: clinician
---

# Duplicate ingredient check

Run the code. Don't work out the answer yourself: the result must come from the data files.

## Steps

1. Collect every ingredient from the cart and current medicines, including combination products.
2. Report any ingredient that comes from more than one place.
3. Two packages of one item are one place.
4. Name every current medicine the sources don't cover. Never skip one in silence.

## Result

`SkillResult` in `agents/contracts.py`. A finding holds checkout until a clinician (or AME) approves this exact cart.

If the check can't run, the runner records an error and checkout is blocked.

## Never

- Ignore creams, gels, patches or liquids.
