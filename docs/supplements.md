# Supplements: inventory, finder and data store

Three parts share the same facts:

- **Inventory**: 1,000 supplements sold in the US, in `data/supplements/supplements.json`.
- **Finder**: matches a need to ingredients and products, with the source of every claim.
- **Data store**: an MCP server that lets other agents look up 121,959 supplement labels.

These items are separate from the HealthSpring catalog, and its allowance does not pay for them.
This is general information, not medical advice.

## Where the facts come from

| Fact | Source |
|---|---|
| Name, price, stock, picture, store page | The public product feeds of 15 US stores, read on 2026-12-30 |
| Ingredients, directions, warnings | NIH Dietary Supplement Label Database, matched by exact barcode |
| Uses and risks | 167 quotes from NIH pages (NCCIH and MedlinePlus), each checked word for word |
| Adult daily limits | Health Canada's copy of the National Academies table |

**What the list is not:**

- It is not a sales ranking, because no free ranking of US supplement sales was found. Store best
  sellers come first (401 items), then items chosen to cover more needs.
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
4. Products over an adult daily limit are never offered. That removes 95 items. For the rest, only
   products whose ingredients the guide covers can be offered: 361 in all.
5. A model may word the answer from the quotes. If its answer strays from them, the quotes are shown
   instead.

The meaning search and the wording use OpenAI and need `SUPPLEMENT_OPENAI_API_KEY` in `.env`. The
question goes to OpenAI after personal details are removed. Without a key, the finder uses word
matching and quotes only.

`python -m evals.supplements.run` asks 67 test questions. On 2026-12-30 it passed 29 of the 29 used
for tuning and 37 of the 38 kept for checking. The miss offered nothing. Half the answers came back
within 2.0 seconds, and 95% within 4.1.

The 98 stored vectors are searched with NumPy. A vector database would add a service to run and no
speed at this size.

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
| `get_amazon_listing` | Amazon's item number and rank, through its official seller service |

All tools are read-only. The label file is too large for Git, so each computer builds its own.

**On "legal for sale":** no public list says which supplements are legal to sell. The FDA does not
approve supplements before sale. The store holds labels that NIH lists as on the market, and marks
1,206 that name an ingredient with a published FDA concern. Searches leave those out. A mark is a reason to check, and no mark
is not proof that a product is legal. The newest label is from 2025-09-25.

`get_amazon_listing` has only been tested with stand-in replies. It needs an Amazon seller account.

## Known gaps

- Daily limits are checked for each serving, not for several products taken together.
- The guide covers 53 ingredients. Others are in the inventory but are not recommended.
- No pharmacist has reviewed the guide. One should before real use.
