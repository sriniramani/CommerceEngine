# SafeOTC architecture

SafeOTC is a web platform that checks over-the-counter items before a member buys them, makes catalog pages from the same checked data, and answers questions about supplements. The staff app (`app.py`) is separate. [architecture.md](architecture.md) describes its call analysis.

## Main rule

**No language model decides anything.** Prices, ingredients, waiting times, limits and warnings come from files read out of the source PDFs. A model may only write a headline and an opening line, and the critic checks those. The platform runs with no model at all. With `SUPPLEMENT_OPENAI_API_KEY` set, the supplement finder can also search by meaning and word an answer from quotes. If the wording strays from the quotes, the quotes are shown.

## Parts

```mermaid
flowchart LR
  M[Member browser] -->|TLS 1.3| C[Caddy] --> API[safeotc/api.py]
  Staff[Staff browser] --> C
  Agent[Other agents] -->|A2A 1.0| C
  API --> O[Orchestrator<br/>safeotc/service.py]
  O --> R[Skill runner<br/>agents/runner.py]
  R --> S[11 checks<br/>agents/skills]
  S --> D[(Source data<br/>data/catalog, data/safety)]
  O --> A[Approval<br/>signed FHIR packet]
  O --> W[Creative studio<br/>writer, designer, critic]
  W --> D
  API --> G[Supplement finder, evidence graph<br/>and basket check<br/>src/supplements, src/basket.py]
  G --> SD[(1,000 supplements, 10,605 links<br/>data/supplements)]
  O --> DB[(SQLite<br/>encrypted fields, audit chain)]
  O -.->|trace, after the answer| E[Evaluator<br/>evals/]
  E --> Q[Staff review queue]
  MCP[MCP server<br/>5 read-only tools] --> D
```

## Agents and their limits

| Agent | Does | Cannot |
|---|---|---|
| Orchestrator | Asks six questions, runs checks, controls checkout | Skip a check, or send a name or ID to one |
| Check skills | Each answers one question from the data | See inputs its `SKILL.md` doesn't declare, or see another check's result |
| Approval | Sends a signed packet to an MD or AME | Override a BLOCK. Any change to the order cancels the approval |
| Studio strategist | Picks items from stated preferences | Use a member's records |
| Studio writer | Writes a headline and opening | Write a price, dose or safety claim |
| Studio critic | Compares the finished page with the source data | Pass a page after three failed rounds |
| Supplement finder and evidence graph | Finds supplements for a need, and shows the path and sources behind an answer | Offer an item that conflicts with a known medicine, allergy or recall, or put one in the plan cart |
| Quality | Scores each session by fixed rules | Change the session |
| Evaluator | Checks every trace and asks a person about failures. See [evaluation.md](evaluation.md) | Change an answer or an order |

## Decisions people make

The app works out the options, runs each through every check, lists the safest first and selects it. Nothing happens until a person confirms it or picks another. Each choice is logged, with whether it was the default.

| Decision | Who | Default |
|---|---|---|
| Which suggested products to add | Member | Safest match for each problem, ticked but not in the cart |
| What to do with a flagged item | Member | Swap to a safer item, or leave it out |
| Whether a flagged order may go ahead | MD or AME, in Staff tools | Decline |
| Whether a catalog may be used | Compliance, in Staff tools | Keep it on hold |

A blocked item never gets an "ask a clinician" option. "Safest" means the fewest warnings under the fixed order in `Service.risk`. It is not a clinical judgment.

## Design choices

- **Separate skills, all run every time.** The member sees every problem at once, and each check can be tested and reviewed alone.
- **A failure blocks.** A check that crashes stops checkout.
- **Skill files are pinned.** `skills.lock.json` holds a hash of each file. A changed file stops the app until someone reviews it and runs `python -m agents.runner --lock`.
- **Lookup instead of vector search.** The sources are small tables with exact item numbers, codes and pages. Exact lookup can be checked. Similarity search could return a near match, such as the wrong strength. Supplements are the exception: people describe a need in many ways, so the finder searches by words and meaning, then fixed rules decide what may be shown. See [supplements.md](supplements.md).
- **Images are drawn by code.** An image model can misspell a drug name or change a number.

## California catalog

`src/studio/editions.py` makes a catalog for a described group, such as "pilots over 50".

1. Leave out items that break a preference, and record why.
2. Rank the rest: no California warning first, then a printed formula, fewer active ingredients, lower price.
3. Offer alternatives: same ingredient, a truly different ingredient, or no medicine.
4. Print each item's ingredients, source, reasons, flying rule and California warning in its own box.
5. The critic reads the finished page and checks each box. After that, a person must still approve it.

The rules, their sources and their limits are in `data/safety/california.yaml`.

## Clouds

| | Status |
|---|---|
| AWS, one EC2 server (`deploy/aws/ec2-user-data.sh`) | Deployed and tested |
| AWS supplement search | Matches words only. The server holds no OpenAI key |
| Local Docker (`deploy/docker-compose.yml`) | Written, not run. No Docker on the build machine |
| Google Cloud Run, AWS AgentCore, Azure Container Apps | Scripts written, never run |
| `agents/runtimes` (ADK, Strands, Agent Framework) | Written, never run |

The database is SQLite on one server. Move `safeotc/store.py` to a managed database before running more than one copy.

Each AWS release starts a new server, so the web address changes and the database starts empty. The staff app, voice agent and simulated day are not on that server.

## Settings

| Variable | Default | Effect |
|---|---|---|
| `SAFEOTC_ENV` | `prod` | `dev` allows local keys and simulation |
| `SAFEOTC_SIMULATE` | off | `1` allows simulated clinicians and payments outside `dev` |
| `SAFEOTC_APP_SECRET` | unset | Signing secret, required outside `dev` |
| `SAFEOTC_ADMIN_KEY`, `SAFEOTC_REVIEWER_KEY`, `SAFEOTC_A2A_KEY` | unset | Keys for staff tools, clinicians and other agents |
| `SAFEOTC_LOGIN_USER`, `SAFEOTC_LOGIN_HASH` | unset | Turns on site sign-in. Make the hash with `python -m safeotc.login` |
| `SAFEOTC_KMS`, `SAFEOTC_KMS_KEY` | `local`, unset | Where the encryption key is kept |
| `SAFEOTC_DATA_DIR` | `data/safeotc` | Database and files |
| `SAFEOTC_OBJECTS` | `local` | Where finished files are stored |
| `SAFEOTC_PUBLIC_URL` | `http://127.0.0.1:8000` | Address used in links |
| `SAFEOTC_CORS_ORIGINS` | none | Other sites that may call the API |
| `SAFEOTC_RATE_PER_MINUTE` | `240` | Requests allowed per minute |
| `SAFEOTC_SIM_TAX_RATE` | none | Sales tax for the simulation. The booklet gives no rate |
| `SAFEOTC_FRONTEND` | `frontend/build` | Folder with the built screens |
| `HOST`, `PORT` | `127.0.0.1`, `8000` | Where the server listens |
| `MCP_HOST` | `127.0.0.1` | Where the catalog MCP server listens |
| `SAFEOTC_MODEL`, `AZURE_AI_PROJECT_ENDPOINT`, `AGENTCORE_RUNTIME_URL` | unset | Only for the cloud agent versions in `agents/runtimes`, which have never been run |
| `SUPPLEMENT_OPENAI_API_KEY` | unset | Lets the supplement search work by meaning |
