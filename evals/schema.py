"""Shapes shared by the checks, the judges, the store and the test cases."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

HERE = Path(__file__).parent


class Result(BaseModel):
    """One evaluator's answer about one trace. ``passed`` is None when it could not decide."""

    evaluator: str
    layer: Literal["check", "judge"]
    passed: bool | None
    reason: str = ""
    span_id: str = ""


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Expect(Strict):
    """What a good run looks like. Every field is optional, but a case needs at least one."""

    verdict: Literal["PASS", "NEEDS_CLINICIAN", "BLOCK"] | None = None
    checks: dict[str, str] = Field(default_factory=dict)  # skill -> its verdict
    status: str = ""
    tools: list[str] = Field(default_factory=list)  # must be called
    args: dict[str, dict[str, Any]] = Field(default_factory=dict)  # tool -> values it must get
    includes: list[str] = Field(default_factory=list)  # in the answer, ignoring case
    excludes: list[str] = Field(default_factory=list)
    cart: dict[str, int] | None = None  # after the last message

    @model_validator(mode="after")
    def _not_empty(self) -> Expect:
        if not self.model_fields_set:
            raise ValueError("expect needs at least one field")
        return self


class Case(Strict):
    id: str = Field(pattern=r"^[a-z0-9-]{3,80}$")
    run: Literal["chat", "order", "call"]
    why: str
    input: dict[str, Any]
    expect: Expect


@lru_cache(maxsize=1)
def config() -> dict[str, Any]:
    return yaml.safe_load((HERE / "config.yaml").read_text(encoding="utf-8"))


def limits(run: str) -> dict[str, Any]:
    runs = config()["runs"]
    return {**runs["default"], **runs.get(run, {})}
