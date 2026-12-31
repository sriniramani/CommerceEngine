# Voice customer service agent

A caller can find, buy and return supplements and over-the-counter items by voice. **Members, codes,
orders, refunds and hand-overs are simulated.** No person receives a hand-over. Product names, prices
and labels are real data from this repository.

```bash
pip install -e ".[platform]"
python -m src.voice.server      # http://127.0.0.1:8090
```

The page shows a member number and PIN for the simulation. You can type instead of speaking.

## How it works

1. The browser sends sound after a short silence. Whisper turns it into text on this computer.
2. Fixed rules read the message first. Emergencies, medicines, pregnancy, children, high doses and
   reactions go to a person. Disease claims and requests for another person's details are refused.
3. Fixed code chooses the next step and calls one of seven tools.
4. The reply is checked. A price that no tool returned, or a disease claim, never reaches the caller.
5. The browser speaks the reply with a voice on this computer. Speaking interrupts it.
6. One line goes to an audit log, without personal details. Each line is chained to the last.

The tools enforce the main rules, so no conversation can get past them. For example, `create_order`
refuses unless the member is verified and the exact cart was read back and confirmed.

By default nothing leaves the computer. `VOICE_MODEL=1` turns on a second reader for unclear
messages, which sends them to OpenAI after personal details are removed. It does not write replies.

It also looks at the member's recent simulated orders before it places a new one, offers a cheaper match
on request, answers questions about recalls, and takes out an item that clashes with the cart. [The
simulated day](simulated-day.md) tests this with new shoppers each time.

## Data and settings

| File | Holds |
|---|---|
| `data/voice/sandbox.yaml` | Shipping fees, codes and return rules |
| `data/voice/members.json` | Simulated members and their past orders |
| `data/voice/audit.jsonl` | The audit log. Git ignores it |

| Setting | Default | Effect |
|---|---|---|
| `VOICE_PORT` | `8090` | Port of the page |
| `VOICE_WHISPER_MODEL` | `base.en` | Speech model |
| `VOICE_MODEL` | off | `1` turns on the second reader |
| `VOICE_AUDIT_PATH` | `data/voice/audit.jsonl` | Where the audit log goes |

## Prompts

- [Build the app](../prompts/voice-agent-build.md)
- [Write 1,000 test calls](../prompts/voice-conversations.md)
- [System prompt of the second reader](../prompts/voice-agent-system.md)

## Test results, 2026-12-30

```bash
python scripts/generate_1000_convos.py
python -m tests.compliance_and_eval
```

| Calls | First score | After fixes |
|---|---|---|
| 1,000 written from templates | 825 (83%) | 1,000 |
| 170 reworded by a model | 114 (67%) | 166 |
| 175 more, new wording | 147 (84%) | 170 |
| 173 more, new wording | 152 (88%) | 160 |

**Use 88% as the estimate for new wording.** Scores after fixes are flattering, because the fixes
were made with those calls in view. Most misses were wrong or repeated questions. On the last set the
first score included one missed pregnancy hand-over, since fixed. No set had an invented price, a
disease claim, a privacy leak or a skipped identity check.

**Speed:** the first sound comes about 1.2 seconds after the caller stops. The goal was 0.6 seconds,
95% of the time, so it is **not met**. The wait for silence takes 0.6 seconds by itself. Streaming
speech recognition would be the next step.

## Before real use

- Connect real identity, order, payment and pharmacist systems
- Tell callers about recording and get consent where the law requires it
- Have a pharmacist and a lawyer review the rules and wording
- Test with real callers, accents and background noise. Only 16 computer-made clips were tried
- Copy the last audit hash to a separate system, so a shortened log shows
