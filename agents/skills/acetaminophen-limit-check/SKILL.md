---
name: acetaminophen-limit-check
description: Adds up the most acetaminophen a member could take in a day from every product and blocks anything over 4 g. Use on every cart change.
metadata:
  version: "1.1.0"
  entrypoint: acetaminophen
  inputs: [cart, conditions]
  sources: "Before-You-Combine-OTC-Checklist.pdf page 1; otc-il_limits.pdf page 1"
  gate: block
---

# Acetaminophen limit check

Run the code. Don't work out the answer yourself: the result must come from the data files.

## Steps

1. Multiply each product's strength by the most units its usual label allows in 24 hours.
2. Add the products together and compare with 4 g.
3. With liver disease, any acetaminophen needs a clinician's approval.
4. Always remind the member that the label may set a lower limit.

## Result

`SkillResult` in `agents/contracts.py`. Over 4 g blocks checkout, and no approval can override it. Liver disease holds checkout until a clinician approves this exact cart.

If the check can't run, the runner records an error and checkout is blocked.

## Never

- Suggest a dose.
- Count a children's product as an adult dose.
