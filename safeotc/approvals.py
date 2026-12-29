"""Builds the clinician approval packet: a FHIR R4 Bundle with no identity in it."""

from __future__ import annotations

from typing import Any

from agents.contracts import CheckContext, CheckReport
from src.catalog.store import Catalog
from src.safety.registry import Registry

AME_SKILLS = {"faa-fitness-to-fly"}
MD_SKILLS = {
    "intake-screening",
    "duplicate-ingredient-check",
    "nsaid-stacking-check",
    "healthspring-benefit-check",
    "aetna-limit-check",
}
UNII_SYSTEM = "http://fdasis.nlm.nih.gov"
NAMESPACE = "urn:safeotc"


def reasons(report: CheckReport) -> dict[str, list[str]]:
    """What each kind of clinician has to decide."""
    needs: dict[str, list[str]] = {}
    for run in report.runs:
        if run.result.verdict == "NEEDS_CLINICIAN":
            role = "AME" if run.skill in AME_SKILLS else "MD"
            needs.setdefault(role, []).extend(f.replace("**", "") for f in run.result.findings)
    return needs


def build_bundle(
    approval_id: str,
    patient_ref: str,
    context: CheckContext,
    report: CheckReport,
    catalog: Catalog,
    registry: Registry,
    created: str,
) -> dict[str, Any]:
    patient = {"reference": f"Patient/{patient_ref}"}

    def concept(name: str) -> dict[str, Any]:
        known = registry.ingredients.get(name)
        if known is None or known.unii is None:
            return {"text": name}
        return {
            "text": name,
            "coding": [{"system": UNII_SYSTEM, "code": known.unii, "display": name}],
        }

    resources: list[dict[str, Any]] = [
        {
            "resourceType": "Patient",
            "id": patient_ref,
            "extension": [
                {"url": f"{NAMESPACE}:age-group", "valueString": context.age_group},
                {"url": f"{NAMESPACE}:pregnant", "valueBoolean": context.pregnant},
                {"url": f"{NAMESPACE}:is-pilot", "valueBoolean": context.is_pilot},
            ],
        }
    ]
    for n, name in enumerate([*context.allergies, *context.allergy_classes], 1):
        resources.append(
            {
                "resourceType": "AllergyIntolerance",
                "id": f"allergy-{n}",
                "patient": patient,
                "code": concept(name),
            }
        )
    for n, name in enumerate([*context.medications, *context.unrecognized_medications], 1):
        resources.append(
            {
                "resourceType": "MedicationStatement",
                "id": f"current-{n}",
                "status": "active",
                "subject": patient,
                "medicationCodeableConcept": concept(name),
            }
        )
    for n, name in enumerate(context.conditions, 1):
        resources.append(
            {
                "resourceType": "Condition",
                "id": f"condition-{n}",
                "subject": patient,
                "code": {"text": name},
            }
        )
    requests = []
    for number, quantity in context.cart.items():
        product = catalog.get(number)
        if product is None:
            continue
        requests.append({"reference": f"MedicationRequest/item-{number}"})
        resources.append(
            {
                "resourceType": "MedicationRequest",
                "id": f"item-{number}",
                "status": "draft",
                "intent": "proposal",
                "subject": patient,
                "authoredOn": created,
                "medicationCodeableConcept": {
                    "coding": [
                        {
                            "system": f"{NAMESPACE}:healthspring-otc-2026",
                            "code": number,
                            "display": product.label,
                        }
                    ],
                    "text": f"{product.label} ({registry.contents(number).text})",
                },
                "dispenseRequest": {"quantity": {"value": quantity, "unit": "package"}},
            }
        )
    tasks = [
        {
            "resourceType": "Task",
            "id": f"review-{role.lower()}",
            "status": "requested",
            "intent": "proposal",
            "priority": "routine",
            "description": f"{role} review of an over-the-counter order",
            "for": patient,
            "authoredOn": created,
            "reasonCode": {"text": "; ".join(why)},
            "input": [{"type": {"text": "Request"}, "valueReference": r} for r in requests],
        }
        for role, why in reasons(report).items()
    ]
    return {
        "resourceType": "Bundle",
        "id": approval_id,
        "type": "collection",
        "timestamp": created,
        "identifier": {"system": f"{NAMESPACE}:cart-sha256", "value": report.cart_sha256},
        "entry": [
            {"fullUrl": f"{NAMESPACE}:{r['resourceType']}:{r['id']}", "resource": r}
            for r in [*tasks, *resources]
        ],
    }
