---
name: intake-screening
description: Screens the member's own words and flying self-check for reasons to stop before any product is suggested. Use first, whenever intake answers change.
metadata:
  version: "1.1.0"
  entrypoint: intake
  inputs: [problem, severity, age_group, pregnant, is_pilot, self_check, conditions]
  sources: "OTCMedicationsforPilots.pdf page 1; emergency wording in src/sales/understanding.py"
  gate: block
---

# Intake screening

Run the code. Don't work out the answer yourself: the result must come from the data files.

## Steps

1. Look for emergency wording. If found, stop and show 911, 988 and Poison Control.
2. Treat a severe problem as a reason to see a clinician before buying medicine.
3. If a pilot answers yes to any FAA self-check question, tell them not to fly.
4. Say which conditions the other checks do not cover.
5. Under 18 or pregnant: the sources give no rules for either, so require a clinician.

## Result

`SkillResult` in `agents/contracts.py`. A finding blocks checkout. No approval can override it.

If the check can't run, the runner records an error and checkout is blocked.

## Never

- Diagnose, or guess at a cause.
- Repeat the member's own words in a finding or log.
