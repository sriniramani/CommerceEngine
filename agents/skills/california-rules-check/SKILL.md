---
name: california-rules-check
description: Applies California's Proposition 65 warnings and the under-18 dextromethorphan rule to a cart. Use for every member in California, or when the state isn't known.
metadata:
  version: "1.0.0"
  entrypoint: california_rules
  inputs: [cart, age_group, in_california]
  sources: "data/safety/california.yaml; 27 CCR 25602, 25603, 27001; Health & Safety Code 11110"
  gate: block
---

# California rules check

Run the code. Don't work out the answer yourself: the result must come from the data files.

## Steps

1. Block any item with dextromethorphan for a buyer under 18.
2. For adults, say that the seller must check ID for those items.
3. Print the Proposition 65 warning for each item with a listed active ingredient.

## Result

`SkillResult` in `agents/contracts.py`. A finding blocks checkout. No approval can override it.

If the check can't run, the runner records an error and checkout is blocked.

## Never

- Reword the Proposition 65 warning. Its text comes from the regulation.
- Say that an item without a warning is free of listed chemicals. Only active ingredients are checked.
- Treat a typed birth date as proof of age.
