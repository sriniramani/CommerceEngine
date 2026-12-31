# Video ads

One product record becomes a 30-second TV ad and a 30-second phone ad. A claims check reads every word, a person approves, and campaigns are drafted for Meta and three TV platforms.

**Watch:** [the demo](../docs/ai-video-ads-demo.mp4), 2 minutes 28 seconds: the whole flow for one product.

**See the result:** [TV ad](demo/SUP-0064-tv.mp4), [phone ad](demo/SUP-0064-phone.mp4), or download the folder and open `demo/index.html`.

The product, price, label and sources are real. Competitors, ad accounts and results are made up and marked "Simulated". No ad has run.

## Run it

You need Node 22.18 or later.

```bash
npm install
npm run demo     # the whole flow for SUP-0064, about 2 minutes, then open demo/index.html
npm start        # the same page with working buttons; open the address it prints
npm test
```

The first render downloads a small browser (about 130 MB). If the computer runs out of memory, set `RENDER_CONCURRENCY=1`.

## How it works

```mermaid
flowchart LR
  P[Product record] --> W[Script writer]
  C[Competitor ads] --> W
  W --> F{Claims check}
  F -- problems --> W
  F -- passed --> V[Voice, captions,<br/>two videos]
  V --> R[Person approves]
  R --> M[Meta campaign<br/>drafts]
  R --> T[TV campaigns<br/>VAST 4.2 tag]
  M --> B[Budget rules]
  T --> B
```

| Folder | What it does |
|---|---|
| `packages/db` | PostgreSQL tables. Without `DATABASE_URL` it uses PGlite, which is PostgreSQL inside the process |
| `apps/intel-worker` | Reads competitor ads and lists what they leave out |
| `apps/script-engine` | Writes the four scenes and checks the claims |
| `apps/render-worker` | Voice, captions and video with Remotion |
| `apps/orchestrator-api` | API, VAST tag, tracking pixel, Meta campaigns, budget rules |
| `apps/web` | The page for one SKU |

### The claims check

It is plain code with no model, so the same script always gets the same answer. It rejects:

- treatment words and disease names
- any number that is not in the product record
- any benefit that is not word for word in its source
- claims we can't prove, such as "clinically proven" or "20% off"
- a script that doesn't fit the time of its scene

It runs when a script is written and again when a person approves it. A rejected draft goes back to the writer with the reasons, at most three times.

It works from word lists, so it can miss a new way to say something. That is why a person approves each video.

### The budget rules

| Sales for each $1 spent | Decision |
|---|---|
| Less than $50 spent so far | Wait |
| Under $1.20 | Stop that video |
| $1.20 to $2.99 | Keep |
| $3.00 or more | Raise the daily budget 25%, at most once in 24 hours, up to $5,000 |

`npm start` applies them every hour.

## Connect real services

Everything works without keys. Each key replaces one stand-in.

| Set | To get |
|---|---|
| `ADS_WRITER=claude`, and `ant auth login` or `ANTHROPIC_API_KEY` ([ant CLI](https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart)) | Scripts by Claude Opus 5.6 instead of the template. This model needs 30-day data retention |
| `ELEVENLABS_API_KEY`, `ELEVENLABS_VOICE_ID` | A voice for new scripts. Without it, a new script has captions and music but no voice |
| `YOUTUBE_API_KEY`, `META_AD_LIBRARY_TOKEN` | Real competitor ads from the official APIs. They give no transcripts, so gaps are found only for ads that have one |
| `META_ACCESS_TOKEN`, `META_AD_ACCOUNT_ID`, `META_PAGE_ID`, `META_PIXEL_ID` | **Real Meta campaigns. They are created paused, and the Start button spends money** |
| `DATABASE_URL` | Your own PostgreSQL |
| `HOST_BASE_URL`, `ADS_ADMIN_KEY` | The public address in VAST tags, and a fixed operator key |

The live connections have been tested only against stand-ins, not against real accounts.

## API

All calls need `Authorization: Bearer <operator key>`, except the VAST tag and the pixel, which TV players call.

| Call | What it does |
|---|---|
| `POST /v1/intel/scan` | Read competitor ads for a SKU |
| `POST /v1/creatives/generate-batch` | Write, check and render up to 50 SKUs |
| `POST /v1/creatives/:id/review` | Approve or reject |
| `POST /v1/campaigns/launch` | Draft campaigns for approved videos |
| `POST /v1/campaigns/:id/start` | Start one |
| `POST /v1/campaigns/optimize` | Apply the budget rules now |
| `GET /v1/vast/:campaignId/:creativeId.xml` | The tag for a TV ad server. Empty when the campaign isn't running |
| `GET /v1/track/:event` | Counts views, quarters and clicks |

## Not built

- Results from Meta or TV platforms, and matching of sales to ads. Only the simulated day fills them in
- Buying TV time. The OpenRTB deal is a file to give to a buying platform
- Generated film scenes. The video uses the product photo and motion graphics
- New scripts written from the winning ads
- A cloud render queue and storage. Videos render one at a time on this computer

## Add a product

Add a record to `data/products.json` and a cut-out photo to `apps/render-worker/assets`. Each benefit must be part of the quote it names, or the record is refused.

## Before you use an ad

- The brand owner must agree to the use of its name, label and photo.
- Look up the NSF mark. We only saw it on the label photo.
- Have a lawyer read the claims. The FDA text on screen doesn't replace that.
- Remotion is free for individuals and small companies. Larger ones need [a licence](https://www.remotion.dev/license).

The voice was made with Kokoro (Apache 2.0), the font is Inter (OFL), and the music was written for this project.
