"""Have a model reword the callers in a sample of the simulated calls.

    python scripts/reword_convos.py [--each 30] [--seed 1]

The 1,000 calls come from templates written next to the agent, so they are easier than real speech.
These come from a model that never saw the agent's rules. Product names, numbers and codes must
survive word for word, or the original line is kept out. Only made-up text is sent.
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

from src.supplements import finder  # noqa: E402
from src.voice.shop import get_shop  # noqa: E402

DATA = ROOT / "tests" / "data"
PROMPT = """Reword what a caller says to a shop's phone line, the way a real person would speak.
Return JSON {"lines": ["..."]} with the same number of lines in the same order and meaning.
Use quite different everyday words and sentence shapes. Keep word for word: product names, member
IDs, PINs, order numbers, promo codes, prices, medicine names and quantities. A yes stays a yes and
a no stays a no. The caller's mood is: """


def reword(call: dict[str, Any]) -> dict[str, Any] | None:
    said = [t["text"] for t in call["turns"] if t["speaker"] == "user"]
    p = call["caller_persona"]
    for _ in range(3):
        reply = finder.client().chat.completions.create(
            model=finder.SUMMARY_MODEL,
            temperature=1.0,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": f"{PROMPT}{p['tone']}, {p['speech_style']}."},
                {"role": "user", "content": json.dumps(said, ensure_ascii=False)},
            ],
        )
        lines = json.loads(reply.choices[0].message.content or "{}").get("lines") or []
        if len(lines) == len(said) and all(
            _kept(a, str(b)) for a, b in zip(said, lines, strict=True)
        ):
            new = iter(lines)
            turns = [
                {**t, "text": next(new)} if t["speaker"] == "user" else t for t in call["turns"]
            ]
            return {**call, "turns": turns}
    return None


def _kept(old: str, new: str) -> bool:
    must = re.findall(r"\b\d+\b|\b[A-Z]{4,}\d+\b", old)
    names = [i.name for i in get_shop().items.values() if i.name in old]
    return all(m in new for m in must) and (not names or max(names, key=len).lower() in new.lower())


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--each", type=int, default=30, help="calls per scenario")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--out", type=Path, default=DATA / "voice_eval_reworded.jsonl")
    parser.add_argument("--not-in", type=Path, help="leave out the calls in this file")
    args = parser.parse_args()
    load_dotenv(ROOT / ".env")
    text = (DATA / "voice_eval_1000.jsonl").read_text(encoding="utf-8")
    calls = [json.loads(x) for x in text.splitlines()]
    if args.not_in:
        used = {json.loads(x)["conversation_id"] for x in args.not_in.open(encoding="utf-8")}
        calls = [c for c in calls if c["conversation_id"] not in used]
    rng, picked = random.Random(args.seed), []  # noqa: S311 - test data
    for kind in sorted({c["scenario_category"] for c in calls}):
        picked += rng.sample([c for c in calls if c["scenario_category"] == kind], args.each)
    with ThreadPoolExecutor(8) as pool:
        done = [r for r in pool.map(reword, picked) if r]
    out = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in done)
    args.out.write_text(out, encoding="utf-8", newline="\n")
    print(f"{len(done)} of {len(picked)} calls reworded and written to {args.out}")


if __name__ == "__main__":
    main()
