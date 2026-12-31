# Component videos

Ten short videos, about 19 minutes in all, one for each part of CommerceEngine. Each has a British narrator and shows how the part works, real output from it, the design choices and the known limits.

| # | Video | Length | What it shows |
|---|---|---|---|
| 1 | [Safety checks](01-safety-checks.mp4) | 1:53 | Eleven independent checks, the hash-locked skill files, and a real order that is blocked for too much acetaminophen |
| 2 | [SafeOTC platform](02-safeotc-platform.mp4) | 2:00 | The React and FastAPI design, clinician approval tied to one exact order, a key for every private field, and a log that shows any edit |
| 3 | [Sales assistant](03-sales-assistant.mp4) | 1:38 | How fixed rules read a message, how allergies apply at once, and how item numbers and prices are checked before a reply is shown |
| 4 | [Creative studio](04-creative-studio.mp4) | 1:49 | A catalog edition made for one audience, the critic's review rounds, and a request it refuses because the facts are missing |
| 5 | [Commerce publisher](05-commerce-publisher.mp4) | 1:52 | Drafts for nine channels, structured data, brand guidelines read from a website, and the approval needed before sending |
| 6 | [Supplement finder](06-supplement-finder.mp4) | 2:15 | Retrieval over 1,000 products and NIH quotes, rules that hold items back, and the latest FDA recalls and warnings |
| 7 | [Tool servers](07-tool-servers.mp4) | 1:42 | Three MCP servers and the agent-to-agent endpoint, and what they answer when a fact is missing |
| 8 | [Voice agent](08-voice-agent.mp4) | 2:12 | One turn of a call, the rules inside the order tool, a full simulated order, and results on new wording |
| 9 | [Call analysis](09-call-analysis.mp4) | 1:42 | The LangGraph flow from recording to report, and the two guards that run before any language model. This part grew out of the inherited starter code |
| 10 | [Evaluation and release](10-evaluation-and-release.mp4) | 1:53 | Traces, exact checks, the release gate, the test suite, and how a release reaches AWS |

The videos use still images of real screens and real output, recorded in late December 2026. Members, orders, payments, approvals and hand-overs to a person are simulated, and so are competitor prices and barcodes. Video 10 was made before the live AWS site gained the supplement features. The voice agent and the staff app are still not on that site.

The evidence graph, the basket check and three more supplement tools were added after these were recorded. Videos 6 and 7 show the older set. The CommerceEngine demo below shows the new parts.

**For engineers:** the newer [engineering series](engineering/README.md) has fourteen videos on design, code, RAG settings, trade-offs, alternatives and the roadmap.

## Longer videos and earlier demos

| Video | Length | What it shows |
|---|---|---|
| [End-to-end demo](../end-to-end-demo.mp4) | 2:34 | Start here. Five SKUs and one made-up shopper go through every module, from stock list to checkout |
| [CommerceEngine demo](../commerce-engine-demo.mp4) | 7:47 | The problem, the software, the design, and every module working, with a close look at RAG and Graph RAG |
| [SafeOTC demo](../safeotc-demo.mp4) | 8:15 | The whole system: requirements, design, security, evaluation, deployment and roadmap |
| [Agentic AI deep dive](../agentic-ai-deep-dive.mp4) | 13:03 | Every agent, the design choices, trade-offs, weak spots and next steps |
| [Customer service agent](../customer-service-demo.mp4) | 1:54 | Real answers in the SafeOTC shop |
| [Content demo](../content-demo.mp4) | 1:47 | Drafts for all 628 catalog items |
