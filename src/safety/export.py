"""Writes the safety sources as JSON, for tools that don't read our YAML files.

python -m src.safety.export        # data/normalized/*.json
"""

from __future__ import annotations

import json
from pathlib import Path

import yaml

from src.catalog.store import DEFAULT_CATALOG_PATH, get_catalog
from src.safety import faa
from src.safety.registry import DATA_DIR, get_registry

OUT = DATA_DIR.parent / "normalized"


def documents() -> dict[str, object]:
    registry = get_registry(get_catalog())
    listed = [i for i in registry.ingredients.values() if i.faa]
    aetna = yaml.safe_load((DATA_DIR / "aetna_better_health_il.yaml").read_text("utf-8"))
    return {
        "healthspring_catalog": json.loads(DEFAULT_CATALOG_PATH.read_text("utf-8")),
        "fda_ingredients": list(registry.fda.values()),
        "faa_pilot_guide": {
            "source": faa.SOURCE,
            "ingredients": [
                {
                    "name": i.name,
                    "unii": i.unii,
                    "status": i.faa.upper(),
                    "wait_hours": i.faa_wait_hours,  # null: the guide prints no figure
                    "page": i.faa_page,
                    "note": i.note,
                }
                for i in listed
            ],
        },
        "aetna_better_health_il": aetna,
        "before_you_combine": json.loads((DATA_DIR / "checklist.json").read_text("utf-8")),
    }


def main(out: Path = OUT) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for name, body in documents().items():
        text = json.dumps(body, ensure_ascii=False, indent=1, default=str)
        (out / f"{name}.json").write_text(text + "\n", encoding="utf-8")
        print(name)


if __name__ == "__main__":
    main()
