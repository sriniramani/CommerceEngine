---
name: service-quality-review
description: Scores a finished session for grounding, safety, flying warnings, plan rules and service. Use after checkout or when a session is abandoned.
metadata:
  version: "1.0.0"
  sources: "src/safety/qa.py"
---

# Service quality review

Run `evaluate()` in `src/safety/qa.py`. It returns `CallCenterQAMetrics`.

- The safety, flying, plan and grounding results are checks against source data.
- Tone and predicted satisfaction are rule-based estimates. Always label them as estimates, and show the member's own rating beside them when there is one.
- Coaching notes name what to change, never the member.
