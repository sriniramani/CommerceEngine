---
name: care-card-review
description: Strict critic for a finished care card and its image link. Returns APPROVED or NEEDS_REVISION as CriticVerdict JSON. Use after every draft.
metadata:
  version: "1.0.0"
  sources: "otc-booklet.pdf; OTCMedicationsforPilots.pdf; src/studio/compliance_rules.yaml"
---

# Care card review

`review()` in `src/studio/care_card.py` works out every fact again from the source data and compares it with the finished page.

## Approve only if all of these hold

1. Every cart item, price and total matches the catalog.
2. Every NO GO item shows DO NOT FLY with its full waiting rule.
3. The label, medical advice and "not sent" statements are present.
4. The writer's lines contain no numbers, safety claims or prohibited words.
5. The image is a signed link that opens. Raw image bytes are rejected.

## Output

Only this JSON. Any other text is treated as NEEDS_REVISION.

```json
{"status": "NEEDS_REVISION", "grounding_ok": false, "regulatory_disclaimers_present": true, "brand_tone_score": 6, "revision_notes": "The order total is wrong or missing."}
```
