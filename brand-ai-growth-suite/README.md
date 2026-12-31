# Growth suite

Compares your ten best-selling supplements with the page that leads each search and with what AI engines answer. It then drafts better pages, posts, product feeds and ads. A second model judges every draft, fixed rules check it, and a person approves it. Nothing is exported, published or sent before that.

[Watch the demo](../docs/growth-suite-demo.mp4) (6 minutes, simulated data).

![Pipeline: inventory, research, score, plan, draft, judge, approve, export](docs/pipeline.svg)

## Try it

Dry-run mode uses simulated products, competitors and AI answers. It needs no keys and costs nothing.

```bash
# from the repository root
pip install -e ".[platform]"
cd brand-ai-growth-suite

python -m aeo_engine.run --limit-skus 1
python -m prog1_ai_feed_publisher.run --sku ALL --engines openai,gemini,perplexity --mode dry-run
python -m prog2_openai_ads.run --sku EXN-MAG-120 --budget 1500 --goal clicks
python -m prog3_meta_ads.run --sku EXN-CRE-300 --ad-account act_1234567890 --mode dry-run
python -m prog4_google_ads.run --sku EXN-DK2-060 --customer-id 123-456-7890 --mode dry-run
```

Then build and open the dashboard (Node 20.9 or newer):

```bash
cd dashboard && npm ci && npm run build && cd ..
python -m shared.hitl_ui --mode dry-run
```

It prints an address and a review key. Sign in with your own name and that key. Your name goes into the log beside each decision.

### See eight weeks of progress

This fills a separate database with eight simulated weeks. Two invented reviewers approve and post drafts, and a new inventory file arrives half way. It takes about a minute.

```bash
python -m shared.story
```

Set `GROWTH_DATABASE_URL` to the address it prints and start the dashboard again. The scores and shares then show a line over time, and 49 drafts wait for you.

## The programs

Each one runs alone, from the command line or from the dashboard's **Run** page. All share one database and one review queue.

| Program | Makes | After approval |
|---|---|---|
| `aeo_engine` | Audit, plan, and content for product page, blog, Reddit, Facebook, YouTube and articles (LinkedIn, Medium, Substack, Quora) | Files to paste or import. Product pages and blogs can go to your website by webhook |
| `prog1_ai_feed_publisher` | Product data for ChatGPT and Google, plus readable pages for AI crawlers | `openai.jsonl`, `openai.csv`, `google.xml`, `llms.txt` and a page per product, also served at `/feeds/` |
| `prog2_openai_ads` | ChatGPT ads with context hints | CSV sheets and a bulk API request, or the Ads API |
| `prog3_meta_ads` | Facebook and Instagram ads | JSON, or the Marketing API |
| `prog4_google_ads` | Search campaign and Performance Max texts | Google Ads Editor file, or the Google Ads API for the Search campaign |

Campaigns are always created paused. A person turns them on in the ad platform.

Add `--help` to any program for its options. Useful ones: `--sku EXN-ZIN-100`, `--feed my_products.csv`, `--verbose`, and for the audit `--channels pdp,blog` and `--only audit`. The last inventory file is remembered, so give `--feed` only when it changes. `data/winter_inventory.csv` is a second sample to try. For ad pictures in the right sizes, run `python -m shared.images photo.png --name magnesium`.

## How a page is scored

Scores run from 0 to 100, for your page, the leading brand's page and your new draft.

| Part | Share | Looks at |
|---|---|---|
| Search (SEO) | 35% | Titles, headings, shopper phrases, links, pictures, product and review markup |
| Answer engines (AEO) | 35% | Short answers under question headings, ingredient and comparison tables, FAQ markup |
| AI citations (GEO) | 30% | Quotable figures, links to PubMed or NIH, mentions on forums, videos and review sites, share of AI answers that name you |

The gap matrix lists each check with the points a fix can add. These are fixed rules, so the same page always gets the same score. They are this project's own estimate, not a figure from Google or an AI company.

## What stops a bad draft

1. **Fixed rules** block disease and guarantee claims, figures or prices that are in no source, seals the product doesn't hold, invented reviewers or customers, invented competitors, and links the writer made up.
2. **The judge**, a different model at temperature 0, scores search and AI impact, persuasion and fit with the channel. Below 8 of 10, or with any flag, the draft is rewritten, at most twice.
3. **A person** approves, edits, asks for a new draft or rejects. The fixed rules run again on the final text and can't be overruled. The judge can be, with a written reason.

Code, not the model, adds ingredient tables, warnings, sources, the FDA statement and the "I work for this brand" disclosure. Quotes come from `data/evidence.json`, which was checked against PubMed and NIH pages.

## Live mode

1. Copy `.env.example` to `.env` and fill in what you have. One language model key is enough to start.
2. Put your inventory in a CSV or JSON file, in the shape of `data/seed_products.json`. In a CSV, separate list values with `|` and write ingredients as `Zinc=15 mg | Copper=1 mg`.
3. Start with one product: `python -m aeo_engine.run --mode live --limit-skus 1 --feed my_products.csv --verbose`
4. Review the drafts with `python -m shared.hitl_ui --mode live`

Tables are made on the first run. To make them yourself, use `python -m shared.db --mode live`. Demo and live data are kept in separate databases.

## Before real use

- **OpenAI lets supplement ads run only in the US, for advertisers it has approved.** Sending stays locked until you set `OPENAI_ADS_SUPPLEMENTS_APPROVED=yes`.
- **Sending to OpenAI, Meta and Google was tested only against stand-ins**, not real ad accounts. Make the first real campaign with a small budget and check it in the platform.
- **The rules are a filter, not legal advice.** Have someone who knows FDA and FTC rules read the first drafts.
- **Not measured:** how often people ask AI engines a question (no engine publishes this), competitors' paid ads on Google, and US ads in Meta's Ad Library.
- **Without a Serper key** there is no Google position, "People also ask" or shopping price.
- **Pictures and videos of other brands** are shown as reference links and never exported.
- **Posts on Reddit, Quora and similar sites** are never sent automatically. Follow each community's rules when you post.
- The dashboard listens on your computer only. To open it to others, set `GROWTH_REVIEW_KEY` and put it behind HTTPS.

## Folders

```
aeo_engine/                  audit, plan, content for six channels
prog1_ai_feed_publisher/     product feeds
prog2_openai_ads/  prog3_meta_ads/  prog4_google_ads/
shared/                      settings, database, search and model access, rules, judge loop, queue, web service
dashboard/                   review dashboard (Next.js)
data/                        two simulated inventories and checked evidence
```

Tests: `pytest tests/unit/test_growth_suite.py` from the repository root.
