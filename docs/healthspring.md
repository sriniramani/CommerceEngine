# HealthSpring OTC: Sales Assistant and Creative Studio

Both features take plan products from one file, `data/catalog/healthspring_2026.json`. It holds the 628 products and 24 benefit rules from the HealthSpring 2026 OTC booklet (`Y0036_26_1659429004_C`). Prices, item numbers and rules shown to members always come from that file, never from a language model.

**Demo:** [commerce-engine-demo.mp4](commerce-engine-demo.mp4), about 8 minutes, shows both working beside every other part. [safeotc-demo.mp4](safeotc-demo.mp4), about 8 minutes with narration and captions, covers the system design with block diagrams, eight agent patterns, security, a full demo, production readiness, and a short look at the roadmap and target numbers. [healthspring-demo.mp4](healthspring-demo.mp4), 2 minutes, shows the Sales Assistant and Creative Studio tabs. `scripts/record_demo.py` remakes the second one.

## Sales Assistant

The same agent answers in the SafeOTC shop, under **Ask**. [customer-service-demo.mp4](customer-service-demo.mp4) shows it there in under 2 minutes.

Open the **Sales Assistant** tab and type a need, an item number or a question.

- It finds items from everyday words, keeps a cart, and tracks the allowance the member states.
- It answers benefit questions by quoting the booklet with a page number.
- It warns about items marked `*` (Medicare Part B or D) and `‡` (needs a doctor's recommendation), and shows the order rules before `COMPLETE TRANSACTION`.
- It does not give medical advice. Emergencies get 911, 988 and Poison Control numbers.
- It masks card numbers, SSNs, emails and phone numbers before a message is stored or sent to a model.

- When the catalog has nothing for a need, it points to checked supplements. The allowance does not cover them, and they never enter the cart.
- It adds up vitamins and minerals across the cart, and answers questions about FDA supplement recalls from the saved list.

**Completing produces an order list, not an order.** There is no connection to HealthSpring's ordering system. The member still places the order online, by phone or by mail.

Rules read each message. The language model is only asked about messages the rules can't place, and can only return an intent and search words. If it fails, the assistant stops asking it for that conversation and carries on.

**Score and save to history** runs the existing summary and QA agents on the chat and adds it to the history tab.

## Creative Studio

1. Fill in the brief and select **Create campaign**.
2. The strategist picks items, the copywriter writes, the visual director assigns layouts, and the auditor marks copy and visuals `APPROVED` or `NEEDS_REVISION`. The project manager then suggests a timeline. Its durations are planning estimates, not CMS deadlines.
3. Preview each piece.
4. A person approves or rejects it. Then **Publish bundle** creates a ZIP.

The ZIP holds `catalog.html`, `catalog.pdf`, the other pieces, product photos, and `manifest.json`, which links each sentence to its source.

| Check | What it does | When |
|---|---|---|
| Wording | Blocks terms such as "free" or "guaranteed", wrong years, and copy above grade 8 | Always |
| Sources | Every reference must exist, and every number must appear in it | Always |
| Visuals | Every piece has a layout, colours reach 4.5:1 contrast, and featured items have photos | Always |
| Meaning | A model confirms each claim follows from its source | AI-written copy |

AI copy that fails goes back with the list of problems, up to 3 times, then to a person. Approval stores a hash of the content. Publishing is refused if the copy, legal text or catalog changed afterwards.

Edit the rules in `src/studio/compliance_rules.yaml` and the legal text in `src/studio/disclaimers.yaml`.

### Supplement guide page

Open **Supplement guide page** on the same tab, or run:

```bash
python -m src.studio.supplement_guide sleep --about "I take warfarin" --output guide.html
```

It makes one page for one health need, with NIH's words unchanged and products the finder has checked. A critic reads the finished page again and lists any problem. Every page is marked as a draft until a person reviews it.

### Before real members see it

- **Material ID.** Without one, each piece says "Material ID: pending. Not for distribution."
- **Legal text.** The booklet contains no non-discrimination notice, so none is included. The "Benefits vary by plan" line is not from the booklet. Compliance must supply or confirm both.
- **Reviewer identity.** The reviewer's name is typed in, not verified by a login. Add authentication before relying on it.
- **Images.** Product photos are cropped from the booklet. The visual director writes a photo brief but generates no images.

## Loading another catalog

```bash
pip install -e ".[ingest]"
python -m src.catalog.ingest path/to/otc-booklet.pdf
```

Ingestion stops if the PDF is not the HealthSpring 2026 booklet, if a price doesn't parse, or if a quoted rule is missing from its page. Another insurer's catalog needs its own parser and rules. `CATALOG_PATH` can point the app at any JSON file with the same schema.

## MCP server

See [api-and-mcp-contracts.md](api-and-mcp-contracts.md#mcp) for how to run it and its five tools.

## SafeOTC platform

The web shop with safety checks, clinician approval, a California catalog and a decision log is described in [safeotc-architecture.md](safeotc-architecture.md).
