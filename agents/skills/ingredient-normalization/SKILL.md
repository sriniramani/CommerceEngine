---
name: ingredient-normalization
description: Resolves each cart item to active ingredients and FDA UNII codes, and says how sure we are. Use before trusting any allergy or duplicate result.
metadata:
  version: "1.0.0"
  entrypoint: ingredients
  inputs: [cart]
  sources: "otc-booklet.pdf; OTC-Active-Ingredient-Alphabetical-Listing.pdf"
  gate: advise
---

# Ingredient normalization

Run the code. Don't work out the answer yourself: the result must come from the data files.

## Steps

1. Look up the item's ingredients in data/safety/products.yaml.
2. Attach the UNII code from the FDA list. Codes with a wrong check character are left out.
3. Report each item as printed, inferred, uncertain, unknown or none.

## Result

`SkillResult` in `agents/contracts.py`. A finding is shown to the member and does not hold checkout.

If the check can't run, the runner records an error and checkout is blocked.

## Never

- Supply a code the FDA list does not have.
- Call an inferred ingredient confirmed.
