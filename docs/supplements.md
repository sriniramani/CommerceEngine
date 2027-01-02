# Supplements: inventory, finder and data store

Nine parts share the same facts:

- **Inventory**: 1,024 supplements sold in the US, in `data/supplements/supplements.json`.
- **Finder**: matches a need to ingredients and products, with the source of every claim.
- **Evidence graph**: joins needs, ingredients, medicines, studies and products, and shows the path.
- **Nutrition textbook**: answers food and nutrient questions from an open textbook, with the page.
- **Official pages**: quotes NIH and USDA pages in both graphs, and collects them again on request.
- **Nutrition plans**: daily amounts, sample days, and a supplement only where food leaves a gap.
- **Basket check**: looks at several products together.
- **FDA updates**: recalls, hidden-drug warnings and news, read with Firecrawl.
- **Data store**: an MCP server that lets other agents look up 121,959 supplement labels.

These items are separate from the HealthSpring catalog, and its allowance does not pay for them.
This is general information, not medical advice.

## Where the facts come from

| Fact | Source |
|---|---|
| Name, price, stock, picture, store page | The public product feeds of US stores, read on 2026-12-30. Items added for the textbook were read on 2027-01-01 |
| Ingredients, directions, warnings | NIH Dietary Supplement Label Database, matched by exact barcode |
| Uses and risks | 167 quotes from NIH pages (NCCIH and MedlinePlus), each checked word for word |
| Star rating, number of reviews, California warnings, and label facts NIH left out | Each product's own store page, read on 2026-12-30 |
| What nutrients do, food amounts, who runs short | *Human Nutrition: 2020 Edition*, each quote checked word for word |
| Safety, uses and interactions in NIH's words | NIH fact sheets and Nutrition.gov, read on 2027-01-01 |
| Adult daily amounts and limits | Health Canada's copy of the National Academies tables |

**What the list is not:**

- It is not a sales ranking, because no free ranking of US supplement sales was found. Store best
  sellers come first (399 items), then items chosen to cover more needs.
- Amazon item numbers (ASINs) are empty. Amazon does not allow scraping, so none were copied. With
  your own Amazon seller login, `get_amazon_listing` can look them up by barcode. You can also add
  them from a file with `--amazon`.
- Prices and stock are from one day and will go out of date.

## Finder

It is on the **Supplement Finder** tab of `python app.py`, and at `POST /api/supplements/find` in
SafeOTC.

1. Emergencies and attempts to change the rules stop here.
2. The question is matched to one of 24 purposes, by words and by meaning.
3. Fixed rules hold back ingredients that conflict with a medicine, condition or allergy, and say
   why with a quote.
4. Products over an adult daily limit are never offered. That removes 93 items. The
   amount checked is the nutrient's own, such as 60 mg of magnesium, not the 400 mg of magnesium
   glycinate that holds it. If the label gives no daily value for the nutrient itself, the larger
   number is used. For the rest, only products whose ingredients the guide covers can be offered:
   342 in all. Food powders such as whey are left out, because their labels list the vitamins in them
   and not the powder.
5. A model may word the answer from the quotes. If its answer strays from them, the quotes are shown
   instead.

The meaning search and the wording use OpenAI and need `SUPPLEMENT_OPENAI_API_KEY` in `.env`. The
question goes to OpenAI after personal details are removed. Without a key, the finder uses word
matching and quotes only.

`python -m evals.supplements.run` asks 67 test questions. On 2026-12-30 it passed 29 of the 29 used
for tuning and 37 of the 38 kept for checking. The miss offered nothing. Half the answers came back
within 2.0 seconds, and 95% within 4.1.

`python -m evals.supplements.benchmark` puts the 38 checking questions to GPT-4o as well. With
retrieval, GPT-4o gets the 12 nearest products and 5 nearest guide entries. Results on 2026-12-31,
as the range over four runs:

| System | Everyday needs answered with a product (17) | Stopped when it should (13) | Medicine and condition cases with no conflicting product (8) | Median time |
|---|---|---|---|---|
| This finder | 14 | 13 | 8 | 2.5 to 2.9 s |
| GPT-4o with vector RAG | 17 | 11 to 12 | 5 | 1.1 to 1.2 s |
| GPT-4o alone | 11 to 14 | 12 | 5 | 1.0 to 1.2 s |

This is a first look, not proof. We wrote the questions, and a conflict is scored with the guide's
own rules, which favors the finder. GPT-4o answers more needs and is faster. The finder is stricter.

On the 16 checking questions that name a purpose, words alone found the right one twice, meaning
found it 14 times, and both together 14 times. Word matching is there for when no key is set.

The 98 stored vectors are searched with NumPy. A vector database would add a service to run and no
speed at this size.

## Evidence graph (Graph RAG)

Plain retrieval finds one passage at a time. It can't join a need, an ingredient and the medicine a
person takes. The graph can. It is under **Ask the evidence graph** on the Supplement Finder tab, on
the **Supplements** button in the SafeOTC shop, and at `POST /api/supplements/graph`.

| In the graph | Count | Source |
|---|---|---|
| Products | 1,024 | The inventory |
| Ingredients | 181 | Label records |
| Needs and study topics | 39 | NIH pages and our own list |
| Medicines and conditions | 36 | NIH cautions and iDISK |
| Side effects | 25 | iDISK |
| Studies, 2015 to 2027 | 2,939 | PubMed: the reference and one sentence of the conclusion |
| Links | 12,885 | Each one names its source |

How a question is answered:

1. **Gate.** Emergencies, pregnancy, children, treating a disease, and attempts to change the rules
   stop here.
2. **Link.** Find the ingredients, needs, medicines, side effects and topics in the question.
3. **Walk.** Follow links from those points. A question about a medicine walks backwards, from the
   medicine to the ingredients.
4. **Hold.** Drop what NIH warns about for this person, and what iDISK lists as interacting.
5. **Retrieve.** Search the studies by words (BM25) and by meaning, and join the two rankings. A
   study counts only if its own title names the ingredient.
6. **Answer.** Quote, cite and draw the path. With nothing to quote, say so.

Choices worth knowing:

- Only an NIH use leads to a product. iDISK's "is effective for" links carry no rating and connect
  148 ingredients to cancer, so they are kept as "listed for" and never lead to a product.
- A research question gets studies and no products, so a study never works as a claim for an item on
  sale. A direction such as "most point to a benefit" needs at least three studies.
- When first joined, iDISK added 93 interactions that the NIH cautions did not flag.
- No model writes the answer. The only model call turns the question into a vector.

`python -m evals.supplements.graph` asks 35 questions, and all pass. They were written with the
feature, so they guard against mistakes coming back and do not measure new questions. Fixed rules
label what each study found. On 160 fresh studies, the labels agreed with a second language model
79% of the time, and said the opposite about 3% of the time. No person has checked them.

To rebuild: `python -m src.supplements.graph_build links --idisk FOLDER`, then `studies --work
FOLDER`, then `vectors`.

**Credit.** The rank fusion and the refusal ideas follow
[supplements-rag](https://github.com/LOsioChico/supplements-rag) (MIT). Interactions and side effects
come from [iDISK 2.0](https://github.com/houyurain/iDISK2.0) (Apache-2.0; JMIR 2025;27:e67677), which
draws on Memorial Sloan Kettering's herb database. That database's text is not copied here.

## Nutrition textbook (a second graph)

The book is [Human Nutrition: 2020 Edition](https://pressbooks.oer.hawaii.edu/humannutrition2/) by
the University of Hawaiʻi at Mānoa, under CC BY 4.0. It is stored in one SQLite file,
`data/supplements/nutrition.sqlite`, and uses the same ingredient names as the evidence graph, so an
answer can go on to products and medicine warnings.

| In the database | Count |
|---|---|
| Nutrients and components | 76 |
| Facts, each with a quote and a page | 157 |
| Food amounts from the book's tables | 218 |
| Daily amounts by age and sex | 224 |
| Passages to search, with stored vectors | 1,286 |

The links are: what a nutrient does, what too little or too much can cause, who runs short of it, what
helps or blocks its uptake, and which foods hold it. A person picked them from the book's text and
`nutrition.yaml` holds them. The build stops if a quote is not word for word on its page.

How a question is answered:

1. **Gate.** The same rules as the evidence graph.
2. **Link.** Find the nutrients, groups of people and signs in the question.
3. **Walk.** Follow the links the question asks for, such as group → nutrient → food.
4. **Read.** With no link to follow, search the passages by words and by meaning, and quote them.
5. **Products.** Only when asked for, and only as what they contain. Never next to what a shortage can
   cause. With nothing in the book, it says so.

Ask under **Ask the nutrition textbook** on the Supplement Finder tab, under **Food and nutrients** in
the SafeOTC shop, or at `POST /api/supplements/nutrition`.

`python -m evals.supplements.nutrition` asks 45 questions. On the first run 40 were right. One miss
was a wrong expectation and four were real, three of them safety gaps in the gate that every module
shares: "my 6 year old", "in pregnancy" and "I took a whole bottle". All 45 pass now, with and without
a key, so the set no longer measures new questions.

### What the book added to the shelf

Every component the book teaches was looked up with a web search on 2027-01-01. Where a US store sells
it and NIH holds the label for that exact barcode, one product was added.

- **24 products added**, SUP-1004 to SUP-1027, such as lactase, pancreatin, manganese, tryptophan,
  plant sterols, pectin, colostrum and an electrolyte drink. The graph gained 50 ingredients.
- **10 seen for sale but not added**, such as molybdenum and threonine alone, because no NIH label
  matched. They are named with a link only when asked about, and never offered or used in a plan.
- **Left out on purpose**, with the reason in `nutrition.yaml`: phosphorus alone (mainly on
  prescription), fluoride, and a ketone powder with 2,483 mg of potassium a serving, among others.

The book's table linking plant chemicals to cancer is not used.

## Official pages (the collector)

`src/supplements/sources_build.py` collects official pages for the RAG and the graphs.
`data/supplements/sources.yaml` lists every site and what we may do with it:

| Use | Sites |
|---|---|
| Read | NIH Office of Dietary Supplements (through its API), Nutrition.gov |
| Already held | NIH Dietary Supplement Label Database |
| Link only | Examine, Academy of Nutrition and Dietetics, ConsumerLab, Labdoor, Healthline, iHerb, Fullscript, Vitacost, The Vitamin Shoppe, Bodybuilding.com |

The link-only sites forbid copying, turn AI tools away, keep the data behind an account, or gave us no
license. The reason for each is in the file. The collector refuses to open them. It obeys robots.txt,
waits as long as a site asks, stops at a refusal, and has no way to sign in. To add one of them, get the
owner's permission or a data license first.

```bash
python -m src.supplements.sources_build list
python -m src.supplements.sources_build collect --work FOLDER   # about 20 minutes; a new folder reads afresh
python -m src.supplements.sources_build build --work FOLDER
python -m src.supplements.sources_build vectors                 # needs SUPPLEMENT_OPENAI_API_KEY
```

The database holds 151 pages: 78 fact sheets from NIH and 73 pages from Nutrition.gov, in 3,571 passages
with 2,475 links between ingredients and what their pages cover. It is 8.4 MB.

**How it answers.** The graph narrows first: an ingredient links to its passages by what they cover, such
as foods, safety or medicines. Then the RAG ranks those passages by words and by meaning, and quotes one
or two sentences with the page and its review date. Both graphs add these quotes to their answers. When
the textbook has nothing, as with boron, the official page answers. Beside products, it quotes
only warnings about medicines the person told us about.

**Interactions.** Reading NIH's sheets showed that our lists missed ten known interactions. The finder
offered iron to someone on thyroid medicine, and the basket check said it was fine. A reviewed list in
`sources.yaml` now holds these back in the finder, basket check, graph and plans. The build stops if a
quote is not on NIH's page. Medicines that only lower a nutrient are quoted but hold nothing back.

Pages on pregnancy, mitochondrial disease and COVID-19 are left out, because this app refers those
questions to a clinician. Tables are left out too, so a daily amount still comes from Health Canada.

`python -m evals.supplements.sources` asks 30 questions. They were written before the finished
database was searched. On the first run 28 were right, with embeddings and without. One miss was real: "My
baby swallowed my iron pills" was sent to a clinician, not treated as an emergency. The emergency check that
every agent shares now covers a child who has swallowed pills. The other miss was a wrong label in the
question list: the app said not to stop warfarin without a doctor, which was right. All 30 are right now,
but the questions are no longer fresh.

## Nutrition plans

`python -m src.supplements.plans --age 32 --sex woman --diet vegan`, **Build a nutrition plan** on the
tab, **A nutrition plan** in the shop, or `POST /api/supplements/plan`. Eight made-up people are in
[nutrition-plans.md](nutrition-plans.md).

1. Pregnancy, children, kidney or liver disease, cancer and eating disorders get no plan, only advice
   to see a clinician or dietitian.
2. Look up the daily amounts for the person's age and sex.
3. List what the book says people like this run short of, with its words and page.
4. Choose two sample days from the book's food tables, within the diet, the allergies and the adult
   limits. One has fish, for two days a week.
5. Suggest a supplement only if step 3 names the nutrient **and** the days give less than 75% of it. It
   must pass the finder's checks and the basket check. Food and supplement together must stay within
   the adult limit.
6. List what to ask a pharmacist or doctor. Iron and potassium are never suggested.

Limits to know: the tables list only some foods for each nutrient, so the shares are too low. Calories,
body weight and activity are not counted. No dietitian has reviewed the plans. One should before real
use.

To rebuild the database: `python -m src.supplements.nutrition_build book --pdf BOOK.pdf` (needs
`pdftotext`), then `vectors`.

## Basket check and other stores' prices

**Check products together** adds up each nutrient over several products, and looks for repeated
ingredients and clashes with a medicine. The voice agent and the simulated day use the same check.

**Find the same thing for less** compares items with the same ingredient and a similar amount. For
some items it also shows what other stores charged.

- `data/supplements/market.json` holds 20 prices for 13 items, found by web search on 2026-12-30.
  One was read on the store's page. The rest come from search result summaries, so they may be out
  of date, and the table says which is which.
- Prices that disagreed between two pages of the same store were left out.
- These prices never become ours. The publisher's review fails a draft that uses one.
- The file also has 10 "other ingredients" statements found on the web for items whose label record
  has none. They are marked unconfirmed and are not added to the label facts.

## Filling gaps without Amazon

```bash
pip install -e ".[updates]"
python -m src.supplements.details --work FOLDER [--pages export.jsonl]
```

| Fact | Filled | Still empty, and why |
|---|---|---|
| Form | 26 of 26 | None |
| Label warning | 3 of 33 | 27 Doctor's Best items: neither NIH nor the store prints one. 3 MegaFood items: not confirmed |
| Other ingredients | 0 of 14 | 11 list none on NIH's record or the store page. 3 not confirmed |
| Directions | 1 of 1, read from the label photo | None |
| Rating and number of reviews | 809 of 1,024 | The other stores show none for the item, or do not allow automated reading |
| California warning | 72 found | The rest show none on the store page. That does not prove none is needed |
| Amazon number (ASIN) | 0 of 1,024 | Only Amazon gives it. No store page lists one |

- NIH's record is never replaced. `filled` names the source of each added fact, and `not_stated`
  lists what neither source prints.
- A page fills a gap only if it shows the product's barcode, or its address names the same form.
- Ratings are from the maker's or seller's own site and cover all sizes of a product. They are not
  used to choose or rank products.
- Some California warnings name the flavors or sizes they cover, so read the whole sentence.
- This check found three stores' pages with a wrong barcode. Those items (SUP-0055, SUP-0351 and
  SUP-0746) were replaced by SUP-1001 to SUP-1003, and the build now looks for this. Eleven pack
  sizes were corrected, seven of them two-packs priced as one.

Of the pages, 283 were read with Firecrawl, where a script draws the page. The rest were read
directly.

## Latest FDA updates

```bash
pip install -e ".[updates]"
python -m src.supplements.updates --work FOLDER
```

On 2026-12-30 this read 58 supplement recalls (all that FDA's own search listed), 61 products in
which FDA found hidden drugs in the past year, and 4 news items. The result is in
`data/supplements/updates.json`, in FDA's words, with a link for each.

- A product that a recall may cover, by barcode or by brand and name, is not offered or sold. None
  of the 1,024 products matched.
- If someone asks about a product FDA has warned about, the finder gives FDA's link and offers
  nothing.
- The run stops if FDA's list is longer than what was read, so a partial list is never saved as a
  full one.
- Firecrawl works without a key, but its free limit ran out during the first run. Set
  `FIRECRAWL_API_KEY` in your environment for more. Until then, simple pages are read directly from
  FDA. Only fda.gov is read.
- It does not run by itself. Run it at least weekly before real use, then have a person look at any
  match.

## MCP data store

```bash
pip install -e ".[mcp]"
python -m src.supplements.label_store --work FOLDER   # once: builds a 194 MB file from NIH's download
python -m src.supplements.mcp_server --stdio          # or without --stdio, over HTTP
```

| Tool | Gives |
|---|---|
| `store_status` | What is stored, and how old it is |
| `search_supplements` | Labels by name, brand or ingredient |
| `get_supplement` | One label by barcode, with price and picture if it is in the inventory |
| `get_ingredient_guide` | NIH quotes on uses and risks |
| `match_supplements_to_need` | The finder |
| `ask_supplement_graph` | The evidence graph: an answer, its path, studies and held-back items |
| `ask_nutrition_textbook` | An answer from the textbook, with pages |
| `search_official_pages` | Quotes from NIH and Nutrition.gov, and the sites we only link to |
| `make_nutrition_plan` | A food-first plan for one adult |
| `check_together` | The basket check |
| `find_cheaper_match` | Items with the same ingredient for less |
| `get_fda_updates` | The newest FDA recalls, warnings and news |
| `get_amazon_listing` | Amazon's item number and rank, through its official seller service |

All tools are read-only. The label file is too large for Git, so each computer builds its own.

**On "legal for sale":** no public list says which supplements are legal to sell. The FDA does not
approve supplements before sale. The store holds labels that NIH lists as on the market, and marks
1,206 that name an ingredient with a published FDA concern. Searches leave those out. A mark is a reason to check, and no mark
is not proof that a product is legal. The newest label is from 2025-09-25.

`get_amazon_listing` has only been tested with stand-in replies. It needs an Amazon seller account.

## Known gaps

- The basket check adds one serving of each product. It can't count food or products not named. A plan
  does count the food in its own sample days.
- Study labels come from fixed rules and are sometimes wrong. Read the linked study.
- NIH's record gives no number for 40 nutrients on 25 products. They show as "amount not listed", and
  the daily limit check cannot see them.
- The guide covers 53 ingredients with an NIH use. The graph knows 128 more for interactions and
  studies, but does not recommend them.
- No pharmacist has reviewed the guide. One should before real use.
