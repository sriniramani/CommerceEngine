---
name: faa-fitness-to-fly
description: Gives GO, ground trial or NO GO with exact waiting hours for each item and current medicine under 14 CFR 61.53. Use whenever the member may fly an aircraft.
metadata:
  version: "1.1.0"
  entrypoint: fly
  inputs: [cart, is_pilot, medications, unrecognized_medications, used_before]
  sources: "OTCMedicationsforPilots.pdf (FAA, 08/28/2024)"
  gate: clinician
---

# Faa fitness to fly

Run the code. Don't work out the answer yourself: the result must come from the data files.

## Steps

1. NO GO: use the guide's printed figure (60 hours or 5 days), otherwise 5 times the dosing interval.
2. Sedating antihistamines without a printed figure: give a minimum and require an AME.
3. GO but new to the member: the longer of 48 hours and 5 dosing intervals on the ground.
4. Not in the guide: never GO. Ask the AME. This includes medicines the pilot already takes.

## Result

`SkillResult` in `agents/contracts.py`. A finding holds checkout until a clinician (or AME) approves this exact cart.

If the check can't run, the runner records an error and checkout is blocked.

## Never

- Report 0 hours as "no wait" when clearance is required.
- Clear a pilot whose underlying condition is the problem.
