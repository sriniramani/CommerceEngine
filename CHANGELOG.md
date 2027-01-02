# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Storefront (`storefront/`): search, guided picks, product pages with NIH evidence, an FSA planner, a comparison, a checked cart, and a chat and voice assistant. Agents get `llms.txt`, a catalog feed and a browser API that can't place orders. Orders are simulated.
- Official pages (`src/supplements/sources*.py`): a collector for NIH fact sheets and Nutrition.gov, which feeds the RAG and both graphs. Ten other sites are linked, not read.
- Nutrition textbook graph (`src/supplements/nutrition*.py`): 157 quoted facts, 218 food amounts and 1,286 passages from *Human Nutrition: 2020 Edition* (CC BY 4.0) in one SQLite file, joined to the supplement graph. Answers name the page.
- Nutrition plans (`src/supplements/plans.py`): daily amounts, two sample days, and a supplement only where food leaves a gap. Eight examples in `docs/nutrition-plans.md`.
- 24 supplements for components the book teaches, 50 ingredients, 623 studies and two MCP tools.
- HealthSpring 2026 OTC catalog (`data/catalog/`) and the ingestion that builds it from the booklet PDF (`src/catalog/`).
- Sales Assistant tab (`src/sales/`): product search, cart, allowance tracking, benefit questions, order list PDF, and QA scoring of chats.
- Creative Studio tab (`src/studio/`): strategist, copywriter, visual director, compliance auditor and project manager on LangGraph, human approval, and a ZIP with the web and print catalog.
- Optional read-only MCP server for the catalog (`src/catalog/mcp_server.py`).
- Two tables, `sales_orders` and `campaigns`, created at startup. Existing tables are unchanged.
- SafeOTC platform (`safeotc/`, `agents/`, `frontend/`): six-question intake, 11 independent check skills with a hash lock, signed clinician approval, simulated checkout, care card, sign-in, A2A endpoint and tamper-evident decision log.
- Allergy, ingredient, FAA, Aetna and California rules (`src/safety/`, `data/safety/`), also used by the Sales Assistant.
- People decide, with the safest option listed first and selected: suggested products, flagged orders, clinician approvals and catalog release.
- California catalog editions for a chosen audience, with active ingredients, alternatives, reasons and Proposition 65 warnings (`src/studio/editions.py`).
- Commerce publisher (`src/publisher/`): drafts for a website, marketplaces, ads, creators and AI shopping feeds, a critic, human release, and an Amazon write that needs a named approver and the code of the exact drafts. See `docs/commerce-publisher.md`.
- Growth suite (`brand-ai-growth-suite/`): scores the ten best sellers against the leading page for search, answer engines and AI citations, drafts content for six channels, product feeds, and OpenAI, Meta and Google ads, and has a separate model judge every draft. A person approves in a Next.js dashboard before anything is exported or sent. Campaigns are always created paused. The dashboard charts scores over time, `python -m shared.story` fills it with eight simulated weeks, and a video shows every part (`docs/growth-suite-demo.mp4`).
- Brand guidelines from a website as JSON (`python -m src.publisher.brand`), with an image prompt template and `compile_image_prompt`. The publisher now uses the colors and fonts of healthspring.com on its product pages.
- Simulated competitors, prices and seller facts for commerce publisher demos (`--demo`), always marked.
- Storefront demo video recorded from the running shop, with a spoken conversation (`docs/storefront-demo.mp4`).
- Video that takes five SKUs through every module, from stock list to checkout (`docs/end-to-end-demo.mp4`).
- Overview video for brand owners and investors: problem, design, RAG and Graph RAG, workflow, commercial target and roadmap (`docs/investor-demo.mp4`).
- Full product video (`docs/full-product-demo.mp4`): problem, design, features, RAG and Graph RAG, live shop and product ad.
- Product page builder demo video: making, checking and approving one page, the safety fix it led to, and a quick run through the other modules (`docs/product-pages-demo.mp4`).
- Video of the customer service agent answering in the SafeOTC shop (`docs/customer-service-demo.mp4`).
- Technical video on the agentic AI design, its trade-offs and possible improvements (`docs/agentic-ai-deep-dive.mp4`).
- Content demo (`python -m src.publisher.gallery`): drafts for every catalog item, with a page to browse and present them, and a short video (`docs/content-demo.mp4`).
- Mock barcodes, CSV input and a sample file (`data/sample_catalog.csv`) for commerce publisher demos. Mock drafts can never be sent.
- Deployment files for AWS, Google Cloud, Azure and Docker (`deploy/`).
- Project guide (`docs/project-guide.pdf`, `.docx`): requirements, current scope, a 34-capability roadmap with dollar targets, production readiness for agents, and review criteria. The demo video covers the design, software components, security, evaluation, deployment and roadmap parts.
- Agent evaluation (`src/tracing.py`, `evals/`): traces of every agent run, ten exact checks, four model judges, a release gate in CI and packaging, background checks in production, alerts, and a staff review queue that turns failures into tests. See `docs/evaluation.md`.
- Chat answers with a wrong item number or price are held back before the shopper sees them.
- Supplement inventory of 1,000 items, a finder that matches them to a need using NIH quotes, and a read-only MCP data store of 121,959 labels (`src/supplements/`). See `docs/supplements.md`.
- Voice customer service agent with seven rule-checked tools and an audit log, all simulated (`src/voice/`), 1,000 test calls and the prompts behind them (`prompts/`). See `docs/voice-agent.md`.
- FDA supplement recalls, hidden-drug warnings and news, read with Firecrawl (`src/supplements/updates.py`). Products a recall may cover are never offered.
- Supplement gaps filled from the makers' own store pages, read with Firecrawl or directly (`src/supplements/details.py`): form, missing warnings, 809 store ratings and 72 California warnings, each with its source.
- Fixed: three supplements were joined to the wrong store page by a wrong barcode in the store, and are replaced. Eleven pack sizes now match what the price buys.
- Engineering video series (`docs/videos/engineering/`): fourteen narrated videos on the design, modules, agent patterns, code, RAG settings, trade-offs, alternatives, deployment and roadmap.
- Benchmark of the supplement finder against GPT-4o, with and without retrieval (`python -m evals.supplements.benchmark`), with results in `docs/supplements.md`.
- Ten short technical videos, one for each component, with a list that also links the longer demos (`docs/videos/`).
- Evidence graph (Graph RAG) for supplements (`src/supplements/graph*.py`): 10,605 sourced links, 2,316 PubMed studies, and a picture of the path behind each answer, in the shop, the staff app, the API and the MCP server. It uses iDISK 2.0 and ideas from supplements-rag. See `docs/supplements.md`.
- One product list and one basket check for every module (`src/products.py`, `src/basket.py`), with new uses in each. See `docs/simulated-day.md`.
- Simulated day with a referee (`src/simulation/`), also part of the release gate.
- Other stores' prices for 13 supplements, found by web search and marked with their source (`data/supplements/market.json`).
- CommerceEngine demo video (`docs/commerce-engine-demo.mp4`), with animated RAG and Graph RAG explanations and every module working.
- One more pattern for messages that try to change an agent's rules.
- QA scoring checks calls that mention the OTC benefit against the booklet's rules and prices.

- `LICENSE` file (MIT) at the repo root.
- `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `SECURITY.md`, and this `CHANGELOG.md`.
- `docs/architecture.md` with system, sequence, state-machine, class, and ER diagrams, and a "what lives where" table mapping concepts to file paths and line ranges.
- `docs/getting-started.md` covering the minimal setup-to-first-call path.
- `.editorconfig` describing whitespace conventions consistent with the existing code.
- `.github/workflows/ci.yml` running ruff (lint and format check) and pytest (unit and security suites) on every push and pull request.
- `.github/ISSUE_TEMPLATE/bug_report.md`, `.github/ISSUE_TEMPLATE/feature_request.md`, and `.github/PULL_REQUEST_TEMPLATE.md`.
- `Dockerfile` mirroring the HuggingFace Space configuration for local container builds.
- Product pages (`product-listing-enhancer/`, `src/listings.py`): the first step after the catalog. One SKU becomes a page with pictures, sources, search data and an order calculator that never passes the label or the adult daily limit. It can use Tavily and Gemini, or run without keys. A person approves each page, and the publisher then uses it.
- Video ads (`ai-video-ads/`): a 30-second TV ad and phone ad from one product record, a claims check, VAST 4.2 tags, Meta campaign drafts, budget rules, a page for one SKU and a demo video. Ad accounts and results are simulated.

### Fixed

- "I take warfarin, I need something to help me sleep", with a comma as speech-to-text writes it, no longer reads the request as a medicine. The shared safety intake now splits the two, so every module gets the fix.
- Storefront: "add the first one" with nothing shown asks which product, and the page scrolls up to the confirmation after an order.
- A product held back as a precaution no longer says "NIH warns" beside an NIH sentence on another subject. The same products are held back as before. This covers the finder, basket check and evidence graph.
- The medicine check note no longer reads as if levothyroxine were a blood thinner. Medicines it does not know are now joined with "or".
- Ten interactions NIH names, such as iron with thyroid medicine and calcium with lithium, now hold a product back in the finder, basket check, graph and plans.
- A child who has swallowed pills ("My baby swallowed my iron pills") is now an emergency with the Poison Control number, in every agent. Before, the answer was to ask a doctor or pharmacist.
- "My 6 year old", "in pregnancy" and "took a whole bottle of pills" now reach the safety checks in the finder, sales chat and voice agent.
- "Vitamin B1" no longer matches "vitamin B12". 37 products lost a wrong thiamin tag.
- The SafeOTC header fits on a phone.
- A new supplement never takes an item number already in use.
- The adult daily limit check now reads the magnesium or zinc itself, not the weight of the compound that holds it. This frees 12 products that were wrongly blocked. Without a daily value on the nutrient's own line, the larger number still counts.
- The voice agent no longer takes "I'm calling from the car" plus a symptom the caller wants help with as a side effect. The 1,000 practice calls were written again, as the shop now offers more products.
- Someone who takes a blood thinner now needs a clinician's agreement for products with melatonin, as NIH advises. Before, the shop could suggest a melatonin tablet first (`src/safety/guard.py`).
- The Docker image for the staff app now includes `data/voice`. Without it, the Simulated Day tab failed.
- The supplement finder tab loads on Python 3.11 again.
- A question about one medicine, such as blood thinners, no longer adds the person's other medicines to the answer.
- The customer service agent no longer offers a cold sore treatment for a cold, or children's items unless the shopper mentions a child. When they do, it shows only items labeled for children.
- The decision log no longer mistakes part of a file fingerprint for a phone number.

### Changed

- Brought every document in line with the code: call analysis, API, security, settings, setup and contributor guides. `CONTRIBUTING.md` now names the MIT license.
- `make lint`, `make format` and CI cover every code folder, and CI also checks formatting.
- The live AWS site runs this version, including the evidence graph.
- Credited the call analysis code and the original documents as inherited starter code (`CREDITS.md`).
- Rewrote `README.md` around CommerceEngine and SafeOTC. Call analysis is now one short section, and the project guide and demo video match. The Hugging Face Space header was removed.
- Switched license from `CC BY-NC 4.0` to `MIT` for broader reuse.

## [0.2.0] - prior release on `main`

Reference: `docs/architecture.md` describes the functionality of version 0.2.0.
