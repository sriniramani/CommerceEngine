"""An audit log that shows if anyone changed it. One line per turn, with no personal details.

Each line holds the hash of the line before it, so an edit or a deletion breaks the chain. The last
hash must be copied somewhere else to show that lines were cut from the end.
"""

from __future__ import annotations

import hashlib
import json
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.security.pii_redactor import redact_pii

GENESIS = "0" * 64


def _hash(entry: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(entry, sort_keys=True).encode()).hexdigest()


class AuditLog:
    """Kept in memory, and in a file too when a path is given."""

    def __init__(self, path: Path | None = None) -> None:
        self.path, self.entries, self._lock = path, [], threading.Lock()
        if path and path.exists():
            lines = path.read_text(encoding="utf-8").splitlines()
            self.entries: list[dict[str, Any]] = [json.loads(x) for x in lines]

    def add(
        self, session_id: str, tools: list[str], intent: str, flag: str, escalated: bool
    ) -> None:
        with self._lock:
            entry = {
                "timestamp": datetime.now(UTC).isoformat(),
                "session_id": session_id,
                "tool_called": tools,
                "user_intent": redact_pii(intent).redacted_text,
                "compliance_flag": flag,
                "escalated": escalated,
                "prev_hash": self.entries[-1]["hash"] if self.entries else GENESIS,
            }
            entry["hash"] = _hash(entry)
            self.entries.append(entry)
            if self.path:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(entry) + "\n")

    def intact(self) -> bool:
        prev = GENESIS
        for entry in self.entries:
            body = {k: v for k, v in entry.items() if k != "hash"}
            if body["prev_hash"] != prev or _hash(body) != entry["hash"]:
                return False
            prev = entry["hash"]
        return True
