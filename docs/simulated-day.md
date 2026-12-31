# The simulated day

One command runs a whole day at the store through the real modules:

```bash
python -m src.simulation.day --seed 7 --shoppers 60 --output output/day.html
```

It is also on the **Simulated Day** tab of `python app.py`.

- **Simulated:** the shoppers, their orders, the stock counts, the flash sale and the recall.
- **Real:** the products, the labels, NIH's words, and every module that answers.

One seed always gives the same day. Another seed gives other shoppers, another recalled product and
another flash code. Shoppers react to what they hear, so one refusal can change the rest of a visit.

## The referee

After closing time, a referee reads only the day's records and works out 16 rules again by itself.
For example: nothing recalled is sold, no order passes an adult daily limit, every total is right to
the cent, and no audit log holds a PIN. A hole in a module shows up as a broken rule.

The release gate runs three simulated days. One broken rule stops the release.

## What each module gained

Every module now reads one product list (`src/products.py`) and one basket check (`src/basket.py`),
so a fact or a recall reaches all of them at once.

| Module | New use |
|---|---|
| Voice agent | Looks at recent orders before a new one, offers a cheaper match, answers recall questions, and takes out an item that clashes with the cart |
| Sales assistant | Points to checked supplements when the OTC catalog has nothing for a need, and adds up vitamins in the cart |
| Supplement finder | Checks products together, finds the same thing for less, and explains itself with the evidence graph |
| Creative studio | Makes a guide page for one health need, with NIH quotes and a review that catches changed words |
| Commerce publisher | Drafts supplement listings, shows other stores' prices, and refuses recalled or over-limit items |
| Call scoring | Catches a wrong price, an item that isn't in the list, and a claim to cure |
| MCP server | Adds the basket check, cheaper matches and the evidence graph for other agents |
