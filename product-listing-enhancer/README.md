# Product pages

The first step after the product catalog. One SKU becomes one finished product page: text with sources, three pictures, search data, and a calculator for how much to take and how many to order. A person approves the page before any sales channel uses it.

## Run it

You need Node 22.18 or later. No keys are needed for a dry run.

```bash
npm install
npm start                                                            # the app; open the address it prints
npm run enhance -- --sku=SUP-0127 --dry-run                          # one page from the command line
npm run enhance -- --file=examples/sample-sku.json --dry-run         # an invented product
npm test
```

In the app, choose a product, press **Make the page**, read it, then approve or reject it. **Draft channel listings** then runs the [publisher](../docs/commerce-publisher.md), which needs this repository's Python setup.

For a live run, copy `.env.example` to `.env`, add `TAVILY_API_KEY` and `GEMINI_API_KEY`, and leave out `--dry-run`. Each live run costs money: three searches, one page read, one or two text calls and three pictures. **The live services have been tested only against stand-ins, not with real keys.**

## Where it sits

```mermaid
flowchart LR
  C[Catalog<br/>1,652 products] --> R[Research<br/>Tavily]
  R --> W[Write<br/>facts by code, wording by Gemini]
  W --> G{Claims check}
  G --> I[Pictures<br/>Gemini or drawn]
  I --> P[Page and files]
  P --> A[Person approves]
  A --> L[Channel listings<br/>src/publisher]
```

`python -m src.listings`, run from the repository root, writes `data/catalog.json` from both product lists. Run it again when they change. A test fails if you forget.

The growth suite and video ads still read their own product files.

## What you get

`output/<sku>/` holds:

| File | For |
|---|---|
| `index.html` | The page, with the calculator. It loads nothing from other sites |
| `product.json` | All data, with Shopify fields and metafields |
| `product.md` | A CMS, email or marketplace |
| `schema.json` | Search engines: product, questions and serving size |
| `sources.json` | Each claim with its source and the time it was read, and everything left out with the reason |
| `images/` | Studio, lifestyle and ingredient pictures, and `manifest.json` on how each was made |
| `review.json` | Who approved it and when. If the page or its data changes later, the approval no longer counts |

## The calculator

The shopper gives age, weight, goal, days a week and how long the supply should last. The rules are plain code in `src/services/dosage-engine.ts`. The page carries the same file the server uses.

1. Under 18, pregnant or nursing, on prescription medicine, or with a health condition: no amount, only advice to ask a professional.
2. Otherwise it starts with the smallest amount on the label.
3. Weight changes the amount only if the product has a rule with a published source. In this repository only the invented creatine sample has one that applies. No label in the catalog sets its amount by weight or goal, so the page says so instead of making up a difference.
4. It never goes above the label, the label's own "do not exceed", or the adult daily limit for a nutrient.
5. Order = servings a day × days a week × days of supply ÷ 7, rounded up to whole packages.

Of the 1,024 supplements, 825 have directions clear enough to use. The others, and all 628 booklet items, get a page without an amount.

Answers stay in the browser. The server's `dosage` endpoint may ask Gemini to reword a result, but it sends only the finished sentence, never the answers.

## What stops a bad page

- Code writes every amount, price, warning and direction. Gemini can't change them.
- Each line from Gemini needs a word-for-word quote from a trusted health source that we read. Lines with a made-up quote, an unknown number or a shop as the source are dropped.
- `fdaFtcGuard` removes treatment words, disease names and claims we can't prove. It runs before saving and again at approval. It works from word lists, so it can miss a new way to say something.
- Recalled products, and products above a daily limit, get no page.
- Photos under 400 pixels are never sent to the image model, because it would have to guess the label.
- The person who approves confirms that the photo shows the right product. This matters: the store's photo for SUP-0247, an unflavored powder, shows the fruit punch version.

## Changes from the specification

| Asked for | Built | Why |
|---|---|---|
| `gemini-2.5-flash` or `gemini-2.5-pro` | `gemini-3.8-flash` | Google retired both on 2026-12-01. Set `GEMINI_TEXT_MODEL` to change it |
| `max_age_hours` on page reads | On searches only | Tavily's extract has no such option |
| Subscribe-and-save tip | When to order again | We hold no subscription prices |

## API

All calls need `Authorization: Bearer <operator key>`.

| Call | What it does |
|---|---|
| `GET /api/products` | Search the catalog |
| `GET /api/products/:sku` | One product and its page |
| `POST /api/products/:sku/page` | Make the page. Sends one line of JSON for each step |
| `POST /api/products/:sku/review` | Approve or reject |
| `POST /api/products/:sku/listings` | Draft channel listings from an approved page |
| `POST /api/products/:sku/dosage` | The calculator |

Finished pages under `/pages/` and photos need no key, so keep the server on your own computer.

## Before you publish a page

- The photos and brand names belong to the makers. Get their permission.
- Prices are what the maker's store or the booklet showed on the date given. Put in your own.
- Have a pharmacist check the amounts and a lawyer read the claims.
