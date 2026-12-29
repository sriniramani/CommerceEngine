"""The one tool every cloud agent gets."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from agents.contracts import CheckContext
from agents.runner import run_checks

INSTRUCTION = (Path(__file__).parents[1] / "prompts" / "orchestrator.md").read_text("utf-8")
NAME = "safeotc_orchestrator"


def run_safety_checks(context: dict[str, Any]) -> dict[str, Any]:
    """Run every allergy, ingredient, flying, coverage and California check on a cart.

    Args:
        context: Anonymous clinical flags, such as {"cart": {"1344": 1}, "allergies": ["aspirin"],
            "medications": [], "is_pilot": true, "age_group": "18_to_64"}. Names are refused.
    """
    try:
        return run_checks(CheckContext.model_validate(context)).model_dump()
    except ValidationError as e:
        fields = sorted({str(x["loc"][0]) for x in e.errors() if x["loc"]})
        return {"verdict": "BLOCK", "error": f"Invalid or unknown fields: {', '.join(fields)}"}


def model() -> str:
    """No default: use a model your own account has been approved for."""
    return os.environ["SAFEOTC_MODEL"]
