---
name: commerce-kit-writing
description: Guidelines for product pages, marketplace drafts, ad plans, creator briefs and AI shopping feeds made from catalog items. Use when writing or changing a commerce kit.
metadata:
  version: "1.0.0"
  sources: "otc-booklet.pdf; src/publisher/publisher.yaml; src/studio/compliance_rules.yaml; data/safety/california.yaml"
---

# Commerce kit writing

`src/publisher/content.py` writes the words and `src/publisher/zones.py` places them. Both use catalog facts only.

## Always

- Say the same thing to people and to machines. Every fact in the structured data is on the page.
- Put each California warning beside the item it belongs to, in every channel.
- List what is missing, such as a barcode, maker, cost or stock. Leave the field out of the draft.
- Start every creator brief with the paid-partnership disclosure.

## Never

- Invent a barcode, brand, price, rank, rating, review or stock level.
- Put the plan's price or plan rules on a marketplace.
- Say what an item does for health, or use a word from the prohibited list.
- Build an ad audience from health or member data.
- Let an AI shopping agent check out a medicine. Our own checkout runs the safety checks.
