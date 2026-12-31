# Engineering series

Fourteen videos, 37 minutes in all, for software engineers and technical reviewers. Each takes one component and covers its high-level design, a module diagram, the agent patterns, a walk through the real code, the settings (with RAG parameters where they apply), the trade-offs, and what to improve. Most also compare it with commercial or open alternatives.

| # | Video | Length | What it covers |
|---|---|---|---|
| 1 | [CommerceEngine: system design](01-system-design.mp4) | 2:43 | Layers, packages, seven agent patterns, one trace format for every agent, the technology list |
| 2 | [Order safety checks](02-safety-checks.mp4) | 2:40 | Fan-out to 11 checks, skill files with a hash lock, how the strictest verdict wins |
| 3 | [The SafeOTC platform](03-safeotc-platform.mp4) | 2:34 | Sessions, clinician approval, a key for every private field, the hash-chained log |
| 4 | [Supplement finder: RAG](04-supplement-rag.mp4) | 3:07 | RAG: chunks, embedding model, thresholds and limits, the retrieval code, and a benchmark against GPT-4o |
| 5 | [Evidence graph: Graph RAG](05-graph-rag.mp4) | 3:06 | Graph RAG: node types, walking the graph, BM25 and vectors with rank fusion, compared with GraphRAG and LightRAG |
| 6 | [The sales assistant](06-sales-assistant.mp4) | 2:31 | Rules first and a model second, why health facts never reach a model, compared with Shopify’s agent tools |
| 7 | [The voice agent](07-voice-agent.mp4) | 2:54 | One spoken turn, the four gates in the order tool, the reply check, delay compared with voice platforms |
| 8 | [The creative studio](08-creative-studio.mp4) | 2:31 | Five roles on LangGraph, the writer and critic loop, what the auditor checks |
| 9 | [The commerce publisher](09-commerce-publisher.mp4) | 2:16 | Market, writer, zones and critic, and an approval code made from the exact drafts |
| 10 | [The growth suite](10-growth-suite.mp4) | 2:42 | Writer and judge models, rules nobody can overrule, scoring weights, compared with Semrush and Profound |
| 11 | [Tools for other agents: MCP and A2A](11-mcp-and-a2a.mp4) | 2:26 | 17 read-only MCP tools, the A2A endpoint, and why a missing answer is refused |
| 12 | [Call analysis](12-call-analysis.mp4) | 2:22 | The LangGraph flow, two guards before any model, scoring weights. Grew out of the inherited starter code |
| 13 | [Evaluation and the simulated day](13-evaluation.mp4) | 2:36 | Exact checks, judges that must earn trust, simulated days and the release gate |
| 14 | [Deployment, roadmap and benchmark](14-deployment-and-roadmap.mp4) | 2:58 | From commit to AWS, what has really been run, commercial tools compared, the 24-month roadmap and ten improvements |

Start with 1. For RAG, watch 4 and 5. For deployment, the benchmark and the roadmap, watch 14.

Orders, payments, approvals, members and competitor prices are simulated. Line numbers and settings match the code on December 31, 2026.

## Where the comparisons come from

**Our own benchmark** (videos 4 and 13) runs with `python -m evals.supplements.benchmark`. The full table and its limits are in [the supplement documentation](../../supplements.md#finder). We wrote the 38 questions and scored conflicts with our own rules, which favors our system.

**Facts about other products** were read on December 31, 2026. They are the publishers' own statements, and we have not tested those products.

| Claim | Source |
|---|---|
| Voice delay medians on phone calls | [Telnyx](https://telnyx.com/resources/voice-ai-agents-compared-latency), which is one of the vendors compared |
| Retell: about 600 ms | [Retell](https://www.retellai.com) |
| NatMed: over 1,400 monographs, interaction checker | [Duke Medical Center Library](https://mclibrary.duke.edu/node/4514) |
| Semrush and Profound prices and engines | [Semrush](https://www.semrush.com/blog/best-ai-visibility-tools), which sells one of them |
| Shopify catalog, cart and checkout tools | [Shopify developer documentation](https://shopify.dev/docs/agents) |
| Feedonomics: over 2,000 destinations | [Feedonomics](https://feedonomics.com) |
| Salsify: syndication network | [Salsify](https://www.salsify.com) |
| CallMiner and Observe.AI: 100% of interactions | [CallMiner](https://callminer.com/conversation-analytics/call-center-scorecard), [Observe.AI](https://www.observe.ai/platform/auto-qa) |
| LangSmith: tracing, judges, quality gates | [LangChain](https://www.langchain.com/resources/langsmith-vs-arize), which makes it |

Our voice delay was measured on one laptop with no phone network, so it can't be compared directly with the phone figures. How GraphRAG and LightRAG build a graph is described in [this AWS article](https://aws.amazon.com/blogs/opensource/unified-knowledge-graph-rag-on-aws-graphrag-and-lightrag-on-one-stack/).
