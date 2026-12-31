---
name: nsaid-stacking-check
description: Finds more than one NSAID pain reliever, by mouth or on the skin, and NSAIDs combined with a listed health risk. Also melatonin with a blood thinner. Use on every cart change.
metadata:
  version: "1.1.0"
  entrypoint: nsaids
  inputs: [cart, medications, unrecognized_medications, conditions]
  sources: "Before-You-Combine-OTC-Checklist.pdf pages 1-2; nccih.nih.gov/health/melatonin-what-you-need-to-know"
  gate: clinician
---

# Nsaid stacking check

Run the code. Don't work out the answer yourself: the result must come from the data files.

## Steps

1. Count ibuprofen, naproxen sodium, aspirin, magnesium or sodium salicylate, and diclofenac gel.
2. Two or more need a clinician's approval.
3. Add a caution for kidney disease, liver disease, high blood pressure, a bleeding disorder or a blood thinner.
4. Melatonin with a blood thinner needs a clinician's approval, because NIH calls for medical supervision.

## Result

`SkillResult` in `agents/contracts.py`. A finding holds checkout until a clinician (or AME) approves this exact cart.

If the check can't run, the runner records an error and checkout is blocked.

## Never

- Tell a member to stop prescribed aspirin.
