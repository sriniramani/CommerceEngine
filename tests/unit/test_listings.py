"""The step between the catalog and the sales channels: reading labels, and approved pages."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from src import listings
from src.publisher import supplements
from src.supplements.finder import NOTICE

SKU = "SUP-0127"


@pytest.mark.parametrize(
    ("text", "serving", "warnings", "expected"),
    [
        ("Take 1 capsule daily with a meal.", "1 Capsule", "", (1, 1, 1)),
        ("Take two capsules one to three times daily", "2 Capsules", "", (1, 3, 3)),
        (
            "take 2-4 capsules per day.",
            "2 Capsules",
            "Do not exceed 6 capsules per day.",
            (1, 2, 3),
        ),
        ("Take 1 tablet twice daily", "1 Tablet", "", (2, 2, 2)),
        ("take 1 serving per day", "2 Capsules", "Do not exceed 4 capsules per day.", (1, 1, 2)),
        ("Take 4 capsules daily. Do not exceed 2 capsules per day.", "2 Capsules", "", None),
        ("Take 1 scoop 4 times daily. Loading phase: 5 days.", "5 Grams [1 scoop]", "", None),
        ("Take 1 capsule daily. Children: take 1 capsule.", "1 Capsule", "", None),
        ("Take 1 capsule daily or 2 capsules at night", "1 Capsule", "", None),
        ("Take 1 scoop per day. Do not exceed 20 grams.", "12 Grams [1 scoop]", "", None),
        ("Take 1 capsule with water.", "1 Capsule", "", None),
        ("Use as directed.", "1 Capsule", "", None),
        ("", "", "", None),
    ],
)
def test_directions_are_read_only_when_clear(text, serving, warnings, expected):
    found = listings.directions(text, serving, warnings)
    assert (tuple(found.values()) if found else None) == expected


def test_the_exported_catalog_is_current(tmp_path: Path):
    listings.export(tmp_path / "catalog.json")
    assert (tmp_path / "catalog.json").read_bytes() == listings.CATALOG.read_bytes(), (
        "Run: python -m src.listings"
    )


def _page(folder: Path, claim: str = "Calcium: “It helps bones.”") -> None:
    page = {
        "hero": {
            "headline": "Calcium", "subheadline": "100 softgels.",
            "keyBenefits": [{"text": claim, "sourceId": "nih-1"}],
        },
        "faq": [
            {"question": "How long does it last?", "answer": "About 100 days."},
            {"question": "What does it cost?", "answer": "$17.19."},
        ],
        "sources": [{"id": "nih-1", "url": "https://medlineplus.gov/x"}],
    }  # fmt: skip
    at = folder / SKU
    at.mkdir()
    data, html = json.dumps({"page": page}).encode(), b"<h1>Calcium</h1>"
    (at / "product.json").write_bytes(data)
    (at / "index.html").write_bytes(html)
    seal = hashlib.sha256(data + html).hexdigest()
    review = {"status": "approved", "reviewer": "Pat", "at": "2026-12-31", "sha256": seal}
    (at / "review.json").write_text(json.dumps(review))


@pytest.fixture
def pages(tmp_path, monkeypatch):
    monkeypatch.setenv("PRODUCT_PAGES", str(tmp_path))
    return tmp_path


def _drafts(kit):
    answers = json.loads(kit["files"]["supplements/answer_engines.json"])["items"][0]["draft"]
    shopify = json.loads(kit["files"]["supplements/shopify.json"])["items"][0]["draft"]
    return [q["question"] for q in answers["questions"]], shopify["description"], answers["notice"]


def test_channel_drafts_use_an_approved_page_without_its_price(pages):
    before, plain, _ = _drafts(supplements.draft([SKU]))
    _page(pages)
    kit = supplements.draft([SKU])
    questions, description, notice = _drafts(kit)
    assert kit["status"] == "HELD"
    assert questions == [*before, "How long does it last?"]
    assert "It helps bones" in description and "https://medlineplus.gov/x" in description
    assert "It helps bones" not in plain
    assert supplements.DISCLAIMER in description and notice == NOTICE


@pytest.mark.parametrize("name", ["index.html", "product.json"])
def test_a_page_changed_after_approval_is_not_used(pages, name):
    _page(pages)
    assert listings.approved_page(SKU)
    with (pages / SKU / name).open("a") as f:
        f.write(" ")
    assert listings.approved_page(SKU) is None


def test_a_rejected_page_and_a_strange_name_are_not_used(pages):
    _page(pages)
    at = pages / SKU / "review.json"
    at.write_text(at.read_text().replace("approved", "rejected"))
    assert listings.approved_page(SKU) is None
    assert listings.approved_page("../" + SKU) is None


def test_the_publisher_checks_an_approved_page_again(pages):
    _page(pages, "Cures arthritis")
    kit = supplements.draft([SKU])
    assert kit["status"] == "FAILED"
    assert any("drug claim" in p for p in kit["problems"])
