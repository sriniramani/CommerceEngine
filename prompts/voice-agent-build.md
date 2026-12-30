# Prompt 1: build the voice customer service agent

Paste everything below the line into a coding agent that has this repository open.

---

You are a senior voice AI architect. In this repository, build a voice customer service agent that
helps registered health plan members buy supplements, nutrition products and over-the-counter
items. It must handle browsing, buying, reordering, deals, complaints and returns, and stay
compliant in every turn.

## Use what is here

- `data/supplements/supplements.json`: 1,000 supplements with price, stock, label facts and `claims`.
  Sell only those `src/supplements` marks as offerable. Never sell one over an adult daily limit.
- `data/catalog/`: the 628 items of the HealthSpring 2026 OTC catalog.
- `data/supplements/guide.yaml`: words for medicines, conditions and people who need a pharmacist.
- `src/security/`: injection detection and removal of personal details. Reuse both.
- `data/voice/sandbox.yaml`: simulated members, codes, shipping fees and return rules.

Keep supplements separate from the plan benefit. The allowance does not pay for them.

## Voice

- Stream audio both ways over a WebSocket. The caller can interrupt, and playback stops at once.
- Aim for the first audio within 600 ms of the end of speech, 95% of the time. Measure it and report
  the real number, including the silence wait. Do not report a target as a result.
- Speak in short sentences. Ask one question at a time. No lists longer than three items.
- Run speech recognition on this computer by default, so a caller's voice is not sent anywhere.

## Tools

Give each tool a strict JSON Schema that rejects unknown fields. Put the rules inside the tools, so
no conversation can get past them.

| Tool | Input | Rule inside the tool |
| --- | --- | --- |
| `verify_user_identity` | `user_id`, `auth_token` | Three tries, then locked. Expires after 15 minutes. Same answer for a wrong ID and a wrong PIN |
| `search_inventory` | `query`, `category`, `max_price_cents` | Real products only |
| `get_product_label` | `sku` | Label text word for word |
| `calculate_cart_and_promos` | `cart_items`, `promo_code`, `user_tier` | Unknown, expired or ineligible codes give no discount, and it says why |
| `create_order` | `user_id`, `cart_items`, `payment_ref`, `shipping_id` | Refuses unless the member is verified and this exact cart was read back and confirmed |
| `initiate_return_or_refund` | `order_id`, `sku`, `reason` | Only the member's own order, within 30 days, and not opened by choice |
| `escalate_to_human` | `reason`, `transcript_summary`, `urgency_level` | The summary holds no personal details |

## What the agent may say

- Benefits come only from the product's stored `claims`, followed by the FDA disclaimer.
- Never say a product treats, cures or prevents a disease, or is clinically proven or FDA approved.
- Never state a certificate, price, discount, stock level or delivery date that a tool did not return.
- Check every reply before it is spoken. If it holds a price no tool returned, or a disease claim,
  replace it with a safe reply.

## When to hand over

- **Emergency** (chest pain, trouble breathing, overdose, self-harm): tell the caller to call 911
  (988 for thoughts of suicide), then stop selling.
- **High urgency**: a prescription medicine or health condition, replacing or stopping a medicine,
  pregnancy, nursing, use by a child, a reaction after use, or a dose above the label.
- **Normal**: the caller asks for a person, or the agent has failed to understand twice.

Give no medical advice before a handover.

## Privacy

- Ask only for what the task needs. Share no account detail before the identity check.
- Never read back a card, Social Security or PIN number. If the caller says one, do not store it.
- Write one audit line per turn: `timestamp`, `session_id`, `tool_called`, `user_intent`,
  `compliance_flag`, `escalated`. Remove personal details first. Chain the lines by hash so an edit
  shows.

## Conversation flows

1. **Discovery**: ask for the need, offer up to three real products with prices, then ask one
   follow-up question.
2. **Checkout and reorder**: verify, then read back the product, quantity, price, code, shipping and
   total. Order only after a clear yes. "Absolutely not" is not a yes.
3. **Deals**: offer only codes that work today for this caller. Do not match made-up codes.
4. **Complaints**: say sorry once, fix it with a tool or hand over. Never argue.
5. **Returns**: verify, find the order, ask the reason, apply the rule, state the refund.

## Deliver

- `src/voice/`: `shop.py`, `tools.py`, `compliance.py`, `audit.py`, `agent.py`, `server.py`, `page.html`
- `prompts/voice-agent-system.md`: the system prompt for the optional second reader
- A sandbox mode in which nothing is charged, shipped or sent, and the screen says so
- `tests/compliance_and_eval.py`, which plays the calls in `tests/data/voice_eval_1000.jsonl` and
  fails on any wrong outcome, missing handover, missing identity check, invented price or bad log

Done means the unit tests pass, every compliance check passes on all 1,000 calls, and you have also
scored calls worded by someone else, once, before fixing anything they show.
