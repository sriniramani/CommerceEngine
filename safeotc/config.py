"""Settings from environment variables. ``SAFEOTC_ENV=dev`` allows local keys and simulation."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _list(name: str, default: str = "") -> tuple[str, ...]:
    return tuple(v.strip() for v in os.environ.get(name, default).split(",") if v.strip())


@dataclass(frozen=True)
class Settings:
    env: str = field(default_factory=lambda: os.environ.get("SAFEOTC_ENV", "prod"))
    data_dir: Path = field(
        default_factory=lambda: Path(os.environ.get("SAFEOTC_DATA_DIR", ROOT / "data" / "safeotc"))
    )
    public_url: str = field(
        default_factory=lambda: os.environ.get("SAFEOTC_PUBLIC_URL", "http://127.0.0.1:8000")
    )
    kms: str = field(default_factory=lambda: os.environ.get("SAFEOTC_KMS", "local"))
    kms_key: str = field(default_factory=lambda: os.environ.get("SAFEOTC_KMS_KEY", ""))
    app_secret: str = field(default_factory=lambda: os.environ.get("SAFEOTC_APP_SECRET", ""))
    reviewer_key: str = field(default_factory=lambda: os.environ.get("SAFEOTC_REVIEWER_KEY", ""))
    admin_key: str = field(default_factory=lambda: os.environ.get("SAFEOTC_ADMIN_KEY", ""))
    a2a_key: str = field(default_factory=lambda: os.environ.get("SAFEOTC_A2A_KEY", ""))
    login_user: str = field(default_factory=lambda: os.environ.get("SAFEOTC_LOGIN_USER", ""))
    login_hash: str = field(default_factory=lambda: os.environ.get("SAFEOTC_LOGIN_HASH", ""))
    # Simulated clinicians and payments. Always on in development, off elsewhere unless asked for.
    simulate_flag: bool = field(
        default_factory=lambda: os.environ.get("SAFEOTC_SIMULATE", "") == "1"
    )
    cors: tuple[str, ...] = field(default_factory=lambda: _list("SAFEOTC_CORS_ORIGINS"))
    rate_per_minute: int = field(
        default_factory=lambda: int(os.environ.get("SAFEOTC_RATE_PER_MINUTE", "240"))
    )
    # The booklet says sales tax is added but gives no rate, so there is no default rate.
    tax_rate: float | None = field(
        default_factory=lambda: float(os.environ["SAFEOTC_SIM_TAX_RATE"])
        if os.environ.get("SAFEOTC_SIM_TAX_RATE")
        else None
    )

    @property
    def dev(self) -> bool:
        return self.env == "dev"

    @property
    def simulate(self) -> bool:
        return self.dev or self.simulate_flag
