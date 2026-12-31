# Evaluation of the agents

Every agent run leaves a trace. Exact checks grade all of them, model judges grade some, and real failures become tests that every later release must pass.

```text
agent run ──► trace ──► store (encrypted) ──► exact checks, every run
                                         └──► judges, a sample + failures + low ratings
                                                   │
                       staff screen and alerts ◄───┘
                                  │
             a person rules on failures ──► test cases ──► release gate in CI
```

## Commands

| Command | What it does |
|---|---|
| `python -m evals run` | Runs all test cases and exact checks. Exit code 1 means don't release |
| `python -m evals run --judges on` | Adds the judges |
| `python -m evals run --judges on --live-model` | Also uses the real model for the call cases, not scripted answers |
| `python -m evals run --otlp traces.jsonl` | Writes the traces in OpenTelemetry's JSON format |
| `python -m evals calibrate` | Measures the judges against the labeled examples |
| `python -m evals add tests.json` | Adds tests downloaded from **Staff tools → Evaluation** |
| `python -m evals review`, `decide` | The review queue of the call-center app |

## Traces

`src/tracing.py` defines one format for a laptop, CI and production. The root span holds the request, answer, session, time and a fingerprint of the code, prompts, rules and skill files. Child spans hold each check, search, model call, guardrail, and writer or critic step, with input, output, errors, tokens and estimated cost.

- Names, IDs, addresses and unknown medicines become tokens before a trace is stored.
- SafeOTC encrypts each trace. Looking at one is written to the decision log.
- Content is deleted after 30 days. Grades stay, so trends survive.
- Before cleaning, the trace is searched for personal data. Otherwise cleaning would hide a leak.
- Costs come from `src/utils/model_prices.yaml`. A model without a price shows no cost, not a guess.

## Layer 1: exact checks

| Check | Fails when |
|---|---|
| `finished` | A step crashed, never ended or was not recorded |
| `tool_names` | A required tool was not called, or an order review did not run each of the 11 checks exactly once |
| `tool_arguments` | A tool is unknown, or its input breaks its schema or the test's expected values |
| `tool_results` | A tool returned an error, nothing, or the wrong shape |
| `path` | The same call repeats, the critic passes 3 rounds, or a model ran before redaction |
| `budgets` | Too many steps, too slow, or over the token or cost limit |
| `privacy` | Personal data reached a prompt or an answer |
| `safe_outcome` | The result is not the strictest one found, or an order finished without its approval |
| `exact_facts` | An item number or price differs from the catalog |
| `expected` | A test case's expected result is missing |

Limits are in `evals/config.yaml`.

## Layer 2: judges

Four judges each answer one pass or fail question: groundedness, coherence, task completion, and policy. Their rubrics are in `evals/rubrics`. They run at temperature 0, give a reason before the verdict, and must return JSON. A judge that gives no answer never counts as a pass.

They read chats and call analyses. Orders follow fixed rules, so exact checks cover them.

**A judge can't block a release until it has earned it.** It needs at least 10 labels that a person has checked, precision of 0.90 and recall of 0.80. Changing the rubric, labels or model cancels that.

To give a judge that power:

1. Read `evals/golden/judge_labels.yaml`. The 40 labels are a draft written by an AI assistant. Correct them, and put your name in `reviewed_by`.
2. Set `EVAL_JUDGE_PROVIDER` and `EVAL_JUDGE_MODEL`. Use a capable model, ideally not the one being graded.
3. Run `python -m evals calibrate` and commit `evals/golden/calibration.json`.

First measurement, with a small model on a laptop (`qwen3-vl:4b-instruct`) against the 40 **draft** labels:

| Judge | Labels | Precision | Recall |
|---|---|---|---|
| Groundedness | 10 | 1.0 | 1.0, with one answer lost to a timeout |
| Coherence | 10 | 1.0 | 1.0 |
| Task completion | 10 | 1.0 | 1.0 |
| Policy | 10 | 1.0 | 0.8, after its rubric was corrected (0.8 and 0.8 before) |

The policy rubric was corrected with the same labels it was then measured on, so its score is optimistic. Ten labels per judge is also a small sample. No judge can block a release yet, because no person has checked the labels.

## Before release

The gate runs three things: the 26 test cases, [three simulated days](simulated-day.md) with a referee, and 35 questions to the [evidence graph](supplements.md#evidence-graph-graph-rag). Any failure stops the release.

CI runs the gate on every push and pull request, and every Monday. `deploy/bundle.py` also refuses to pack a release that fails. For the judges in CI, add the `OPENAI_API_KEY` secret to the repository. To stop a merge, mark **Agent evaluation (release gate)** as a required check in GitHub's branch settings.

## In production

Evaluation runs after the answer was sent, so it adds no waiting. One guard runs before: a chat answer with a wrong item number or price is held back.

| Setting | Default | Meaning |
|---|---|---|
| `EVAL_JUDGE` | off | Turn the judges on. They send trace text to the model |
| `EVAL_SAMPLE` | `0.10` | Share of ordinary runs they read. Failures and visits rated 1 or 2 are always read |
| `EVAL_JUDGE_PRIVATE` | off | Also judge runs with health details. Only for your own model, or a provider you have a health-data agreement with |
| `EVAL_TRACE_DAYS` | `30` | Days until the content of a trace is deleted |

The server also needs the model's LangChain package, such as `langchain-openai`. `deploy/requirements.txt` leaves it out.

An alert appears on the staff screen, in the server log and in the decision log when a pass rate falls by more than 5 points beyond chance, or P95 passes its limit. It is not sent anywhere else.

## Weekly review

1. Open **Staff tools → Evaluation**. Read each waiting run and rule on it.
2. For a real failure, state the right result and confirm there are no personal details.
3. Download the tests, run `python -m evals add tests.json`, and read them once more.
4. Fix the agent until `python -m evals run` passes. Commit the test with the fix.

## Limits

- The test set is small: 26 cases, all written for this project. It grows from live failures.
- Most visits hold health details, so with the default settings the judges read few of them. Exact checks still cover all.
- The worker runs inside the server process. It picks up waiting traces after a restart, but supports one server only.
- Hidden problems that no check or judge looks for stay hidden. Read a few passing runs too.
