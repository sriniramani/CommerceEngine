# Storefront

A shop for 1,504 supplements and over-the-counter items, with an assistant you can type to or talk to. Labels and prices are real. Orders and payments are simulated.

## Run it

Needs Python 3.11 or later and Node 22.12 or later.

```bash
pip install -e ".[platform]"
cd storefront/web && npm install && npm run build && cd ../..
python -m storefront.app        # http://127.0.0.1:8100
```

The first start downloads the speech model. The first view of a product fetches its photo from the brand's store and keeps a copy in `output/`, which Git ignores.

| Setting | Default | What it does |
|---|---|---|
| `STOREFRONT_NAME` | `VeritasHealth` | The name on the page. Check that it is free to use before a public launch |
| `STOREFRONT_PORT` | `8100` | Port |
| `STOREFRONT_URL` | the address in the request | Address used in links for agents and search engines |
| `SUPPLEMENT_OPENAI_API_KEY` | none | Optional. Matches a need by meaning. Without it, matching uses words |

Browsers allow the microphone only on `localhost` or over HTTPS.

## What a shopper can do

| Page | What it does |
|---|---|
| Home | Ask box, example picks, needs, rated and tested products |
| Shop | Search with suggestions, eight filters, sorting by cost per serving |
| Product | The label's facts, daily limits, NIH's words for each ingredient, who should ask first, a cheaper match |
| Find my match | Three questions, then up to three picks with the reason for each |
| FSA planner | What is at risk this year, and one item for each need |
| Compare | Up to four products side by side |
| Checkout | Safety check, FSA split and a simulated order |

## How the picks work

Fixed rules choose, so the same question gets the same answer.

- **Lowest cost:** the least money for each serving.
- **Best rated:** at least 20 reviews, and more reviews count for more.
- **Contents tested:** the label carries a USP Verified or NSF Contents Certified seal. If nothing does, the page says so.

A pick must be named after an ingredient that an NIH page supports for that need. No brand can pay for a place.

## The assistant

`concierge.py` finds products, answers from NIH quotes, and compares, adds and removes items. It never places an order. An emergency gets 911 or Poison Control and no products. For a child or a pregnancy, it asks the shopper to see a doctor.

The browser listens for speech and sends each sentence to this server, which turns it into text with `faster-whisper`. Replies use a voice already on the shopper's device. You can talk over it.

## Safety gates

| Result | What happens |
|---|---|
| `stop`, such as the same medicine twice | The order button stays off, and the server refuses the order |
| `ask`, such as melatonin with warfarin | The shopper must confirm that a pharmacist or doctor agreed |
| `ok` | The page says that our checks found no problem, not that the items are safe |

The server prices every cart. An order must match the cart that the shopper last saw.

## FSA rules

From [IRS Rev. Proc. 2026-35](https://www.irs.gov/pub/irs-drop/rp-26-35.pdf) section 3.16: $3,500 is the most for 2027, and $700 is the most that can carry over. Supplements need a practitioner's recommendation for a diagnosed condition, so the shop never calls one eligible. Items that IRS guidance doesn't clearly cover say "Ask your plan". The planner never adds extra items to use up a balance.

## For shopping agents

- `/llms.txt`, `/catalog.json`, `/sitemap.xml` and JSON-LD on each product page
- `/api/agent/search` for short records
- `window.__AGENTIC_API__` in the browser: search, recommend, cart, overlap check, FSA plan, checkout summary
- `data-agent-*` attributes on products and buttons

No call for agents places an order. A person does that.

## Privacy

Health notes stay in the browser tab. The server uses them to check products and doesn't store them. If the OpenAI key is set, the words of a need go to OpenAI for matching, without the health notes.

## Measured on one computer, 2 January 2027

Chrome, local server, photos already fetched.

| Check | Result |
|---|---|
| Largest paint, home page, four warm loads | 0.17 to 0.59 s |
| Largest paint, other pages | under 0.9 s |
| Layout shift | 0.05 or less |
| Automated accessibility check (axe), 12 pages and 7 steps of a purchase | no problems |
| 20 tasks through `__AGENTIC_API__` | 19 added the right item. One was held back correctly (joint products with warfarin) |
| Prices read in those tasks | 63 of 63 matched the catalog |
| Data exchanged for each task | about 830 tokens |
| Spoken request, through a simulated microphone | understood, and the item was added |

These are local numbers. They don't show how the shop does on a slow phone, with many visitors, or against another store. No shopper has tested it yet.
