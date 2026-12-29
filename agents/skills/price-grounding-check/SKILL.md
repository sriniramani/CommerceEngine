---
name: price-grounding-check
description: Compares item numbers and prices about to be shown with the catalog. Use before any text or total reaches the member.
metadata:
  version: "1.0.0"
  entrypoint: grounding
  inputs: [cart, shown_text]
  sources: "otc-booklet.pdf"
  gate: block
---

# Price grounding check

Run the code. Don't work out the answer yourself: the result must come from the data files.

## Steps

1. Find every item number and price in the text.
2. Reject any that is missing from the catalog or differs from it.

## Result

`SkillResult` in `agents/contracts.py`. A finding blocks checkout. No approval can override it.

If the check can't run, the runner records an error and checkout is blocked.

## Never

- Correct a price silently.
