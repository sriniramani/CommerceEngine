# CommerceEngine

> Turns a product catalog into checked product pages, marketplace listings and safe customer service, with people making the final decisions.

[![CI](https://github.com/sriniramani/CommerceEngine/actions/workflows/ci.yml/badge.svg)](https://github.com/sriniramani/CommerceEngine/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](./LICENSE)

The demonstration catalog is the HealthSpring 2026 over-the-counter (OTC) booklet, with 628 products. Specialist agents do the work, fixed rules check it, and a person releases it.

**This is a demonstration.** Payments, clinician approvals, competitor prices and barcodes are simulated and marked as such. It is not connected to HealthSpring's ordering system and does not give medical advice.

- **Start here:** [end-to-end demo](docs/end-to-end-demo.mp4), under 3 minutes: five SKUs go through every module, from stock list to checkout
- **Newest:** [storefront demo](docs/storefront-demo.mp4), just over 3 minutes: shop by need or by voice, check your medicines, plan FSA money, and see what AI shopping agents can and can't do
- **Watch:** [full product video](docs/full-product-demo.mp4), 9 minutes: the problem, system design, parts, features, agent design, fine-tuning, RAG and Graph RAG in detail, the live shop, the content it makes and a full product ad
- **Watch:** [product page builder demo](docs/product-pages-demo.mp4), under 4 minutes: one catalog record becomes a checked page with pictures and an order calculator, then a quick run through the other modules
- **For brand owners and investors:** [overview video](docs/investor-demo.mp4), under 8 minutes: the problem, how it is built, RAG and Graph RAG, the workflow, the commercial target and the roadmap
- **Watch:** [CommerceEngine demo](docs/commerce-engine-demo.mp4), about 8 minutes: the problem, the design, every module working, and how RAG and Graph RAG find an answer
- **Watch:** [SafeOTC demo](docs/safeotc-demo.mp4), about 8 minutes: requirements, security, deployment and roadmap in more depth
- **Watch:** [agentic AI deep dive](docs/agentic-ai-deep-dive.mp4), 13 minutes: every agent, the design choices, trade-offs, weak spots and next steps
- **Watch:** [growth suite demo](docs/growth-suite-demo.mp4), 6 minutes: scores, AI visibility, review, feeds and ads over eight simulated weeks
- **Watch:** [video ads demo](docs/ai-video-ads-demo.mp4), under 3 minutes: one product record becomes two ads, a check blocks bad claims, and budget rules decide
- **Watch:** video ads made from one product record, 30 seconds each: [for a TV](ai-video-ads/demo/SUP-0064-tv.mp4) and [for a phone](ai-video-ads/demo/SUP-0064-phone.mp4)
- **Watch:** [customer service agent demo](docs/customer-service-demo.mp4), under 2 minutes, real answers in the SafeOTC shop
- **Watch:** [content demo](docs/content-demo.mp4), under 2 minutes, drafts for all 628 items
- **Go deeper:** [fourteen engineering videos](docs/videos/engineering/README.md), 2 to 3 minutes each, on the design, code, RAG settings, trade-offs, alternatives and roadmap
- **Watch:** [ten component videos](docs/videos/README.md), about 2 minutes each, one for each part of the system
- **Read:** project guide with requirements, scope and roadmap, as [PDF](docs/project-guide.pdf) or [Word](docs/project-guide.docx)

## Contents

1. [What It Does](#what-it-does)
2. [Architecture](#architecture)
3. [Quick Start](#quick-start)
4. [Configuration](#configuration)
5. [Tests](#tests)
6. [Call Analysis](#call-analysis)
7. [Project Structure](#project-structure)
8. [Documents](#documents)
9. [Security](#security)
10. [Contributing](#contributing)
11. [Credits](#credits)
12. [License](#license)

## What It Does

| Part | What it does | Details |
|---|---|---|
| **Storefront** | A shop for 1,504 products with a chat and voice assistant, guided picks, an FSA planner and tools for AI shopping agents. Orders are simulated | [Storefront](storefront/README.md) |
| **SafeOTC** | A web shop that asks six health questions, runs 11 independent checks on every order, and sends risky orders to a clinician before checkout | [Architecture](docs/safeotc-architecture.md) |
| **Creative studio** | Makes a catalog for a chosen audience, with ingredients, alternatives and California warnings | [HealthSpring tools](docs/healthspring.md) |
| **Product pages** | The first step after the catalog: turns one SKU into a checked page with pictures, sources and a calculator for how much to take and order. A person approves it before any channel uses it | [Product pages](product-listing-enhancer/README.md) |
| **Commerce publisher** | Drafts product pages, marketplace listings, ad plans, creator briefs and feeds for AI shopping agents | [Publisher](docs/commerce-publisher.md) |
| **Growth suite** | Compares the ten best sellers with the page that leads each search and in AI answers, then drafts content, feeds and ads for a person to approve | [Growth suite](brand-ai-growth-suite/README.md) |
| **Video ads** | Turns one product record into a 30-second TV ad and phone ad with sources on screen, then drafts Meta and connected TV campaigns and applies budget rules. Ad accounts and results are simulated | [Video ads](ai-video-ads/README.md) |
| **Sales assistant** | Finds products, answers benefit questions with page numbers, keeps a cart and makes an order list | [HealthSpring tools](docs/healthspring.md) |
| **Supplement finder** | Matches 1,024 supplements to a need, quotes NIH for uses and risks, and holds back items that conflict with a medicine. Includes an MCP data store of 121,959 labels | [Supplements](docs/supplements.md) |
| **Evidence graph** | Graph RAG: walks 12,885 links between needs, ingredients, medicines, side effects, 2,939 studies and products, and draws the path behind each answer | [Supplements](docs/supplements.md#evidence-graph-graph-rag) |
| **Nutrition textbook and plans** | A second graph, from an open textbook: answers food and nutrient questions with the page, and builds a food-first plan with a supplement only where food leaves a gap | [Supplements](docs/supplements.md#nutrition-textbook-a-second-graph) |
| **Official pages** | Collects NIH fact sheets and Nutrition.gov for the RAG and the graphs, obeys each site's rules, and quotes them with the date reviewed | [Supplements](docs/supplements.md#official-pages-the-collector) |
| **Simulated day** | Sends made-up shoppers, a flash sale and a recall through the real modules, then a referee checks 16 rules | [Simulated day](docs/simulated-day.md) |
| **Voice agent** | Answers spoken questions, takes simulated orders and returns, and hands medical questions to a person | [Voice agent](docs/voice-agent.md) |
| **Agent evaluation** | Traces every agent run, applies ten exact checks, and stops a release when a test case fails | [Evaluation](docs/evaluation.md) |

Four rules hold it together:

- **No language model sets a price, dose, warning or safety verdict in SafeOTC or the publisher.** Those come from source files, by exact lookup.
- **The strictest check wins.** A check that crashes counts as a block, never a pass.
- **Names and IDs become tokens** before any check or model sees an order.
- **Every decision is logged** in a chain that shows any later edit.

## Architecture

```mermaid
flowchart LR
  GS[Growth suite<br/>brand-ai-growth-suite/] --> R[Person approves] --> EX[Pages, feeds and<br/>paused ad campaigns]
  U[Shoppers, staff,<br/>partner agents] --> API[SafeOTC web service<br/>safeotc/]
  U --> SF[Storefront and assistant<br/>storefront/] --> G
  T[Staff] --> APP[Staff app<br/>app.py]
  K[Callers] --> V[Voice agent<br/>src/voice]
  API --> C[Orchestrator and<br/>11 safety checks<br/>agents/skills]
  API --> P[Commerce publisher<br/>src/publisher]
  F --> PP[Product pages<br/>product-listing-enhancer/] --> PA[Person approves] --> P
  API --> ST[Creative studio<br/>src/studio]
  API --> G[Supplement finder,<br/>evidence graph, basket check<br/>src/supplements]
  APP --> ST
  APP --> SA[Sales assistant<br/>src/sales]
  APP --> G
  V --> G
  C --> F[(Source facts<br/>data/)]
  P --> F
  ST --> F
  SA --> F
  G --> F
```

Risky orders wait for a clinician. Pages and listings go through a critic, then a person releases them. Every decision goes to the log, and `evals/` grades each agent run.

It is built with Python, FastAPI, React, LangGraph and SQLite. See [docs/safeotc-architecture.md](docs/safeotc-architecture.md) for each part, the agents' limits and the deployment options.

## Quick Start

You need Python 3.11 or later, and Node.js for the SafeOTC screens.

```bash
git clone https://github.com/sriniramani/CommerceEngine.git
cd CommerceEngine
python -m venv venv && source venv/bin/activate   # Windows: venv\Scripts\activate
pip install -e ".[dev,platform]"
```

**SafeOTC web shop and staff tools.** No language model or API key is needed.

```bash
cd frontend && npm ci && npm run build && cd ..
SAFEOTC_ENV=dev SAFEOTC_ADMIN_KEY=choose-a-key python -m safeotc.api   # http://127.0.0.1:8000
```

On Windows PowerShell, set `$env:SAFEOTC_ENV="dev"` and `$env:SAFEOTC_ADMIN_KEY="choose-a-key"` first, then run `python -m safeotc.api`. The staff tools ask for the admin key you chose.

**Storefront**, with the chat and voice assistant. Needs Node 22.12 or later to build the page:

```bash
cd storefront/web && npm install && npm run build && cd ../..
python -m storefront.app        # http://127.0.0.1:8100
```

**Product pages**, one for each SKU. Needs Node 22.18 or later. Without keys it makes a dry run, which costs nothing:

```bash
cd product-listing-enhancer && npm install
npm start               # opens on http://127.0.0.1:3100, use the address it prints
```

**Commerce publisher**, with simulated market facts:

```bash
python -m src.publisher.pipeline --demo --output output   # four sample items
python -m src.publisher.brand https://www.healthspring.com --output brand.json  # brand guidelines from a website
python -m src.publisher.gallery                           # all 628 items, with a page to browse them
```

**Voice customer service agent**, with simulated members and orders:

```bash
python -m src.voice.server      # http://127.0.0.1:8090
```

**Staff app**, with the sales assistant, supplement finder, creative studio, simulated day and call analysis:

```bash
cp .env.example .env    # add a language model key
python app.py           # http://127.0.0.1:7860
```

## Configuration

Every setting is an environment variable. The main ones for SafeOTC:

| Variable | Default | Effect |
|---|---|---|
| `SAFEOTC_ENV` | `prod` | `dev` allows local keys and simulated approvals and payments. Never use `dev` for real members. |
| `SAFEOTC_ADMIN_KEY` / `SAFEOTC_REVIEWER_KEY` | unset | Keys for the staff tools and the clinician page |
| `SAFEOTC_LOGIN_USER` / `SAFEOTC_LOGIN_HASH` | unset | Turns on site sign-in |
| `SAFEOTC_APP_SECRET` | unset | Signing secret, required outside `dev` |
| `SAFEOTC_KMS` / `SAFEOTC_KMS_KEY` | `local` / unset | Where the encryption key is kept |
| `SAFEOTC_PUBLIC_URL` | `http://127.0.0.1:8000` | Address used in links |

The full list is in [SafeOTC architecture](docs/safeotc-architecture.md#settings). Settings for `app.py`, including the language model (`LLM_PROVIDER` is `openai`, `gemini` or `groq`), are explained in [.env.example](.env.example). Deployment files for AWS, Google Cloud, Azure and Docker are in [deploy/](deploy/). Only the AWS server setup has been run live.

## Tests

```bash
pytest tests/ -v         # 1,027 unit, integration and security tests
python -m evals run      # 26 agent cases, 3 simulated days, 35 graph questions; a failure stops a release
ruff check .
```

GitHub Actions runs the release gate and most of the tests on each push, on Python 3.11 and 3.12.

## Call Analysis

This part is inherited [starter code](CREDITS.md). `app.py` also has an **Analyze Call** tab. It turns a recorded call into a transcript, a summary, a quality score and a report, and removes personal details before a language model reads the text. It needs `ffmpeg` and a language model key. See [Getting Started](docs/getting-started.md) for setup and [Architecture](docs/architecture.md) for the design.

## Project Structure

```
CommerceEngine/
├── safeotc/        SafeOTC web service: orders, approvals, sign-in, encryption, log
├── frontend/       SafeOTC screens (React)
├── agents/         11 checks and other agent skills, locked by hash
├── src/
│   ├── catalog/    product facts
│   ├── safety/     allergy, ingredient, aviation, plan and California rules
│   ├── studio/     creative studio
│   ├── publisher/  commerce publisher
│   ├── sales/      sales assistant
│   ├── supplements/ finder, evidence graph, FDA updates and MCP data store
│   ├── voice/      voice customer service agent
│   ├── simulation/ the simulated day and its referee
│   ├── listings.py hands the catalog to the product pages, and approved pages to the publisher
│   ├── products.py, basket.py   one product list and one basket check for every part
│   └── ...         call analysis, shared security code and the app.py screens
├── storefront/     the shop, its assistant and its checks (Python), and the page in web/ (TypeScript)
├── brand-ai-growth-suite/   search and AI visibility, product feeds and ad drafts, with a review dashboard
├── product-listing-enhancer/   a product page for each SKU, with an order calculator and approval (TypeScript)
├── ai-video-ads/   video ads for a TV and a phone, claims check, campaigns and budget rules (TypeScript)
├── evals/          agent evaluation: checks, judges, test cases
├── prompts/        prompts for the voice agent and its test calls
├── mcp_server/     read-only tools for other agents
├── data/           catalog, safety rules, supplements, simulated members and samples
├── deploy/         AWS, Google Cloud, Azure and Docker files
├── tests/          unit, integration and security tests
└── docs/           guides, design documents and videos
```

## Documents

| Document | Covers |
|---|---|
| [Project guide](docs/project-guide.pdf) | Requirements, current scope, roadmap and evaluation criteria |
| [SafeOTC architecture](docs/safeotc-architecture.md) | Parts, agents and their limits, decisions people make |
| [Storefront](storefront/README.md) | Pages, picks, assistant, safety gates, FSA rules, agent tools, measurements |
| [HealthSpring tools](docs/healthspring.md) | Sales assistant, creative studio, supplement guide page, loading another catalog |
| [Call analysis architecture](docs/architecture.md) | How a recorded call becomes a score and a report |
| [Product pages](product-listing-enhancer/README.md) | Research, writing, claims check, pictures, order calculator, approval |
| [Commerce publisher](docs/commerce-publisher.md) | Steps, output, mock barcodes, sending to Amazon |
| [Growth suite](brand-ai-growth-suite/README.md) | Audit against the leading page, content for six channels, feeds, OpenAI, Meta and Google ads, approval |
| [Video ads](ai-video-ads/README.md) | Script, claims check, rendering, VAST tag, Meta campaigns, budget rules, what is simulated |
| [Example nutrition plans](docs/nutrition-plans.md) | Eight made-up people and the plan each one gets |
| [Supplements](docs/supplements.md) | Inventory, finder, evidence graph, nutrition textbook and plans, basket check, FDA updates, MCP data store, sources and gaps |
| [Simulated day](docs/simulated-day.md) | A day of made-up shoppers, the referee, and what each part gained |
| [Voice agent](docs/voice-agent.md) | How it works, test results, work needed before real use |
| [Agent evaluation](docs/evaluation.md) | Traces, checks, judges and the release gate |
| [Security and compliance](docs/security-and-compliance.md) | Controls, known limits, work needed before real use |
| [API and MCP contracts](docs/api-and-mcp-contracts.md) | Endpoints and agent tools |
| [Interface design](docs/ui-design-system.md) | Colors, type and components |
| [Changelog](CHANGELOG.md) | What changed |
| [Credits](CREDITS.md) | Which files came from the starter code |

## Security

Report a vulnerability privately, as described in [SECURITY.md](SECURITY.md). The controls and known limits are in [docs/security-and-compliance.md](docs/security-and-compliance.md).

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Branch from `main`, run the tests and `ruff check .` before pushing, and keep each pull request to one topic.

## Credits

The call analysis code, its tests and samples, and the original documents are **starter code inherited by this project**. SafeOTC, the catalog tools, the creative studio, the publisher, supplements, the voice agent, the simulated day and agent evaluation were added on top. [CREDITS.md](CREDITS.md) lists which files came from where.

## License

MIT. See [LICENSE](LICENSE). The work is provided "AS IS", without warranty of any kind.
