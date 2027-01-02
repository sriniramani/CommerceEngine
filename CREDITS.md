# Credits

CommerceEngine was built on starter code: a call center call analysis app that this project inherited. The call analysis code, its tests and samples, and the documents listed below are credited to that starter code. They are not original work of this project.

## Inherited from the starter code

"Extended" means that this project later changed the file. The starter code is still its origin.

| Area | Inherited, unchanged | Inherited, then extended here |
|---|---|---|
| Call analysis stages (`src/agents/`) | `intake.py`, `transcription.py`, `report.py` | `summarization.py`, `qa_scoring.py` |
| Workflow (`src/graph/`) | `state.py`, `edges.py` | `workflow.py` |
| Security (`src/security/`) | `audit.py`, `injection_detector.py`, `pii_redactor.py` | |
| Database (`src/database/`) | `connection.py` | `models.py` |
| Services (`src/services/`) | `history.py` | `pipeline.py`, `observability.py` |
| Screens (`src/ui/`) | `tabs/analyze.py`, `tabs/history.py`, `tabs/observability.py` | `app_builder.py` |
| Utilities (`src/utils/`) | `audio.py`, `config.py`, `formatters.py` | `llm_factory.py` |
| Entry point | | `app.py` |
| Unit tests (`tests/unit/`) | `test_audio.py`, `test_edges.py`, `test_formatters.py`, `test_history_service.py`, `test_injection_detector.py`, `test_intake.py`, `test_pii_redactor.py`, `test_qa_scoring.py`, `test_report.py`, `test_state.py`, `test_summarization.py`, `test_transcription.py`, `test_workflow_error.py` | |
| Other tests (`tests/`) | `conftest.py`, `security/test_pii_detection.py`, `security/test_prompt_injection.py`, `integration/test_database_persistence.py`, `integration/test_pipeline_end_to_end.py` | `integration/test_process_call.py` |
| Samples | `data/samples/` | |
| Documents and video | `docs/demo.mp4` | `CODE_OF_CONDUCT.md`, `docs/architecture.md`, `docs/getting-started.md`, `CONTRIBUTING.md`, `SECURITY.md`, `CHANGELOG.md` |
| Project setup | `.editorconfig`, `.pre-commit-config.yaml`, issue and pull request templates | `pyproject.toml`, `requirements.txt`, `Makefile`, `Dockerfile`, `.env.example`, `.gitignore`, `.github/workflows/ci.yml`, `LICENSE` |

The empty `__init__.py` files in these folders are inherited too. `README.md` replaced the starter code's own README.

## Added in this project

- SafeOTC: `safeotc/`, `frontend/`, `agents/`, `src/safety/`, `data/safety/`
- Catalog, sales assistant, creative studio and commerce publisher: `src/catalog/`, `src/sales/`, `src/studio/`, `src/publisher/`, `data/catalog/`, `mcp_server/`, and their services and screens
- Supplements, evidence graph, voice agent and simulated day: `src/supplements/`, `src/products.py`, `src/basket.py`, `src/voice/`, `src/simulation/`, `data/supplements/`, `data/voice/`, `prompts/`, `scripts/`
- Agent evaluation: `evals/`, `src/tracing.py`
- Deployment files: `deploy/`
- The other tests, documents and videos

## Outside sources

- [supplements-rag](https://github.com/LOsioChico/supplements-rag) (MIT): ideas for hybrid search and refusals in the evidence graph
- [iDISK 2.0](https://github.com/houyurain/iDISK2.0) (Apache-2.0; JMIR 2025;27:e67677): interactions and side effects
- [Human Nutrition: 2020 Edition](https://pressbooks.oer.hawaii.edu/humannutrition2/), University of Hawaiʻi at Mānoa Food Science and Human Nutrition Program, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/): facts, food tables and passages in `data/supplements/nutrition.sqlite`. Text was cut into passages and tables retyped. Pictures and references were left out.
- Health Canada, Dietary Reference Intakes: adult daily amounts and limits
- NIH Office of Dietary Supplements fact sheets and Nutrition.gov (USDA): passages in `data/supplements/sources.sqlite`. Neither agency endorses this project
- NIH fact pages, the NIH label database and PubMed: quotes, label facts and study references

License terms and copyright notices are in [LICENSE](LICENSE).
