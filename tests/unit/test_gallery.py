import json
import re

from src.catalog.store import get_catalog
from src.publisher import gallery
from src.publisher.pipeline import Trail
from src.safety.registry import get_registry

# Aspirin has a California warning. 21 items need two batches, because one run takes 20.
CATALOG = get_catalog()
NUMBERS = ["1344", *[p.item_number for p in CATALOG.data.products if p.item_number != "1344"][:20]]


def test_every_item_gets_every_kind_of_content(tmp_path):
    result = gallery.build(tmp_path, get_registry(CATALOG), NUMBERS)
    assert result.items == 21 and result.problems == []
    assert set(result.channels.values()) == {21}
    for number in NUMBERS:
        assert (tmp_path / f"items/{number}.html").exists()
        assert (tmp_path / f"images/{number}.jpg").exists()

    page = (tmp_path / "index.html").read_text("utf-8")
    data = json.loads(re.search(r'<script id="data"[^>]*>(.*?)</script>', page, re.S)[1])
    assert [x["id"] for x in data["items"]] == NUMBERS
    for x in data["items"]:
        assert x["name"] == CATALOG.get(x["id"]).name
        assert x["market"]["simulated"] and x["missing"]  # never presented as ready
        assert not x["feed"]["is_eligible_checkout"]
    assert Trail.intact(json.loads((tmp_path / "decision_log.json").read_text("utf-8")))


def test_command_line(tmp_path, capsys):
    assert gallery.main(["--items", "1344, 1004", "--output", str(tmp_path)]) == 0
    assert "18 channel drafts and 2 product pages" in capsys.readouterr().out
