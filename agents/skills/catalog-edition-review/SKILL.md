---
name: catalog-edition-review
description: Strict critic for a finished catalog edition. Returns APPROVED or NEEDS_REVISION as CriticVerdict JSON. Use after every draft.
metadata:
  version: "1.0.0"
  sources: "otc-booklet.pdf; OTCMedicationsforPilots.pdf; data/safety/california.yaml; src/studio/compliance_rules.yaml"
---

# Catalog edition review

`review()` in `src/studio/editions.py` reads the finished page item by item and compares it with the source data.

## Approve only if all of these hold

1. Every item and alternative shows its catalog name, number, price and active ingredients.
2. Every Proposition 65 warning is in the box of the item it belongs to, word for word, and nowhere else.
3. Every item with dextromethorphan shows the age rule.
4. No item breaks a preference of the audience.
5. For pilots, every item shows its flying rule.
6. The label, medical advice, benefit and material ID statements are present.
7. The writer's lines contain no numbers, safety claims or prohibited words.

A person must still review every edition before it is used.
