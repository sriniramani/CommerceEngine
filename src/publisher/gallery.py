"""Create the content for every item in the catalog, and one page to browse it.

    python -m src.publisher.gallery --output output/content-demo

Runs the commerce publisher in batches with simulated seller and market facts. Nothing is published,
and every draft is checked by the same review as a normal run. Open ``index.html`` when it is done.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from src.catalog.store import get_catalog
from src.publisher.brand import BrandProfile, load
from src.publisher.items import config
from src.publisher.pipeline import Trail, run
from src.safety.registry import Registry, get_registry

PAGE = Path(__file__).with_name("gallery.html")
CHANNELS = (
    "amazon", "walmart", "target_plus", "shopify", "google_merchant",
    "answer_engines", "ads", "creators", "acp_feed",
)  # fmt: skip


class Result(BaseModel):
    items: int
    problems: list[str]
    channels: dict[str, int]  # drafts written for each channel


def _entry(number: str, manifest: dict[str, Any], rows: dict[str, Any], market: Any) -> dict:
    """What the page shows for one item, taken from the finished files and nowhere else."""
    amazon = rows["amazon"]["draft"]
    listing = amazon["listing"]["attributes"]
    return {
        "id": number,
        "name": manifest["name"],
        "category": manifest["category"],
        "page": manifest["booklet_page"],
        "amazon": {
            "title": listing["item_name"][0]["value"],
            "bullets": [b["value"] for b in listing["bullet_point"]],
            "body": amazon["a_plus"]["body"],
        },
        "shop": {n: rows[n]["draft"] for n in ("walmart", "target_plus", "shopify")},
        "google": rows["google_merchant"]["draft"],
        "answers": rows["answer_engines"],
        "ads": rows["ads"],
        "creators": rows["creators"],
        "feed": rows["acp_feed"]["draft"],
        "missing": rows["amazon"]["missing"],
        "market": market,
    }


def build(
    folder: Path,
    registry: Registry,
    numbers: list[str] | None = None,
    progress: Callable[[int, int], None] = lambda done, total: None,
    profile: BrandProfile | None = None,
) -> Result:
    numbers = numbers or [p.item_number for p in registry.catalog.data.products]
    size, trail = config()["max_items"], Trail()
    merged: dict[str, list[dict[str, Any]]] = {name: [] for name in CHANNELS}
    images: list[dict[str, Any]] = []
    profile = profile or load()
    entries, problems = [], []
    for start in range(0, len(numbers), size):
        kit = run(
            numbers[start : start + size], registry, demo_data=True, profile=profile, log=trail
        )
        problems += kit.problems
        rows = {n: json.loads(kit.files[f"channels/{n}.json"])["items"] for n in CHANNELS}
        products = json.loads(kit.files["catalog_manifest.json"])["products"]
        for at, number in enumerate(kit.items):
            mine = {name: found[at] for name, found in rows.items()}
            entries.append(_entry(number, products[at], mine, kit.market[number]))
        for name in CHANNELS:
            merged[name] += rows[name]
        if profile:
            images += json.loads(kit.files["image_prompts.json"])["items"]
        # The page shows these in a frame, so their link back must leave the frame.
        home = 'href="../index.html"'
        pages = {
            p: t.replace(home, f'{home} target="_top"')
            for p, t in kit.files.items()
            if p.startswith("items/")
        }
        kit.model_copy(update={"files": pages}).save(folder)
        progress(len(entries), len(numbers))

    def write(path: str, text: str) -> None:
        target = folder / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", newline="\n")

    for name, found in merged.items():
        body = {"channel": name, "status": "DRAFT", "items": found}
        write(f"channels/{name}.json", json.dumps(body, indent=2, ensure_ascii=False) + "\n")
    if profile:
        body = {
            "status": "DRAFT",
            "template": profile.image_generation_template.model_dump(),
            "items": images,
        }
        write("image_prompts.json", json.dumps(body, indent=2, ensure_ascii=False) + "\n")
    write("decision_log.json", json.dumps(trail.events, indent=2) + "\n")
    facts = {"problems": len(problems), "channels": len(CHANNELS), "items": entries}
    data = json.dumps(facts, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    write("index.html", PAGE.read_text(encoding="utf-8").replace("__DATA__", data))
    return Result(
        items=len(entries), problems=problems, channels={n: len(f) for n, f in merged.items()}
    )


def main(argv: list[str] | None = None) -> int:
    cli = argparse.ArgumentParser(prog="python -m src.publisher.gallery", description=__doc__)
    cli.add_argument("--output", type=Path, default=Path("output/content-demo"))
    cli.add_argument("--items", help="item numbers, such as 1344,1004. Default: the whole catalog")
    cli.add_argument("--brand-profile", type=Path, help="JSON from src.publisher.brand")
    args = cli.parse_args(argv)
    try:
        profile = load(args.brand_profile)
    except (OSError, ValueError) as e:
        print(f"Stopped: {e}", file=sys.stderr)
        return 2
    chosen = [n.strip() for n in args.items.split(",") if n.strip()] if args.items else None
    began = time.perf_counter()
    result = build(
        args.output,
        get_registry(get_catalog()),
        chosen,
        lambda done, total: print(f"\r{done} of {total} items", end="", flush=True),
        profile,
    )
    print(f"\n{sum(result.channels.values())} channel drafts and {result.items} product pages in "
          f"{time.perf_counter() - began:.0f} seconds. Nothing was published.")  # fmt: skip
    print(f"Review: {len(result.problems)} problems found.", *result.problems, sep="\n  ")
    print(f"Open {(args.output / 'index.html').resolve()}")
    return 1 if result.problems else 0


if __name__ == "__main__":
    sys.exit(main())
