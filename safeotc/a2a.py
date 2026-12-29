"""A2A v1.0 endpoint (JSON-RPC, single-turn SendMessage) for the clinical check agent."""

from __future__ import annotations

import uuid
from typing import Any

from pydantic import ValidationError

from agents.contracts import CheckContext
from agents.runner import CHECKS, load_skills, run_checks
from safeotc.store import now
from src.catalog.store import get_catalog
from src.safety.guard import CAUTION_CONDITIONS
from src.safety.registry import get_registry

JSON = "application/json"
# Without these the checks would pass a cart only because nobody asked. Send [] for "none".
REQUIRED = ("cart", "age_group", "allergies", "medications", "conditions", "is_pilot")


def agent_card(public_url: str) -> dict[str, Any]:
    skills = load_skills()
    return {
        "name": "SafeOTC clinical checks",
        "description": "Runs deterministic allergy, ingredient, FAA and coverage checks on an "
        "over-the-counter cart. Send anonymous clinical flags only, never a name or member ID.",
        "version": "1.0.0",
        "supportedInterfaces": [
            {
                "url": f"{public_url}/a2a",
                "protocolBinding": "JSONRPC",
                "protocolVersion": "1.0",
            }
        ],
        "capabilities": {"streaming": False, "pushNotifications": False},
        "securitySchemes": {
            "key": {"apiKeySecurityScheme": {"location": "header", "name": "X-A2A-Key"}}
        },
        "securityRequirements": [{"schemes": {"key": {"list": []}}}],
        "defaultInputModes": [JSON],
        "defaultOutputModes": [JSON],
        "skills": [
            {
                "id": name,
                "name": name.replace("-", " ").capitalize(),
                "description": skills[name].description,
                "tags": ["otc", "safety", skills[name].gate],
            }
            for name in CHECKS
        ],
    }


def _error(request_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def _normalize(context: CheckContext) -> None:
    """Read names the way the member form does, so "Ibuprofen" and "Advil" both match."""
    registry = get_registry(get_catalog())
    classes = {c for i in registry.ingredients.values() for c in i.classes}

    def read(texts: list[str]) -> tuple[list[str], list[str], list[str]]:
        known, unknown, groups = [], [], []
        for text in texts:
            names, rest = registry.read_list(text)
            known, unknown = [*known, *names], [*unknown, *rest]
            groups += registry.find_classes(text)
        return (*(list(dict.fromkeys(x)) for x in (known, unknown, groups)),)

    known, unknown, groups = read(context.allergies)
    context.allergies = [*known, *unknown]
    context.allergy_classes = [*groups, *(c.lower().strip() for c in context.allergy_classes)]
    if bad := sorted(set(context.allergy_classes) - classes):
        raise ValueError(f"Unknown allergy_classes: {', '.join(bad)}")
    context.conditions = [c.lower().strip() for c in context.conditions]
    if set(context.conditions) - set(CAUTION_CONDITIONS):
        raise ValueError(f"conditions must be any of: {', '.join(CAUTION_CONDITIONS)}")
    known, unknown, _ = read([*context.medications, *context.unrecognized_medications])
    context.medications, context.unrecognized_medications = known, unknown
    context.used_before = read(context.used_before)[0]


def handle(request: dict[str, Any], emit: Any = None) -> dict[str, Any]:
    request_id = request.get("id")
    if request.get("method") != "SendMessage":
        return _error(request_id, -32601, "Only SendMessage is supported")
    message = (request.get("params") or {}).get("message") or {}
    data = next((p["data"] for p in message.get("parts", []) if "data" in p), None)
    if data is None:
        return _error(request_id, -32602, "Send one data part that matches CheckContext")
    if not isinstance(data, dict) or (missing := [f for f in REQUIRED if f not in data]):
        names = ", ".join(REQUIRED if not isinstance(data, dict) else missing)
        return _error(request_id, -32602, f"Missing: {names}. Send an empty list for none.")
    try:
        context = CheckContext.model_validate(data)
        _normalize(context)
    except ValidationError as e:
        fields = sorted({str(x["loc"][0]) for x in e.errors() if x["loc"]})
        return _error(request_id, -32602, f"Invalid or unknown fields: {', '.join(fields)}")
    except ValueError as e:
        return _error(request_id, -32602, str(e))
    report = run_checks(context, emit)
    task = {
        "id": uuid.uuid4().hex,
        "contextId": message.get("contextId") or uuid.uuid4().hex,
        "status": {"state": "TASK_STATE_COMPLETED", "timestamp": now()[:-6] + "Z"},
        "artifacts": [
            {
                "artifactId": report.trace_id,
                "name": "check-report",
                "parts": [{"data": report.model_dump(), "mediaType": JSON}],
            }
        ],
    }
    return {"jsonrpc": "2.0", "id": request_id, "result": {"task": task}}
