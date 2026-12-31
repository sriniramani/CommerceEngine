"""Eight simulated weeks, so the dashboard has a history to show.

    python -m shared.story
    python -m shared.hitl_ui          # with the GROWTH_DATABASE_URL it prints

The real programs and the real approval queue do the work. Only the dates are set back, and the
search results and AI answers are the demo's. Two made-up reviewers approve drafts, publish pages
and load a new inventory file half way. The last drafts are left waiting for you.
"""

from __future__ import annotations

import argparse
import os
from collections.abc import Iterable
from datetime import timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.engine import Engine

from shared import db, queue
from shared.config import DATA, Settings, SettingsError, load
from shared.work import WorkError

WINTER = str(DATA / "winter_inventory.csv")
EARLY = ("EXN-CRE-300", "EXN-MAG-120", "EXN-COL-567", "EXN-WHE-907")
LATER = ("EXN-ELE-030", "EXN-OME-090", "EXN-DK2-060")


class Story:
    def __init__(self, settings: Settings, engine: Engine) -> None:
        self.settings, self.engine = settings, engine

    def week(self, ago: int, what: str) -> None:
        db.pretend(timedelta(weeks=ago))
        print(f"{ago} weeks ago: {what}")

    def _waiting(self, program: str, channel: str, sku: str) -> int:
        with db.session(self.engine) as s:
            return s.scalars(
                select(db.ContentAsset.id)
                .join(db.Product, db.Product.id == db.ContentAsset.product_id)
                .where(
                    db.Product.sku == sku, db.ContentAsset.program == program,
                    db.ContentAsset.channel == channel, db.ContentAsset.status == "pending_hitl",
                ).order_by(db.ContentAsset.id.desc())
            ).first() or 0  # fmt: skip

    def post(self, person: str, channel: str, skus: Iterable[str]) -> None:
        """Approve, export and post by hand, as a person would."""
        for sku in skus:
            number = self._waiting("aeo", channel, sku)
            queue.approve(self.engine, number, person, reason="Read against the sources.")
            queue.export(self.engine, self.settings, number, person)
            queue.posted(self.engine, number, person, "")

    def feed(self, person: str, skus: Iterable[str]) -> None:
        for sku in skus:
            number = self._waiting("feeds", "feed", sku)
            queue.approve(self.engine, number, person)
            queue.export(self.engine, self.settings, number, person)

    def ad(self, person: str, program: str, channel: str, sku: str) -> None:
        number = self._waiting(program, channel, sku)
        queue.approve(self.engine, number, person)
        queue.export(self.engine, self.settings, number, person)


def tell(settings: Settings) -> None:
    from aeo_engine import run as aeo
    from prog1_ai_feed_publisher import run as feeds
    from prog2_openai_ads import run as chat_ads
    from prog3_meta_ads import run as meta_ads
    from prog4_google_ads import run as google_ads

    def ok(code: int) -> None:
        if code:
            raise WorkError("One step of the story stopped.")

    def audit() -> None:
        ok(aeo.main(["--only", "audit"]))

    story = Story(settings, db.migrate(settings))
    story.week(8, "the first audit, and drafts for all ten best sellers")
    ok(aeo.main([]))
    ok(feeds.main(["--sku", "ALL"]))
    story.week(7, "four product pages and the first feeds go out")
    story.post("Dana", "pdp", EARLY)
    story.feed("Dana", (*EARLY, *LATER))
    audit()
    story.week(6, "three more pages, and two guides")
    story.post("Lee", "pdp", LATER)
    story.post("Lee", "blog", EARLY[:2])
    audit()
    story.week(5, "forum posts and videos for the two best sellers")
    story.post("Dana", "reddit", EARLY[:2])
    story.post("Dana", "youtube", EARLY[:2])
    audit()
    story.week(4, "a new inventory file: zinc joins the top ten, turmeric leaves")
    ok(aeo.main(["--feed", WINTER, "--only", "audit"]))
    ok(aeo.main(["--sku", "EXN-ZIN-100"]))
    ok(feeds.main(["--sku", "EXN-ZIN-100"]))
    story.week(3, "articles, and more videos")
    story.post("Lee", "syndication", (*EARLY[:3], "EXN-DK2-060"))
    story.post("Lee", "youtube", EARLY[2:])
    audit()
    story.week(2, "the zinc page, and the first ad campaigns are exported")
    story.post("Dana", "pdp", ("EXN-ZIN-100",))
    ok(chat_ads.main(["--sku", "EXN-CRE-300", "--budget", "1500", "--goal", "clicks"]))
    ok(meta_ads.main(["--sku", "EXN-COL-567", "--budget", "900"]))
    ok(google_ads.main(["--sku", "EXN-MAG-120", "--budget", "2400"]))
    story.ad("Dana", "openai_ads", "chatgpt", "EXN-CRE-300")
    story.ad("Dana", "google_ads", "google", "EXN-MAG-120")
    audit()
    story.week(1, "posts for collagen and vitamin D")
    story.post("Lee", "reddit", ("EXN-COL-567", "EXN-DK2-060"))
    audit()
    story.week(0, "today's audit")
    audit()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--database", type=Path, default=DATA / "story.db")
    a = parser.parse_args(argv)
    if a.database.exists():
        print(f"Stopped: {a.database} exists. Delete it, or give another name with --database.")
        return 1
    url = f"sqlite:///{a.database.resolve().as_posix()}"
    os.environ["GROWTH_DATABASE_URL"] = url
    try:
        tell(load())
    except (WorkError, SettingsError) as e:
        print(f"Stopped: {e}")
        return 1
    finally:
        db.pretend(timedelta(0))
    print(f"\nReady. Set GROWTH_DATABASE_URL={url}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
