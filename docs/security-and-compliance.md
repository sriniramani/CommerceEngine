# Security and compliance

This is a demonstration. It is **not** certified for HIPAA, PCI DSS or any other standard, and must not hold real member data.

## Controls

| Risk | Control | Where |
|---|---|---|
| Someone reads the database | Each sealed field has its own AES-256-GCM key, wrapped by a cloud key service or, in development, a local key | `safeotc/crypto.py` |
| Personal data reaches a check, a model or the log | Checks accept a fixed list of anonymous flags. Names, IDs and unknown medicines become tokens | `agents/contracts.py`, `safeotc/store.py` |
| Traces of agent runs hold health details | The SafeOTC server encrypts each trace and deletes its content after 30 days. Opening one is logged. The model judges are off by default and skip runs with health details | `evals/store.py`, `safeotc/api.py` |
| An answer leaks personal data or gives a wrong price | A wrong price is held back before the shopper sees it. A leak is found just after, and goes to a person | `safeotc/service.py`, `evals/checks.py` |
| Someone edits the log | Rows are append-only, and each hash covers the row before it | `safeotc/store.py` |
| A cart changes after approval | Approval is tied to a hash of the cart and all clinical flags | `agents/runner.py` |
| The order changes after the member reviews it | Checkout needs the fingerprint of the reviewed order and price | `safeotc/service.py` |
| Two requests overwrite each other's answers | One request at a time changes a session | `safeotc/service.py` |
| A person clicks through a warning | The safest option is the default, and the choice is logged | `safeotc/service.py` |
| A skill file is tampered with | Hash lock. The app won't start | `agents/skills/skills.lock.json` |
| Stolen links | Signed links end after 15 minutes | `safeotc/objects.py` |
| Password guessing | scrypt hash, 10 tries a minute per address | `safeotc/login.py` |
| Script injection | Strict content policy, escaped templates, previews that can't run scripts | `safeotc/api.py` |
| A supplement conflicts with a medicine, or is recalled | Fixed rules hold it back before any answer is shown, using NIH, iDISK and FDA lists | `src/supplements/finder.py`, `src/basket.py` |
| Personal details in a supplement question reach OpenAI | They are removed first. Without a key, nothing is sent | `src/supplements/finder.py` |
| A caller talks the voice agent past a rule | The rules are inside the tools. An order needs a verified member and a confirmed cart | `src/voice/tools.py` |
| Voice audit log | No personal details, and each line is chained to the last | `src/voice/audit.py` |
| Another store's price is shown as ours | The publisher's review fails the draft | `src/publisher/supplements.py` |
| Card data | None is collected. Payment tokens are simulated | `safeotc/service.py` |

## Known limits

- The audit chain shows edits to existing rows. An attacker with full control of the server could rebuild the whole chain, or cut rows from the end. Copy the latest hash to a separate system to detect this.
- The one-change-at-a-time rule works inside one server process. Use a shared lock before running more than one.
- The site has one shared sign-in and shared staff keys. Use an identity provider for real staff.
- The AWS demo server keeps its encryption key on its own disk, not in KMS, and has no backups.
- No pharmacist has reviewed the supplement and interaction rules. A medicine or product the lists don't name is not checked.
- FDA recalls are read when someone runs the update. They do not refresh by themselves.
- The MCP servers have no login.
- The call center app stores its traces unencrypted, like its calls database.
- The rate limiter lives in memory and covers one server.
- A member's birth date is typed in, not verified.

## California

| Rule | What the platform does | Still needed |
|---|---|---|
| Proposition 65 (27 CCR 25602, 25603, 27001) | Prints the long-form warning in the item's own box in the shop and catalog, for aspirin, nicotine, fluticasone and phenazopyridine | A lawyer must decide where a warning is required, and where an FDA label replaces it. Inactive ingredients and contaminants aren't known. The list read was last changed January 1, 2025 |
| Dextromethorphan (Health & Safety Code 11110) | Refuses buyers under 18 and prints the age rule | The seller must check government ID |
| Health data in marketing | Studio works from group descriptions only | Privacy counsel must review CCPA, state medical privacy law and HIPAA |
| Advertising | Blocks superlatives, health claims and wrong prices | A person must review every page |

## Before real use

Clinical, legal and plan compliance reviews; an identity provider; a managed database with backups; a penetration test; a real payment provider; and confirmation of every ingredient marked "Worked out from the product".
