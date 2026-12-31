"""What the five command lines have in common."""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path

from sqlalchemy.engine import Engine

from shared import db, ingest
from shared.config import Settings, SettingsError, load, read_env
from shared.net import CallError, Http, JsonLog
from shared.schemas import FeedItem
from shared.services import Services

Job = Callable[[Services, Settings, Engine], Awaitable[int]]


def setting(name: str, mode: str) -> str:
    """A value from the environment, and in live mode also from .env."""
    if mode == "live":
        read_env()
    return os.environ.get(name, "")


def parser(about: str, sku: bool = True) -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description=about, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--mode", choices=("dry-run", "live"), default="dry-run",
                   help="dry-run uses simulated services and costs nothing")  # fmt: skip
    p.add_argument("--feed", type=Path,
                   help="inventory as CSV or JSON. Kept for later runs. The first run without "
                   "one uses the sample inventory")  # fmt: skip
    p.add_argument("--verbose", action="store_true", help="show the log")
    if sku:
        p.add_argument("--sku", required=True, help="one product, or ALL for the ten best sellers")
    return p


def pick(engine: Engine, feed: Path | None, sku: str) -> list[tuple[int, FeedItem]]:
    """Load the feed and return the asked products. ALL means the ten best sellers."""
    with db.session(engine) as s:
        ten = ingest.load(s, feed)
        if sku.upper() == "ALL":
            rows = ten
        else:
            rows = [p for p in s.query(db.Product) if p.sku.lower() == sku.lower()]
        if not rows:
            raise ingest.FeedError(f"{sku} is not in the inventory.")
        return [(p.id, FeedItem.model_validate(p.feed_json)) for p in rows]


def setup_log(verbose: bool) -> None:
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(JsonLog())
    log = logging.getLogger("growth")
    log.handlers = [handler]
    log.setLevel(logging.INFO if verbose else logging.ERROR)
    log.propagate = False


def run(args: argparse.Namespace, job: Job) -> int:
    from shared import demo, services

    setup_log(args.verbose)

    async def go() -> int:
        settings = load(live=args.mode == "live")
        engine = db.migrate(settings)
        async with Http(settings.max_calls) as http:
            made = services.live(settings, http) if settings.live else demo.services(settings)
            code = await job(made, settings, engine)
            if settings.live:
                print(f"{http.calls} outside calls were made, of {settings.max_calls} allowed.")
            return code

    try:
        return asyncio.run(go())
    except (SettingsError, ingest.FeedError, CallError, OSError) as e:
        print(f"Stopped: {e}", file=sys.stderr)
        return 1
