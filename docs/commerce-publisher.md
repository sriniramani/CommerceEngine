# Commerce publisher

Turns catalog items into drafts for a website, marketplaces, ads, creators and AI shopping agents. It checks the drafts, then stops for a person. Use it in **Staff tools > Sales channels**, or from the command line.

```bash
python -m src.publisher.pipeline --items 1344,1004,2033,1095 --output output
```

To compare pages with competitors, or to draft content with a language model, product feeds for ChatGPT and Google, or ad campaigns, use the [growth suite](../brand-ai-growth-suite/README.md).

To make a full product page first, use [product pages](../product-listing-enhancer/README.md). When a person has approved a page, the supplement drafts here use its benefits and questions. For booklet items, the approved text is added as `product_pages.json`. Prices on the page are never carried over.

## Steps

| | Step | File |
|---|---|---|
| 1 | Read market facts | `src/publisher/amazon.py` |
| 2 | Write titles, search text, questions and answers | `src/publisher/content.py` |
| 3 | Write bullets and answers to concerns | `src/publisher/content.py` |
| 4 | Fill six zones | `src/publisher/zones.py` |
| 5 | Check the finished files against the source | `src/publisher/audit.py` |

All five are fixed rules. No language model is used, so the same input gives the same files.

## Output

| Zone | Files |
|---|---|
| Website | `index.html`, `items/*.html`, `jsonld_graph.json` |
| Marketplaces | `channels/amazon.json`, `walmart.json`, `target_plus.json`, `shopify.json` |
| Search and AI answers | `channels/google_merchant.json`, `answer_engines.json` |
| Ads | `channels/ads.json` |
| Creators | `channels/creators.json` |
| AI shopping agents | `channels/acp_feed.json`, `ucp_profile.json` |

`catalog_manifest.json` holds one record per product. The command line also writes `amazon_mcp_orchestration.json`: the market report, what each channel needs, and a log in which each entry seals the one before it.

Walmart, Target Plus and Shopify files use plain field names. Match them to the partner's current template before upload.

### Supplements

`python -m src.publisher.pipeline --items SUP-0369 --output output` drafts listings for items in the supplement inventory. They get no benefit page or plan price. `supplements/facts.json` holds the label facts and `competitor_prices`: what other stores showed, with the date, the link and whether the price came from the store's page or a search result. The review fails a draft that shows another store's price as ours. Recalled items and items over an adult daily limit are refused.

## Facts only you have

The booklet has no barcodes, maker names, costs, stock or selling prices. Until you give them, each channel lists what is missing. Pass a JSON or CSV file with `--input`. A CSV has an `item_number` column and the same field names:

```json
{"1004": {"may_sell": true, "price_cents": 899, "cost_cents": 300, "fee_cents": 250,
          "conversion_rate": 0.1, "gtin": "…", "brand": "…", "product_type": "…",
          "image_url": "https://…", "availability": "in_stock", "asin": "…"}}
```

`may_sell` is your confirmation that you have the right, and any channel approval, to sell the item there. The booklet lists plan benefit items. It does not give that right. Amazon may also ask for approval and a Drug Facts label for medicines.

Market facts come from `--live`, or from a file passed with `--market`. The file needs a `source` and an `as_of` date. With neither, they are `UNAVAILABLE`, unless you ask for a demo.

## Simulated facts for a demo

```bash
python -m src.publisher.pipeline --demo --output output
```

`--demo`, or **Simulate missing facts** on the staff screen, makes up everything nobody has given: three competitors and their prices, sales rank, review scores, your price, cost, fees, order rate, brand, barcode, stock and permission to sell. The same item always gets the same values. Facts you give are kept.

Everything made up is marked `simulated` or `mock_values`. Those drafts can never be marked ready or sent to Amazon, their values stay off the web pages, and `--demo` can't be combined with `--live`. The code is in `src/publisher/demo.py`.

### Every item in the catalog

```bash
python -m src.publisher.gallery
```

This creates the drafts for all 628 items with simulated facts, in under a minute, and writes `output/content-demo/index.html`. Open it in a browser to search the items and see the product page, listings, answers, ad plan, creator brief and AI shopping feed for each. **Play tour** steps through them for a presentation. The folder also holds the channel files and the sealed log. Use `--items 1344,1004` for a few items. [content-demo.mp4](content-demo.mp4) shows it in under 2 minutes.

### Mock barcodes only

```bash
python -m src.publisher.pipeline --input data/sample_catalog.csv --brand "MobilityCommerce" --mock-barcodes --output output
```

`--mock-barcodes` fills each missing barcode with a valid-looking number that starts with 952. [GS1 keeps that prefix for examples](https://gs1.org/prefixes), so it can't belong to a real product. The prices, costs, fees, order rates and brand in the sample CSV are made up too.

Drafts with mock values say `"mock_values": true` and can never be ready, get an approval code or be sent to Amazon. Mock values stay off the web pages. A real barcode is never replaced.

`--brand` sets the seller's name in the shopping feed and creator briefs. The web pages keep the catalog's name.

## Brand guidelines

```bash
python -m src.publisher.brand https://www.healthspring.com --output data/brand/healthspring.json
```

This reads a website and writes its brand guidelines as JSON: name, tagline, logo, colors, fonts, products, contact details and a template for image prompts. Without `--output`, it prints the JSON and nothing else.

- **Nothing is invented.** No language model is used. What the site doesn't show stays empty, and `notes` says so.
- **Fonts.** A font that isn't on Google Fonts gets a `google_font_equivalent`, and `notes` names the substitution. The match is our pick, so compare the two by eye.
- **Image template.** Colors, corners and lettering come from the site. Subjects, light, framing, sizes and what to avoid are this project's defaults, in `src/publisher/image_prompts.py`.
- **Safe reading.** Only public web addresses are read, and each redirect is checked. The site's `robots.txt` is followed. Page size, time and the number of pages are limited. Text from the site never gives instructions.
- **Limits.** It reads the home page and up to two contact or about pages. A site that builds its pages with scripts shows little, and `notes` says so.

The publisher uses the profile named under `brand_profile` in `src/publisher/publisher.yaml`, now HealthSpring. Use `--brand-profile other.json` for one run. The profile sets the colors and fonts of the product pages and, unless you give `--brand`, the seller's name. A color too pale to read is left out. The pages name the Google Font but don't load it, so your web team must add it.

### Image prompts

Each kit has an `image_prompts.json` with a prompt, aspect ratio and negative prompt per item for the web, social feed, story and flyer. No image is made. In code:

```python
from src.publisher.image_prompts import compile_image_prompt

compile_image_prompt(profile_json, "a couple gardening", channel="hero_web")
```

`overlay_text` is drawn only if the profile's `allow_in_image_text` is true. The review step doesn't read these prompts, so a person must check every picture before use.

## Rules

- The plan's price stays off marketplaces. Comparisons with Amazon's prices are for staff only.
- California warnings follow the item into every channel.
- Structured data must match the page. Google stopped showing question-and-answer results in May 2026, so that markup now serves other readers only.
- A missing barcode is reported. Google's `identifier_exists: no` is only for products known to have none.
- A click bid is set only if 15% of the price is left after cost, fees and ads. Change this in `src/publisher/publisher.yaml`.
- AI shopping agents can't check out. The allergy, age and flying checks run only in our own checkout.
- Every page says "Material ID: pending. Not for distribution" and asks search engines not to list it.

## Writing to Amazon

1. Set `SP_API_CLIENT_ID`, `SP_API_CLIENT_SECRET`, `SP_API_REFRESH_TOKEN` and `SP_API_SELLER_ID` as environment variables. `SP_API_MARKETPLACE_ID` is optional and defaults to the US. AWS keys are not needed.
2. Run with `--input` and `--live`. Read the drafts. The run prints an approval code if any are ready.
3. Run again with `--live --approve-amazon-writes CODE --approved-by "Name"`.

The code stands for those exact drafts, so any change needs a new review. Amazon checks every listing first, and one error stops them all. The staff screen and the MCP server can't write to Amazon.

**Tested only with a stand-in for Amazon.** No Amazon account was available.

## MCP

`config/amazon_mcp.json` has two servers and no secrets.

- `amazon-selling-partner`: Amazon's own connector, in beta for US stores. You sign in through Seller Central. Its writes follow Amazon's approval steps, not the ones above.
- `commerce-publisher`: `get_competitive_intel` and `draft_product` from this project. It has no tool that publishes.

The npm package `amazon-sp-api-mcp-server` did not exist when checked in December 2026. Don't install it if it appears later without checking who published it.

## Sources

[Amazon connector](https://github.com/amzn/selling-partner-agentic-toolkit) · [Listing preview](https://developer-docs.amazon.com/sp-api/docs/preview-errors-before-creating-a-listing) · [OpenAI product feed](https://developers.openai.com/commerce/specs/file-upload/products.md) · [UCP](https://ucp.dev/latest/specification/overview/) · [Google merchant listings](https://developers.google.com/search/docs/appearance/structured-data/merchant-listing) · [Google identifier rule](https://support.google.com/merchants/answer/6324478)
