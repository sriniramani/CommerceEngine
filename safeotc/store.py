"""SQLite storage: encrypted sessions and identity, plus an append-only audit trail."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from safeotc.crypto import Crypto
from src.security.pii_redactor import redact_pii

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
  id TEXT PRIMARY KEY, token_sha256 TEXT NOT NULL, sealed TEXT NOT NULL,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS vault (
  token TEXT PRIMARY KEY, session_id TEXT NOT NULL, kind TEXT NOT NULL, sealed TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS approvals (
  id TEXT PRIMARY KEY, session_id TEXT NOT NULL, status TEXT NOT NULL, body TEXT NOT NULL,
  created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS orders (
  id TEXT PRIMARY KEY, session_id TEXT NOT NULL UNIQUE, member_ref TEXT NOT NULL,
  quarter TEXT NOT NULL, sealed TEXT NOT NULL, created_at TEXT NOT NULL,
  UNIQUE (member_ref, quarter));
CREATE TABLE IF NOT EXISTS reviews (
  session_id TEXT PRIMARY KEY, metrics TEXT NOT NULL, critic TEXT NOT NULL, rating INTEGER,
  comment TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS editions (
  id TEXT PRIMARY KEY, file TEXT NOT NULL, status TEXT NOT NULL, reviewer TEXT NOT NULL,
  note TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS audit (
  seq INTEGER PRIMARY KEY, at TEXT NOT NULL, trace_id TEXT NOT NULL, session_id TEXT NOT NULL,
  actor TEXT NOT NULL, event TEXT NOT NULL, verdict TEXT NOT NULL, detail TEXT NOT NULL,
  prev_hash TEXT NOT NULL, hash TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS audit_session ON audit (session_id, seq);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit
  BEGIN SELECT RAISE(ABORT, 'the audit log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit
  BEGIN SELECT RAISE(ABORT, 'the audit log is append-only'); END;
"""
GENESIS = "0" * 64
_SHA256 = re.compile(r"[0-9a-f]{64}")


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _hash(row: tuple[Any, ...]) -> str:
    return hashlib.sha256(json.dumps(row).encode()).hexdigest()


class Store:
    def __init__(self, path: Path, crypto: Crypto) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.crypto = crypto
        self.lock = threading.RLock()
        self._writing = False
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(SCHEMA)

    @contextmanager
    def write(self) -> Iterator[sqlite3.Connection]:
        """One transaction. A nested ``write`` joins the outer one: all is saved, or none."""
        with self.lock:
            if self._writing:
                yield self._db
                return
            self._writing = True
            try:
                with self._db:
                    yield self._db
            finally:
                self._writing = False

    def rows(self, sql: str, *args: Any) -> list[sqlite3.Row]:
        with self.lock:
            return self._db.execute(sql, args).fetchall()

    def close(self) -> None:
        with self.lock:
            self._db.close()

    # --- identity vault: the only place names, addresses and raw medicine text are kept ----

    def tokenize(self, session_id: str, kind: str, value: str) -> str:
        for row in self.rows(
            "SELECT * FROM vault WHERE session_id = ? AND kind = ?", session_id, kind
        ):
            if self.crypto.open(row["sealed"], f"vault:{row['token']}") == value:
                return row["token"]
        token = f"tok_{kind}_{secrets.token_hex(4)}"
        sealed = self.crypto.seal(value, f"vault:{token}")
        with self.write() as db:
            db.execute("INSERT INTO vault VALUES (?,?,?,?)", (token, session_id, kind, sealed))
        return token

    def words(self, session_id: str, kinds: tuple[str, ...]) -> dict[str, str]:
        """Token to original text, for the member's own screen."""
        rows = self.rows("SELECT * FROM vault WHERE session_id = ?", session_id)
        return {
            r["token"]: self.crypto.open(r["sealed"], f"vault:{r['token']}")
            for r in rows
            if r["kind"] in kinds
        }

    def detokenize(self, token: str) -> str:
        row = self.rows("SELECT sealed FROM vault WHERE token = ?", token)[0]
        return self.crypto.open(row["sealed"], f"vault:{token}")

    def scrub(self, session_id: str, value: Any) -> Any:
        """Replace anything from the vault, and anything shaped like personal data."""
        known = [
            (self.crypto.open(r["sealed"], f"vault:{r['token']}"), r["token"])
            for r in self.rows("SELECT * FROM vault WHERE session_id = ?", session_id)
        ]
        known.sort(key=lambda pair: -len(pair[0]))

        def clean(v: Any) -> Any:
            if isinstance(v, str):
                for plain, token in known:
                    if len(plain) > 2:
                        v = v.replace(plain, token)
                # A file fingerprint can hold ten digits in a row. It isn't a phone number.
                return v if _SHA256.fullmatch(v) else redact_pii(v).redacted_text
            if isinstance(v, dict):
                return {k: clean(x) for k, x in v.items()}
            return [clean(x) for x in v] if isinstance(v, list | tuple) else v

        return clean(value)

    # --- audit trail ------------------------------------------------------------------

    def audit(
        self,
        *,
        session_id: str,
        trace_id: str,
        actor: str,
        event: str,
        verdict: str = "",
        detail: dict[str, Any] | None = None,
    ) -> int:
        """Add one event. Each row's hash covers the row before it, so edits are detectable."""
        with self.lock:
            text = json.dumps(self.scrub(session_id, detail or {}), sort_keys=True)
            with self.write() as db:
                last = db.execute(
                    "SELECT seq, hash FROM audit ORDER BY seq DESC LIMIT 1"
                ).fetchone()
                seq, prev = (last["seq"] + 1, last["hash"]) if last else (1, GENESIS)
                row = (seq, now(), trace_id, session_id, actor, event, verdict, text, prev)
                db.execute(f"INSERT INTO audit VALUES ({','.join('?' * 10)})", (*row, _hash(row)))
        return seq

    def verify_audit(self) -> dict[str, Any]:
        prev, count = GENESIS, 0
        for r in self.rows("SELECT * FROM audit ORDER BY seq"):
            row = tuple(r)
            if r["seq"] != count + 1 or r["prev_hash"] != prev or _hash(row[:9]) != r["hash"]:
                return {"intact": False, "events": count, "broken_at": r["seq"]}
            prev, count = r["hash"], count + 1
        return {"intact": True, "events": count, "head": prev}

    def events(self, session_id: str | None = None, limit: int = 500) -> list[dict[str, Any]]:
        where = "WHERE session_id = ?" if session_id else ""
        args = (session_id, limit) if session_id else (limit,)
        found = self.rows(f"SELECT * FROM audit {where} ORDER BY seq DESC LIMIT ?", *args)
        return [{**dict(r), "detail": json.loads(r["detail"])} for r in reversed(found)]
