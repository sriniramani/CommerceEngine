"""Outside calls: retries, a pause between calls to one host, and a limit for the whole run."""

from __future__ import annotations

import asyncio
import json
import logging
import random
import time
from collections import defaultdict
from typing import Any
from urllib.parse import urlsplit

import httpx

logger = logging.getLogger("growth")
RETRY = {408, 409, 429, 500, 502, 503, 504, 529}
TRIES = 4
MAX_WAIT = 30.0


class CallError(RuntimeError):
    """An outside service failed. The message never holds a key or the request."""

    def __init__(self, message: str, status: int = 0, body: str = "") -> None:
        super().__init__(message)
        self.status = status
        self.body = body


class BudgetError(CallError):
    """The run has used all the calls it may make."""


class JsonLog(logging.Formatter):
    """One JSON object per line."""

    def format(self, record: logging.LogRecord) -> str:
        body = {"at": self.formatTime(record), "level": record.levelname}
        body |= {"event": record.getMessage(), **getattr(record, "data", {})}
        return json.dumps(body, ensure_ascii=False)


def event(name: str, level: int = logging.INFO, **data: Any) -> None:
    logger.log(level, name, extra={"data": data})


class Http:
    def __init__(
        self,
        max_calls: int = 400,
        gap: float = 0.3,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._client = httpx.AsyncClient(timeout=120, transport=transport)
        self._gap = gap
        self._next: dict[str, float] = defaultdict(float)
        self.max_calls = max_calls
        self.calls = 0

    async def __aenter__(self) -> Http:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self._client.aclose()

    async def _turn(self, host: str) -> None:
        """Reserve the next free moment for this host, then wait for it."""
        at = max(time.monotonic(), self._next[host])
        self._next[host] = at + self._gap
        await asyncio.sleep(max(0.0, at - time.monotonic()))

    async def post(
        self, url: str, body: dict[str, Any], headers: dict[str, str], tries: int = TRIES
    ) -> dict[str, Any]:
        return await self._send("POST", url, headers, tries, json=body)

    async def get(self, url: str, query: dict[str, str], headers: dict[str, str]) -> dict[str, Any]:
        return await self._send("GET", url, headers, TRIES, params=query)

    async def _send(
        self, method: str, url: str, headers: dict[str, str], tries: int, **more: Any
    ) -> dict[str, Any]:
        host = urlsplit(url).netloc
        for attempt in range(1, tries + 1):
            if self.calls >= self.max_calls:
                raise BudgetError(f"The run reached its limit of {self.max_calls} calls.")
            await self._turn(host)
            self.calls += 1
            started, wait = time.monotonic(), 0.0
            try:
                reply = await self._client.request(method, url, headers=headers, **more)
            except httpx.TransportError as e:
                status, problem = 0, type(e).__name__
            else:
                status, problem = reply.status_code, f"HTTP {reply.status_code}"
                wait = _retry_after(reply)
            took = round((time.monotonic() - started) * 1000)
            event("call", host=host, status=status, attempt=attempt, ms=took)
            if 200 <= status < 300:
                try:
                    return dict(reply.json())
                except (ValueError, TypeError) as e:
                    raise CallError(f"{host} sent something that is not JSON.", status) from e
            if (status and status not in RETRY) or attempt == tries or wait > MAX_WAIT:
                text = reply.text[:2000] if status else ""
                raise CallError(f"{host} failed: {problem}.", status, text)
            await asyncio.sleep(max(wait, min(2**attempt, 20) * random.uniform(0.5, 1)))
        raise AssertionError("unreachable")


def _retry_after(reply: httpx.Response) -> float:
    try:
        return max(0.0, float(reply.headers.get("retry-after", 0)))
    except ValueError:
        return 0.0
