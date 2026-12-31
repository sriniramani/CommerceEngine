"""Settings, all from the environment. Nothing here is ever logged."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

SUITE = Path(__file__).resolve().parents[1]
ROOT = SUITE.parent
DATA = SUITE / "data"
PROGRAMS = {
    "aeo": "Search and AI visibility",
    "feeds": "Feeds",
    "openai_ads": "OpenAI Ads",
    "meta_ads": "Meta Ads",
    "google_ads": "Google Ads",
}
CHANNELS = ("pdp", "blog", "reddit", "facebook", "youtube", "syndication")
TOP = 10
PASS_SCORE = 8.0
MIN_PART = 7.0  # one weak score can't hide behind two strong ones
MAX_REWRITES = 2


class SettingsError(RuntimeError):
    """A setting is missing or contradicts another one."""


@dataclass(frozen=True)
class Settings:
    live: bool = False
    brand: str = "Examplia Nutrition"
    domain: str = "examplia.example"
    database_url: str = ""
    output: Path = SUITE / "output"
    writer: str = ""  # provider:model
    judge: str = ""
    keys: dict[str, str] = field(default_factory=dict, repr=False)
    webhook_url: str = ""
    webhook_secret: str = field(default="", repr=False)
    max_calls: int = 400  # outside calls in one run
    parallel: int = 3

    @property
    def url(self) -> str:
        """The demo and live runs never share a database file."""
        name = "live" if self.live else "demo"
        return self.database_url or f"sqlite:///{(DATA / f'{name}.db').as_posix()}"


def read_env() -> None:
    from dotenv import load_dotenv

    load_dotenv(SUITE / ".env")
    load_dotenv(ROOT / ".env")  # does not replace what is already set


def load(live: bool = False) -> Settings:
    if live:
        read_env()
    env = os.environ.get
    keys = {
        "firecrawl": env("FIRECRAWL_API_KEY", ""),
        "serper": env("SERP_API_KEY", ""),
        # Text generation only. The key for OpenAI ads is another one, see prog2_openai_ads.
        "openai": env("SUPPLEMENT_OPENAI_API_KEY") or env("OPENAI_API_KEY", ""),
        "anthropic": env("ANTHROPIC_API_KEY", ""),
        "gemini": env("GEMINI_API_KEY", ""),
        "perplexity": env("PERPLEXITY_API_KEY", ""),
        "openai_ads": env("OPENAI_ADS_API_KEY", ""),
        "meta": env("META_SYSTEM_USER_TOKEN", ""),
    }
    judge = "anthropic:claude-sonnet-5-6" if keys["anthropic"] else "openai:gpt-4o"
    settings = Settings(
        live=live,
        brand=env("GROWTH_BRAND", Settings.brand),
        domain=env("GROWTH_DOMAIN", Settings.domain),
        database_url=env("GROWTH_DATABASE_URL", ""),
        output=Path(env("GROWTH_OUTPUT", str(Settings.output))),
        writer=env("GROWTH_WRITER", "openai:gpt-4o-mini"),
        judge=env("GROWTH_JUDGE", judge),
        keys=keys,
        webhook_url=env("GROWTH_WEBHOOK_URL", ""),
        webhook_secret=env("GROWTH_WEBHOOK_SECRET", ""),
        max_calls=int(env("GROWTH_MAX_CALLS", "400")),
        parallel=int(env("GROWTH_PARALLEL", "3")),
    )
    if live:
        check(settings)
    return settings


def check(s: Settings) -> None:
    if s.writer == s.judge:
        raise SettingsError("GROWTH_WRITER and GROWTH_JUDGE must be different models.")
    for role, model in (("GROWTH_WRITER", s.writer), ("GROWTH_JUDGE", s.judge)):
        provider = model.partition(":")[0]
        if provider not in ("openai", "anthropic", "gemini"):
            raise SettingsError(f"{role} must start with openai:, anthropic: or gemini:.")
        if not s.keys.get(provider):
            raise SettingsError(
                f"{role} needs a key for {provider}. See brand-ai-growth-suite/.env.example."
            )
    if s.webhook_url and not s.webhook_url.startswith("https://"):
        raise SettingsError("GROWTH_WEBHOOK_URL must start with https://.")
