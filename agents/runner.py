"""Loads the skill files and runs each check with least privilege and a full trace.

- A skill sees only the inputs its SKILL.md declares.
- A skill can only call code on the allow list in ``agents/checks/skills.py``.
- ``skills.lock.json`` pins the hash of every SKILL.md. A changed file will not load until someone
  reviews it and runs ``python -m agents.runner --lock``.
- A check that crashes counts as a block, never as a pass.
"""

from __future__ import annotations

import hashlib
import json
import logging
import sys
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from agents.checks.skills import ENTRYPOINTS
from agents.contracts import CheckContext, CheckReport, SkillResult, SkillRun
from src import tracing

logger = logging.getLogger(__name__)
SKILLS_DIR = Path(__file__).with_name("skills")
LOCK = SKILLS_DIR / "skills.lock.json"

# Order for display only. No check depends on another.
CHECKS = (
    "intake-screening",
    "ingredient-normalization",
    "allergy-check",
    "duplicate-ingredient-check",
    "nsaid-stacking-check",
    "acetaminophen-limit-check",
    "faa-fitness-to-fly",
    "healthspring-benefit-check",
    "aetna-limit-check",
    "california-rules-check",
    "price-grounding-check",
)
Emit = Callable[..., Any]


class SkillIntegrityError(RuntimeError):
    """A SKILL.md differs from the reviewed version."""


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    version: str
    entrypoint: str | None
    inputs: tuple[str, ...]
    sources: str
    gate: str
    sha256: str
    instructions: str


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def digest(value: Any) -> str:
    return _sha(json.dumps(value, sort_keys=True, default=str))


def _read(path: Path) -> Skill:
    text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    _, front, body = text.split("---\n", 2)
    head = yaml.safe_load(front)
    meta = head["metadata"]
    if head["name"] != path.parent.name:
        raise ValueError(f"{path}: name must match the folder")
    unknown = set(meta.get("inputs", [])) - set(CheckContext.model_fields)
    if unknown:
        raise ValueError(f"{path}: unknown inputs {sorted(unknown)}")
    return Skill(
        name=head["name"],
        description=head["description"],
        version=meta["version"],
        entrypoint=meta.get("entrypoint"),
        inputs=tuple(meta.get("inputs", ())),
        sources=meta["sources"],
        gate=meta.get("gate", "advise"),
        sha256=_sha(text),
        instructions=body.strip(),
    )


@lru_cache(maxsize=4)
def load_skills(folder: Path = SKILLS_DIR) -> dict[str, Skill]:
    skills = {s.name: s for s in map(_read, sorted(folder.glob("*/SKILL.md")))}
    locked = json.loads((folder / LOCK.name).read_text(encoding="utf-8"))
    changed = sorted(
        n for n in skills.keys() | locked.keys()
        if n not in skills or skills[n].sha256 != locked.get(n)
    )  # fmt: skip
    if changed:
        raise SkillIntegrityError(
            f"Skill files changed since review: {', '.join(changed)}. Review them, then run "
            "python -m agents.runner --lock"
        )
    return skills


def run_skill(name: str, context: CheckContext, emit: Emit | None = None) -> SkillRun:
    skill = load_skills()[name]
    if skill.entrypoint is None:
        raise ValueError(f"{name} is guidance for a writer or reviewer, not a runnable check")
    given = context.model_dump(include=set(skill.inputs))
    started = time.perf_counter()
    with tracing.span(name, "tool", given, version=skill.version, gate=skill.gate) as step:
        try:
            result = ENTRYPOINTS[skill.entrypoint](**given)
        except Exception as e:
            logger.exception(f"Skill {name} failed")
            result = SkillResult(
                verdict="ERROR", findings=[f"The {name} could not run, so checkout is blocked."],
                data={"error": type(e).__name__},
            )  # fmt: skip
        step.output = result
    run = SkillRun(
        skill=name,
        version=skill.version,
        skill_sha256=skill.sha256,
        sources=skill.sources,
        gate=skill.gate,
        inputs_used=list(skill.inputs),
        input_sha256=digest(given),
        duration_ms=round((time.perf_counter() - started) * 1000, 2),
        result=result,
    )
    if emit:
        emit(
            actor=f"skill:{name}",
            event="skill_run",
            verdict=result.verdict,
            detail={
                **run.model_dump(exclude={"result", "skill"}),
                "findings": result.findings,
                "advice": result.advice,
                "items": result.items,
            },
        )
    return run


def run_checks(
    context: CheckContext, emit: Emit | None = None, trace_id: str | None = None
) -> CheckReport:
    """Run every check, even after one fails, so the member sees everything at once."""
    with tracing.span("check_order", "agent", context) as step:
        runs = [run_skill(name, context, emit) for name in CHECKS]
        verdicts = {r.result.verdict for r in runs}
        overall = (
            "BLOCK"
            if verdicts & {"BLOCK", "ERROR"}
            else "NEEDS_CLINICIAN"
            if "NEEDS_CLINICIAN" in verdicts
            else "PASS"
        )
        step.output = {"verdict": overall}
    # Hash everything a clinician's decision relies on, so any change makes it invalid.
    basis = context.model_dump(exclude={"shown_text", "allowance_cents"})
    return CheckReport(
        trace_id=trace_id or uuid.uuid4().hex,
        cart_sha256=digest(basis),
        verdict=overall,
        runs=runs,
    )


def write_lock(folder: Path = SKILLS_DIR) -> None:
    skills = [_read(p) for p in sorted(folder.glob("*/SKILL.md"))]
    lock = json.dumps({s.name: s.sha256 for s in skills}, indent=2)
    (folder / LOCK.name).write_text(lock + "\n", encoding="utf-8")
    print(f"Locked {len(skills)} skills")


if __name__ == "__main__":
    if "--lock" in sys.argv:
        write_lock()
    else:
        for s in load_skills().values():
            print(f"{s.name} {s.version} {s.sha256[:12]} {s.description}")
