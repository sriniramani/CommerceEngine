# Architecture

> **Credit:** this document and the call center app it describes are part of the starter code inherited for this project. See [CREDITS.md](../CREDITS.md).
>
> This covers call analysis, the original call-center app. Where the newer parts are described:
>
> | Part | Document |
> |---|---|
> | SafeOTC shop and staff tools | [safeotc-architecture.md](safeotc-architecture.md) |
> | Sales assistant and creative studio | [healthspring.md](healthspring.md) |
> | Commerce publisher | [commerce-publisher.md](commerce-publisher.md) |
> | Supplement finder, evidence graph, basket check | [supplements.md](supplements.md) |
> | Voice agent | [voice-agent.md](voice-agent.md) |
> | Simulated day | [simulated-day.md](simulated-day.md) |
> | Agent evaluation | [evaluation.md](evaluation.md) |

This document covers the call analysis part of the staff app in depth. It maps each concept to its file, calls out trust boundaries and invariants, and provides additional diagrams for the data model and the LangGraph state machine.

The [README](../README.md#call-analysis) says **what** call analysis does. This document is about **how**, and **where** to find each piece.

## High-Level Component Diagram

```mermaid
flowchart LR
    user["User<br/>(browser)"]
    gradio["Gradio Server<br/>app.py"]
    pipeline["pipeline.process_call<br/>src/services/pipeline.py"]
    workflow["LangGraph Workflow<br/>src/graph/workflow.py"]
    db[("SQLite<br/>data/calls.db")]
    audit["AuditLogger<br/>src/security/audit.py"]
    llm["LLM Provider<br/>OpenAI / Gemini / Groq"]
    whisper["faster-whisper<br/>local model"]

    user -->|HTTP / WebSocket| gradio
    gradio -->|user click| pipeline
    pipeline -->|invoke| workflow
    workflow -->|transcribe| whisper
    workflow -->|summarize / score| llm
    workflow -->|persist| db
    workflow -->|log| audit
    audit --> db
    pipeline -->|format result| gradio
    gradio -->|HTTP| user
```

**Read this as:** the browser talks to the Gradio server, which calls a thin orchestration service, which invokes the LangGraph workflow. The workflow is the only thing that talks to external services (Whisper locally, the LLM remotely, the database). Every external call is wrapped in a typed Pydantic contract; nothing leaks raw audio bytes or raw transcript text past the security layer.

## What Lives Where

This table maps each concept to the file that implements it.

| Concept | File |
|---|---|
| **Entrypoint and bootstrap** | `app.py` |
| **Config (env vars to `Config`)** | `src/utils/config.py` |
| **LLM provider factory** | `src/utils/llm_factory.py` |
| **Audio format detection and validation** | `src/utils/audio.py` |
| **Display formatters (summary, QA, MM:SS)** | `src/utils/formatters.py` |
| **Pydantic state contracts** | `src/graph/state.py` |
| **LangGraph state machine** | `src/graph/workflow.py` |
| **Conditional routing** | `src/graph/edges.py` |
| **Intake agent** | `src/agents/intake.py` |
| **Transcription agent (faster-whisper + diarization + cache)** | `src/agents/transcription.py` |
| **Summarization agent** | `src/agents/summarization.py` |
| **QA scoring agent** | `src/agents/qa_scoring.py` |
| **Report compilation (JSON / PDF / DB)** | `src/agents/report.py` |
| **PII redaction (transcripts)** | `src/security/pii_redactor.py` |
| **Prompt-injection detection** | `src/security/injection_detector.py` |
| **Audit logging** | `src/security/audit.py` |
| **SQLAlchemy ORM models** | `src/database/models.py` |
| **Engine and session management** | `src/database/connection.py` |
| **Pipeline orchestration service** | `src/services/pipeline.py` |
| **History read service** | `src/services/history.py` |
| **Observability metrics service** | `src/services/observability.py` |
| **Gradio app assembly** | `src/ui/app_builder.py` |
| **Analyze Call tab** | `src/ui/tabs/analyze.py` |
| **All MP3 History tab** | `src/ui/tabs/history.py` |
| **Observability tab** | `src/ui/tabs/observability.py` |

## Pipeline Sequence

The full end-to-end sequence for a single call. The graph below is in execution order; the `error` and `supervisor` branches are noted inline.

```mermaid
sequenceDiagram
    autonumber
    participant U as User (Gradio)
    participant P as pipeline.process_call
    participant W as LangGraph Workflow
    participant I as intake_node
    participant T as transcription_node
    participant J as injection_check_node
    participant R as pii_redaction_node
    participant Q as summarize_and_qa_node
    participant Rep as report_node
    participant DB as SQLite
    participant L as LLM

    U->>P: upload audio + (caller_id, department)
    P->>P: validate file exists, read bytes
    P->>W: workflow.invoke({audio_input})
    W->>I: intake_step
    I->>I: validate format / size / duration
    Note over I: failure → error_step
    I-->>W: IntakeResult
    W->>T: transcribe_step
    T->>DB: SHA-256 cache lookup
    alt cache hit
        DB-->>T: cached TranscriptionResult
    else cache miss
        T->>T: faster-whisper (beam=1, VAD, int8)
        T->>T: heuristic diarization
        T->>DB: save to TranscriptionCache
    end
    T-->>W: TranscriptionResult
    W->>J: injection_check_step
    Note over J: match → error_step (flagged_for_review)
    J-->>W: ok / blocked
    W->>R: pii_redact_step
    R->>R: redact SSN / CC / email / phone
    R-->>W: redacted TranscriptionResult
    W->>Q: summarize_and_qa_step
    Q->>L: summarization prompt
    L-->>Q: SummaryResult (typed)
    Q->>L: QA scoring prompt + summary context
    L-->>Q: QAScoreResult (typed)
    Q->>Q: recompute overall_score from fixed weights
    Note over Q: critical compliance flag → supervisor_step
    Q-->>W: SummaryResult + QAScoreResult
    W->>Rep: report_step
    Rep->>Rep: compile CallReport
    Rep->>DB: persist CallRecord + audit row
    Rep-->>W: CallReport
    W-->>P: state with report
    P->>P: format transcript / summary / QA markdown
    P->>P: write PDF and JSON to /tmp
    P-->>U: PipelineResult (UI fields + download paths)
```

## LangGraph State Machine

```mermaid
stateDiagram-v2
    [*] --> intake_step
    intake_step --> transcribe_step : validation_passed
    intake_step --> error_step : invalid
    transcribe_step --> injection_check_step
    injection_check_step --> pii_redact_step : clean
    injection_check_step --> error_step : injection_detected
    pii_redact_step --> summarize_and_qa_step
    summarize_and_qa_step --> report_step : normal
    summarize_and_qa_step --> supervisor_step : critical compliance flag
    summarize_and_qa_step --> error_step : LLM failure (both attempts)
    report_step --> [*]
    supervisor_step --> [*]
    error_step --> [*]
```

State is a `TypedDict` defined at `src/graph/workflow.py`. The graph itself is assembled by `build_workflow` in the same file. Conditional edge functions live in `src/graph/edges.py`.

## Data Model

```mermaid
classDiagram
    class AudioInput {
      +bytes audio_data
      +str filename
      +str caller_id
      +str department
      +datetime timestamp
    }
    class IntakeResult {
      +UUID call_id
      +str audio_path
      +AudioProperties audio_properties
      +PIIScanResult pii_scan
      +bool validation_passed
      +str validation_error
    }
    class TranscriptionResult {
      +UUID call_id
      +str full_text
      +List~TranscriptionSegment~ segments
      +float overall_confidence
      +bool flagged_for_review
    }
    class SummaryResult {
      +str call_purpose
      +List~str~ key_discussion_points
      +List~ActionItem~ action_items
      +ResolutionStatus resolution_status
      +str sentiment_trajectory
      +List~Entity~ entities
    }
    class QAScoreResult {
      +QADimensionScore professionalism
      +QADimensionScore empathy
      +QADimensionScore problem_resolution
      +QADimensionScore compliance
      +QADimensionScore communication_clarity
      +float overall_score
      +List~ComplianceFlag~ compliance_flags
    }
    class CallReport {
      +UUID call_id
      +IntakeResult intake
      +TranscriptionResult transcription
      +SummaryResult summary
      +QAScoreResult qa_scores
      +datetime processed_at
      +str trace_id
      +str status
    }

    AudioInput --> IntakeResult
    IntakeResult --> TranscriptionResult
    TranscriptionResult --> SummaryResult
    TranscriptionResult --> QAScoreResult
    IntakeResult --> CallReport
    TranscriptionResult --> CallReport
    SummaryResult --> CallReport
    QAScoreResult --> CallReport
```

All contracts are defined in `src/graph/state.py`.

## Persistence Schema

Five SQLAlchemy tables, all defined in `src/database/models.py`.

```mermaid
erDiagram
    CallRecord {
        int id PK
        string call_id UK
        string status
        string audio_filename
        text transcript_text
        text summary_json
        text qa_scores_json
        text report_json
        datetime processed_at
        string trace_id
    }
    AuditLogEntry {
        int id PK
        string call_id
        string action
        string user
        datetime timestamp
        text details
    }
    TranscriptionCache {
        int id PK
        string audio_hash UK
        text transcription_json
        datetime created_at
    }
    SalesOrder {
        int id PK
        string session_id UK
        text items_json
        int total_cents
        datetime created_at
    }
    Campaign {
        int id PK
        string campaign_id UK
        string name
        string status
        text state_json
        string content_sha256
        string reviewer
        text review_note
        datetime reviewed_at
        string material_id
        datetime created_at
    }
```

- `CallRecord` is the source of truth for the History tab.
- `AuditLogEntry` is append-only by design; the only writer is `AuditLogger.log` in `src/security/audit.py`.
- `TranscriptionCache` is keyed by SHA-256 of the audio file and grows without bound. A TTL or row cap is recommended for long-running deployments.
- `SalesOrder` holds order lists finished in the Sales Assistant, and `Campaign` holds Creative Studio runs. Call analysis does not use them.

## Trust Boundaries

There are four:

1. **Audio bytes from the user.** Handled by `process_call` in `src/services/pipeline.py` and `run_intake` in `src/agents/intake.py`. The file is validated for format (magic bytes), size (50 MB max), and duration (60 minutes max) before reaching any expensive component.
2. **Whisper-produced transcript.** Even though Whisper is local, its output is still untrusted (the audio was untrusted, so the transcript is too). All subsequent code treats it as user input. Injection detection (`src/security/injection_detector.py`) runs first; PII redaction (`redact_pii` in `src/security/pii_redactor.py`) runs second; only then does the redacted text reach any LLM.
3. **LLM-produced JSON.** Structured output via `with_structured_output(SummaryResult)` in `src/agents/summarization.py` and `with_structured_output(QAScoreResult)` in `src/agents/qa_scoring.py` is parsed by Pydantic. Any drift from the schema raises a validation error which the retry loop in each file catches and retries.
4. **Database writes.** Every persistence call goes through `session_scope` in `src/database/connection.py`, which commits on success and rolls back on any exception.

## Invariants

These are the design assumptions the rest of the code relies on. Violating any of them is a defect.

- **`DIMENSION_WEIGHTS` sums to 1.0.** Declared in `src/agents/qa_scoring.py`. `_recompute_overall_score` uses it to recompute `overall_score`. If the weights drift, scores are silently wrong; consider an import-time assertion.
- **Injection check precedes redaction precedes LLM.** Enforced by the graph topology in `build_workflow`. Removing one of those nodes silently routes an unredacted transcript to the LLM.
- **`call_id` is a `uuid.UUID`.** Generated by `run_intake`. Every downstream model preserves it. Persistence converts to `str(report.call_id)` in `persist_report` because SQLite has no native UUID type.
- **Audio path lifetime.** `IntakeResult.audio_path` is a path to a temp file created by `run_intake`. It is consumed by transcription and then becomes eligible for cleanup. The pipeline appends it to `_temp_files` on every outcome, so old copies are removed.
- **`overall_score` is recomputed, not trusted from the LLM.** In `run_qa_scoring`, the LLM's emitted `overall_score` is overwritten with the weighted sum.

## Configuration Surface

Defined in `src/utils/config.py` and explained in [.env.example](../.env.example). The runtime reads only environment variables; there is no config file.

| Variable | Where it lands | Effect |
|---|---|---|
| `LLM_PROVIDER` | `Config.llm_provider` | Switch between OpenAI, Gemini, Groq. |
| `OPENAI_API_KEY` / `GOOGLE_API_KEY` / `GROQ_API_KEY` | Read at LLM-call time by `langchain-*` packages | Authentication to the chosen provider. |
| `WHISPER_MODEL_SIZE` | `_get_whisper_model` | Tiny / base / small / large-v3. |
| `CONFIDENCE_THRESHOLD` | `transcription_node` | Per-segment threshold for `low_confidence`. |
| `LOW_CONFIDENCE_HALT_RATIO` | `transcription_node` | Ratio above which the call is `flagged_for_review`. |
| `MAX_RETRIES_PER_NODE` | `summarize_and_qa_node` | Retry count for LLM calls. |
| `LLM_TIMEOUT_SECONDS` | LangChain LLM clients | Per-call timeout. |
| `DB_PATH` | `get_engine` | SQLite file location. |
| `DB_ENCRYPTION_KEY` | `get_engine` | SQLCipher key (only honored if SQLCipher is available). |
| `LANGCHAIN_TRACING_V2` | LangSmith decorators | Enable per-node tracing. |
| `LANGCHAIN_PROJECT` | LangSmith decorators | Project name in LangSmith. |
| `LANGCHAIN_API_KEY` | LangSmith client | LangSmith authentication. |
| `SPACE_ID` (HF) | `app.py` | Switches host binding from `127.0.0.1` to `0.0.0.0`. |

## Performance Profile

A 5-minute call on a CPU-only HuggingFace Space with `WHISPER_MODEL_SIZE=tiny`:

- Intake: under 100 ms.
- Transcription: 60-180 seconds (first time), under 100 ms (cache hit).
- Injection scan + PII redaction: under 100 ms combined.
- Summarization: 5-15 seconds (OpenAI), 5-10 seconds (Groq), 10-20 seconds (Gemini).
- QA scoring: 5-15 seconds.
- Report compile, PDF, persist, audit: under 1 second total.

The transcription cache shortcuts the longest stage when identical audio is uploaded again. A TTL or row cap on the cache is recommended for long-running deployments.

## Development Workflow

The `Makefile` exposes the canonical commands. The two you will use most:

```bash
make test        # 626 unit and security tests, 2 to 3 minutes
make lint        # ruff check and format check
```

For full guidance see `CONTRIBUTING.md` at the repo root.
