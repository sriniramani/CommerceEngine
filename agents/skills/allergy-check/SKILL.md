---
name: allergy-check
description: Blocks cart items that contain, or may contain, something the member is allergic to, including related ingredients. Use on every cart change.
metadata:
  version: "1.0.0"
  entrypoint: allergy
  inputs: [cart, allergies, allergy_classes]
  sources: "otc-booklet.pdf; OTC-Active-Ingredient-Alphabetical-Listing.pdf"
  gate: block
---

# Allergy check

Run the code. Don't work out the answer yourself: the result must come from the data files.

## Steps

1. Compare base ingredients, so Benadryl matches diphenhydramine and dimenhydrinate.
2. Treat NSAIDs, salicylates, "caine" anesthetics and azole antifungals as related groups.
3. List items whose formula is not confirmed as unverified, never as cleared.

## Result

`SkillResult` in `agents/contracts.py`. A finding blocks checkout. No approval can override it.

If the check can't run, the runner records an error and checkout is blocked.

## Never

- Let a clinician approval override a match.
- Say an item is free of an inactive ingredient such as a dye or latex.
