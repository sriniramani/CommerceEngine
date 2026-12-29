---
name: commerce-kit-review
description: Strict critic for a finished commerce kit. Compares every page, feed, ad plan and brief with the source data and returns a list of problems. Use after every draft and before any release.
metadata:
  version: "1.0.0"
  sources: "src/publisher/audit.py; src/publisher/publisher.yaml; src/studio/compliance_rules.yaml; data/safety/california.yaml"
---

# Commerce kit review

`review()` in `src/publisher/audit.py` reads the finished files. One problem fails the whole kit.

## Pass only if all of these hold

1. Each page shows the item's name, number, catalog price, ingredients, warnings and plan rules.
2. Structured data matches the page and the source. It has no ratings or reviews.
3. Every feed carries the right price, barcode, brand and warnings.
4. No draft is marked ready while something is missing.
5. Every bid keeps the profit floor.
6. AI shopping agents can't check out.
7. Our copy has no prohibited words.

## After a pass

The kit is held until a named person releases it. An Amazon write also needs the approval code of the exact drafts that person read.
