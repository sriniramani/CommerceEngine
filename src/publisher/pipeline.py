"""Turn catalog items into drafts for every sales channel, check them, and stop for a person.

    python -m src.publisher.pipeline --items 1344,1004 --output output

Five steps run in order: market facts, search content, sales copy, six channel zones, review.
Nothing is published. Only ``--live --approve-amazon-writes CODE --approved-by NAME`` can write to
Amazon, and only the exact drafts that CODE stands for.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from collections.abc import Callable
from io import BytesIO
from pathlib import Path
from typing import Any
from zipfile import ZIP_DEFLATED, ZipFile

from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from src import tracing
from src.catalog.store import get_catalog
from src.listings import page_copy
from src.publisher import amazon, audit, content, demo, supplements, zones
from src.publisher.brand import BrandProfile, load
from src.publisher.items import Item, MarketIntel, SellerInfo, UnknownItemError, config, load_items
from src.safety.registry import Registry, get_registry
from src.studio.renderer import IMAGE_DIR, relative_path

Log = Callable[..., None]
Writer = Callable[[Item, Any], content.Copy]


class Trail:
    """An event list in which each entry seals the one before it, so a later edit shows."""

    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    def __call__(self, actor: str, event: str, verdict: str = "", **detail: Any) -> None:
        body = {"actor": actor, "event": event, "verdict": verdict, "detail": detail}
        before = self.events[-1]["hash"] if self.events else "0" * 64
        self.events.append({**body, "prev_hash": before, "hash": _seal(before, body)})

    @staticmethod
    def intact(events: list[dict[str, Any]]) -> bool:
        before = "0" * 64
        for e in events:
            body = {k: e[k] for k in ("actor", "event", "verdict", "detail")}
            if e["prev_hash"] != before or e["hash"] != _seal(before, body):
                return False
            before = e["hash"]
        return True


def _seal(before: str, body: dict[str, Any]) -> str:
    return hashlib.sha256((before + json.dumps(body, sort_keys=True)).encode()).hexdigest()


class Kit(BaseModel):
    status: str  # HELD: waiting for a person. FAILED: the review found problems.
    items: list[str]
    files: dict[str, str] = Field(repr=False)
    problems: list[str]
    market: dict[str, Any]
    readiness: list[dict[str, Any]]
    listings: dict[str, dict[str, Any]]  # Amazon drafts with nothing missing
    approval_code: str

    def zip(self) -> bytes:
        out = BytesIO()
        with ZipFile(out, "w", ZIP_DEFLATED) as z:
            for path, text in self.files.items():
                z.writestr(path, text)
            for n in self.items:
                if relative_path(n):
                    z.write(IMAGE_DIR / f"{n}.jpg", relative_path(n))
        return out.getvalue()

    def save(self, folder: Path) -> None:
        for path, text in self.files.items():
            target = folder / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8", newline="\n")
        for n in self.items:
            if relative_path(n):
                target = folder / relative_path(n)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((IMAGE_DIR / f"{n}.jpg").read_bytes())


def _readiness(files: dict[str, str]) -> list[dict[str, Any]]:
    out = []
    for name in config()["channels"]:
        rows = json.loads(files[f"channels/{name}.json"])["items"]
        out.append(
            {
                "channel": name,
                "ready": sum(r["ready"] for r in rows),
                "items": len(rows),
                "missing": list(dict.fromkeys(m for r in rows for m in r["missing"])),
            }
        )
    return out


def run(
    numbers: list[str],
    registry: Registry,
    *,
    seller: dict[str, SellerInfo] | None = None,
    market: dict[str, MarketIntel] | None = None,
    site: str = "",
    brand: str = "",
    mock_barcodes: bool = False,
    demo_data: bool = False,
    profile: BrandProfile | None = None,
    api: amazon.Amazon | None = None,
    log: Log | None = None,
    write: Writer = content.write,
) -> Kit:
    log = log or Trail()
    profile = profile or load()
    brand = brand or (profile.brand_name if profile else None) or ""
    market = dict(market or {})
    if demo_data:
        found = {n: p for n in numbers if (p := registry.catalog.get(n))}
        seller = {n: demo.seller(p, (seller or {}).get(n) or SellerInfo())
                  for n, p in found.items()}  # fmt: skip
        market = {n: demo.market(p, seller[n].price_cents) for n, p in found.items()} | market
    if api:
        for number, info in (seller or {}).items():
            if number in numbers and info.asin:
                market[number] = api.intel(info.asin)
    items = load_items(numbers, registry, seller, market, mock_barcodes)
    with tracing.span("market_facts", "agent", {"items": numbers}) as step:
        step.output = report = zones.market_report(items)
    log(
        "agent:amazon-intel", "market_read",
        sources={n: r.get("source", "UNAVAILABLE") for n, r in report.items()},
        mock_values=[i.number for i in items if i.seller.mock],
    )  # fmt: skip
    with tracing.span("writer", "agent", {"items": numbers}):
        copies = {i.number: write(i, registry.catalog) for i in items}
    log(
        "agent:search-architect", "search_content_written",
        questions={n: len(c.answers) for n, c in copies.items()},
    )  # fmt: skip
    log(
        "agent:conversion-copy", "sales_copy_written",
        bullets={n: len(c.bullets) for n, c in copies.items()},
    )  # fmt: skip
    with tracing.span("channel_builder", "agent", {"items": numbers}) as step:
        files = zones.build(items, copies, registry.catalog, site, brand, profile)
        step.output = sorted(files)
    log(
        "agent:zone-orchestrator", "channels_drafted",
        sha256={p: hashlib.sha256(t.encode()).hexdigest() for p, t in files.items()},
    )  # fmt: skip
    with tracing.span("critic", "agent", {"files": len(files)}) as step:
        problems = audit.review(files, items, registry.catalog, brand)
        status = "FAILED" if problems else "HELD"
        step.output = {"status": status, "problems": problems}
    log("agent:compliance-audit", "kit_reviewed", status, problems=problems)
    if pages := {i.number: page for i in items if (page := page_copy(i.number))}:
        files["product_pages.json"] = json.dumps(pages, indent=2, ensure_ascii=False) + "\n"
    rows = json.loads(files["channels/amazon.json"])["items"]
    ready = {r["item"]: r["draft"]["listing"] for r in rows if r["ready"] and not problems}
    return Kit(
        status=status,
        items=[i.number for i in items],
        files=files,
        problems=problems,
        market=report,
        readiness=_readiness(files),
        listings=ready,
        approval_code=amazon.approval_code(ready) if ready else "",
    )


def publish_to_amazon(
    kit: Kit, api: amazon.Amazon, code: str, approver: str, log: Log
) -> dict[str, str]:
    """The only way anything leaves this program. Refusals are logged too."""
    try:
        if kit.status != "HELD":
            raise amazon.NotApprovedError("The review failed, so nothing can be sent.")
        sent = amazon.send(kit.listings, api, code, approver)
    except (amazon.NotApprovedError, amazon.AmazonError) as e:
        log("human:approver", "amazon_write", "REFUSED", approver=approver, reason=str(e))
        raise
    log("human:approver", "amazon_write", "SENT", approver=approver, code=code, result=sent)
    return sent


def _read(path: Path | None, model: type[BaseModel]) -> dict[str, Any]:
    if path is None:
        return {}
    if path.suffix.lower() != ".csv":
        return TypeAdapter(dict[str, model]).validate_json(path.read_bytes())
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = [{k: v for k, v in row.items() if v not in ("", None)} for row in csv.DictReader(f)]
    numbers = [r.pop("item_number", "") for r in rows]
    if len(set(numbers)) != len(numbers) or not all(numbers):
        raise UnknownItemError("Each CSV row needs its own item_number.")
    return {n: model.model_validate(r) for n, r in zip(numbers, rows, strict=True)}


def _supplements(asked: list[str], a: argparse.Namespace) -> int:
    """Items from the supplement inventory: their own drafts, never a benefit page."""
    try:
        if a.live or a.demo or not all(map(supplements.is_supplement, asked)):
            raise UnknownItemError(
                "Draft SUP- items on their own, without --live or --demo. Their facts are real."
            )
        kit = supplements.draft(asked, _read(a.input, SellerInfo))
    except (UnknownItemError, OSError, ValidationError) as e:
        print(f"Stopped: {e}", file=sys.stderr)
        return 2
    for path, text in kit["files"].items():
        (a.output / path).parent.mkdir(parents=True, exist_ok=True)
        (a.output / path).write_text(text, encoding="utf-8", newline="\n")
    print(f"{kit['status']}: {len(kit['files'])} files in {a.output}")
    for problem in kit["problems"]:
        print(f"  - {problem}")
    return 1 if kit["problems"] else 0


def main(argv: list[str] | None = None, api: amazon.Amazon | None = None) -> int:
    cli = argparse.ArgumentParser(prog="python -m src.publisher.pipeline", description=__doc__)
    cli.add_argument("--items", help="item numbers. Default: those in --input, or a sample")
    cli.add_argument("--input", type=Path, help="CSV or JSON with your seller facts")
    cli.add_argument("--brand", default="", help="the seller's name in feeds and creator briefs")
    cli.add_argument(
        "--brand-profile", type=Path, help="JSON from src.publisher.brand: name, colors and fonts"
    )
    cli.add_argument(
        "--mock-barcodes", action="store_true", help="fill missing barcodes with example numbers"
    )
    cli.add_argument("--market", type=Path, help="JSON with market facts, their source and date")
    cli.add_argument("--site", default="", help="address the pages will have, such as https://…")
    cli.add_argument("--output", type=Path, default=Path("output"))
    cli.add_argument("--live", action="store_true", help="read from Amazon with your login")
    cli.add_argument("--approve-amazon-writes", metavar="CODE", default="")
    cli.add_argument("--approved-by", metavar="NAME", default="")
    cli.add_argument(
        "--demo", action="store_true", help="simulate every missing fact, competitors included"
    )
    a = cli.parse_args(argv)
    if a.demo and a.live:
        cli.error("--demo can't be used with --live")
    if a.approve_amazon_writes and not a.live:
        cli.error("--approve-amazon-writes needs --live")
    if a.site and not a.site.startswith("https://"):
        cli.error("--site must start with https://")
    trail, sent, failure = Trail(), {}, ""
    asked = [n.strip() for n in (a.items or "").split(",") if n.strip()]
    if any(map(supplements.is_supplement, asked)):
        return _supplements(asked, a)
    try:
        if a.live and api is None:
            api = amazon.SellingPartnerApi()
        seller = _read(a.input, SellerInfo)
        asked = asked or [*seller] or config()["default_items"]
        kit = run(
            asked,
            get_registry(get_catalog()),
            seller=seller,
            market=_read(a.market, MarketIntel),
            site=a.site,
            brand=a.brand.strip(),
            profile=load(a.brand_profile),
            mock_barcodes=a.mock_barcodes,
            demo_data=a.demo,
            api=api if a.live else None,
            log=trail,
        )
    except (UnknownItemError, amazon.AmazonError, OSError, ValidationError) as e:
        print(f"Stopped: {e}", file=sys.stderr)
        return 2
    if a.approve_amazon_writes:
        try:
            sent = publish_to_amazon(kit, api, a.approve_amazon_writes, a.approved_by, trail)
        except (amazon.NotApprovedError, amazon.AmazonError) as e:
            failure = str(e)
    summary = {
        "status": kit.status,
        "problems": kit.problems,
        "market": kit.market,
        "channels": kit.readiness,
        "amazon": {
            "ready_items": list(kit.listings), "approval_code": kit.approval_code, "sent": sent,
            "refused": failure,
        },
        "audit_log": trail.events,
    }  # fmt: skip
    kit.files["amazon_mcp_orchestration.json"] = json.dumps(summary, indent=2) + "\n"
    kit.save(a.output)
    print(f"{kit.status}: {len(kit.files)} files in {a.output}")
    for problem in kit.problems:
        print(f"  - {problem}")
    for row in kit.readiness:
        need = f" Needs: {'; '.join(row['missing'])}." if row["missing"] else ""
        print(f"  {row['channel']}: {row['ready']} of {row['items']} ready.{need}")
    if kit.approval_code and not a.approve_amazon_writes:
        print(f"Amazon approval code for these drafts: {kit.approval_code}")
    for sku, result in sent.items():
        print(f"  Amazon, item {sku}: {result}")
    if failure:
        print(f"Not sent: {failure}", file=sys.stderr)
    return 1 if kit.problems or failure or any(v.startswith("FAILED") for v in sent.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
