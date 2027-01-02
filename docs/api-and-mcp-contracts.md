# API, agent and MCP contracts

## HTTP API

Send `Authorization: Bearer <token>` from `POST /api/session` unless noted. Errors are `{"detail": "message for the user"}`.

| Method and path | Purpose |
|---|---|
| `GET /api/about` | Consent version, skills and sources. No session needed |
| `POST /api/session` | Accept the privacy notice, get a token |
| `PUT /api/session/intake` | Save answers, run intake screening |
| `GET /api/ingredients?q=` | Ingredient search with FDA codes |
| `GET /api/recommendations?q=` | Products with allergy, flying, plan and California results |
| `GET /api/session/starter` | The safest match for each problem. Adds nothing to the cart |
| `PUT /api/session/cart` | Replace the cart, run every check, get `options` with the safest first |
| `POST /api/session/choice` | A person's choice: `swap`, `remove` or `clinician` |
| `POST`, `GET /api/session/approval` | Ask for or read an approval |
| `POST /api/payment-token/{flex or card}` | Simulated payment token |
| `POST /api/session/checkout` | Needs `COMPLETE TRANSACTION`, and `reviewed` from the last check. 409 if the order changed since |
| `POST /api/supplements/find` | `question`, `about_me`. Supplements for a need, checked against the medicines, conditions and allergies already given |
| `POST /api/supplements/graph` | The same fields. Walks the evidence graph and returns the answer, its path, held-back ingredients, studies and products |
| `POST /api/supplements/nutrition` | The same fields. Answers a food or nutrient question from the textbook, with quotes and pages. This and the graph also return `official` (quotes from NIH and Nutrition.gov) and `further` (pages to read) |
| `POST /api/supplements/plan` | Age, sex, diet, goals, `about_me`, `monthly_budget`. Returns a nutrition plan, or a referral to a clinician |
| `POST /api/supplements/together` | `skus` (1 to 20), `about_me`. Checks products together with the cart, medicines and allergies. No shop screen uses it yet |
| `POST /api/session/chat`, `/api/session/feedback` | Question, rating |
| `GET /api/session/trace` | Every decision, and exactly what the checks were given |
| `GET /api/review`, `POST /api/review/{id}` | Clinicians. `X-Reviewer-Key` |
| `POST /api/simulate/clinician` | Stands in for a clinician. 404 unless simulation is on |
| `GET /api/studio`, `POST /api/studio/editions` | Creative studio. `X-Admin-Key` |
| `POST /api/studio/kits` | Draft up to 20 items for every sales channel. `X-Admin-Key` |
| `POST /api/studio/editions/{id}/decision` | Release a held catalog or kit, or send it back. Only a release returns `file`, a signed link |
| `GET /files/{name}` | A finished file. Needs a signed link, which ends after 15 minutes |
| `GET /api/admin/dashboard`, `/api/admin/events` | Quality and log. `X-Admin-Key` |
| `GET /api/admin/evaluation` | Pass rates and runs waiting for a person. `X-Admin-Key` |
| `GET`, `POST /api/admin/evaluation/{trace_id}` | Open one run (logged), or rule on it. `X-Admin-Key` |
| `GET /api/admin/evaluation/tests` | Failures a person confirmed, as test cases. `X-Admin-Key` |
| `GET /healthz` | Says the server is up. No session needed |

Studio request:

```json
{"name": "Pilots over 50", "needs": ["pain", "cuts"], "avoid": ["aspirin"], "non_drowsy": true, "pilots": true, "max_price": 12}
```

An `avoid` word the sources can't check, such as "gluten", returns 400. It is never ignored.

## A2A 1.0

The card is at `/.well-known/agent-card.json`. Send `SendMessage` to `/a2a` with `X-A2A-Key` and one data part matching `CheckContext` in `agents/contracts.py`. `cart`, `age_group`, `allergies`, `medications`, `conditions` and `is_pilot` are required, so a missing answer can't look like a clean result. The reply is a completed task holding a `CheckReport`. Unknown fields, such as a name, are refused.

## MCP

```bash
pip install -e ".[mcp]"
python -m mcp_server.mcp_otc_server            # http://127.0.0.1:8080/mcp
python -m mcp_server.mcp_otc_server --stdio
```

| Tool | Input |
|---|---|
| `search_otc_catalog` | `category_or_symptom`, `max_price` |
| `lookup_active_ingredient` | `ingredient_name` |
| `check_faa_pilot_status` | `active_ingredient`, `is_first_time` |
| `verify_insurance_limits` | `item_number`, `quantity`, `plan_id` |
| `calculate_cart_total` | `items`, `flex_balance_usd` |

All are read-only. The server has no login, so keep it on a private network or behind your cloud's authentication.

A second read-only server, `python -m src.supplements.mcp_server`, holds supplement labels, the evidence graph, the nutrition textbook, official pages, plans and the basket check. Its thirteen tools are listed in [Supplements](supplements.md#mcp-data-store). `python -m src.publisher.mcp_server` reads competitor facts and drafts listings. It has no tool that publishes.

## Voice agent

`python -m src.voice.server` listens on `http://127.0.0.1:8090`. It is a simulation and has no login.

| Path | Purpose |
|---|---|
| `GET /` | The page with the microphone button |
| `GET /tools` | The seven tools as JSON Schema |
| `GET /healthz` | Says the server is up and whether the audit log is intact |
| `WS /call` | One call: send WAV sound or `{"text": "..."}`, get sentences to speak. Only the same site may connect |
