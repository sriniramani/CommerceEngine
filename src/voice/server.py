"""The voice app: a web page, a socket, and speech recognition that stays on this computer.

    python -m src.voice.server        # http://127.0.0.1:8090

The browser sends each sentence as audio when the caller stops talking. Whisper turns it into text
here, the agent answers, and the browser speaks the answer with a voice installed on the computer.
No audio or text leaves the machine unless VOICE_MODEL=1 is set. If the caller starts to talk while
the agent is speaking, the page stops the speech at once.

Everything is a simulation: no real members, orders or payments.
"""

from __future__ import annotations

import io
import json
import logging
import os
import re
import threading
import time
import wave
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import numpy as np
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse

from src.voice.agent import GREETING, Agent
from src.voice.audit import AuditLog
from src.voice.shop import get_shop
from src.voice.tools import schemas

logger = logging.getLogger(__name__)
PAGE = Path(__file__).with_name("page.html")
RATE, MAX_SECONDS, MAX_TEXT = 16_000, 30, 1000
_whisper_lock = threading.Lock()


@lru_cache(maxsize=1)
def _whisper() -> Any:
    from faster_whisper import WhisperModel

    size = os.environ.get("VOICE_WHISPER_MODEL", "base.en")
    return WhisperModel(size, device="cpu", compute_type="int8", cpu_threads=4)


def transcribe(audio: np.ndarray) -> str:
    """Text for one spoken sentence of 16 kHz mono audio."""
    with _whisper_lock:
        parts, _ = _whisper().transcribe(
            audio, language="en", beam_size=1, without_timestamps=True,
            condition_on_previous_text=False,
            initial_prompt="Member ID usr_0012, PIN 4821. Supplements, vitamins, promo code SAVE5.",
        )  # fmt: skip
        return " ".join(p.text.strip() for p in parts)


def read_wav(data: bytes) -> np.ndarray:
    """Samples from a 16 kHz mono 16-bit WAV. Raises ValueError for anything else."""
    try:
        with wave.open(io.BytesIO(data)) as f:
            right = (f.getnchannels(), f.getsampwidth(), f.getframerate()) == (1, 2, RATE)
            if not right or f.getnframes() > RATE * MAX_SECONDS:
                raise ValueError("Send up to 30 seconds of 16 kHz mono 16-bit audio.")
            samples = np.frombuffer(f.readframes(f.getnframes()), dtype=np.int16)
    except (wave.Error, EOFError) as e:
        raise ValueError("That is not a WAV file.") from e
    return samples.astype(np.float32) / 32768


def sentences(text: str) -> list[str]:
    """Short pieces, so speech can start on the first one."""
    return [s for s in re.split(r"(?<=[a-z\d)\"][.?!]) +(?=[A-Z\"$])", text) if s]


def _same_site(ws: WebSocket) -> bool:
    """Another website must not be able to talk to an app on this computer."""
    origin = ws.headers.get("origin", "")
    return urlparse(origin).netloc == ws.headers.get("host", "")


def create_app(audit: AuditLog | None = None) -> FastAPI:
    app = FastAPI(title="Voice shop assistant (simulation)", docs_url=None, redoc_url=None)
    log = audit or AuditLog(Path(os.environ.get("VOICE_AUDIT_PATH", "data/voice/audit.jsonl")))
    app.state.audit = log

    @app.get("/", response_class=HTMLResponse)
    def page() -> HTMLResponse:
        member = get_shop().members["usr_0003"]  # simulated, so the PIN can be on the page
        text = PAGE.read_text(encoding="utf-8")
        text = text.replace("{{USER}}", member.user_id).replace("{{PIN}}", member.pin)
        return HTMLResponse(text, headers={"X-Frame-Options": "DENY"})

    @app.get("/tools")
    def tools() -> list[dict[str, Any]]:
        return schemas()

    @app.get("/healthz")
    def health() -> dict[str, bool]:
        return {"ok": True, "audit_intact": log.intact()}

    @app.websocket("/call")
    async def call(ws: WebSocket) -> None:
        if not _same_site(ws):
            await ws.close(code=1008)
            return
        await ws.accept()
        agent = Agent(audit=log, use_model=os.environ.get("VOICE_MODEL") == "1")
        await ws.send_json({"say": sentences(GREETING), "heard": "", "ms": {}})
        try:
            while True:
                message = await ws.receive()
                if message["type"] == "websocket.disconnect":
                    return
                start, heard = time.perf_counter(), ""
                try:
                    if data := message.get("bytes"):
                        heard = await run_in_threadpool(transcribe, read_wav(data))
                    else:
                        heard = str(json.loads(message.get("text") or "{}").get("text", ""))
                except (ValueError, AttributeError):
                    await ws.send_json({"error": "I couldn't read that. Please try again."})
                    continue
                listened = time.perf_counter()
                if not re.search(r"\w", heard):
                    await ws.send_json({"heard": "", "say": [], "ms": {}})
                    continue
                turn = await run_in_threadpool(agent.reply, heard[:MAX_TEXT])
                await ws.send_json(
                    {
                        "heard": heard[:MAX_TEXT],
                        "say": sentences(turn.text),
                        "tools": turn.tools, "flag": turn.flag, "escalated": turn.escalated,
                        "ms": {"listen": round((listened - start) * 1000), "think": round(turn.ms)},
                    }
                )  # fmt: skip
        except WebSocketDisconnect:
            return

    return app


def main() -> None:
    import uvicorn
    from dotenv import load_dotenv

    load_dotenv()
    get_shop().whole_name("warm up")
    transcribe(np.zeros(RATE, dtype=np.float32))  # load the model before the first call
    uvicorn.run(create_app(), host="127.0.0.1", port=int(os.environ.get("VOICE_PORT", "8090")))


if __name__ == "__main__":
    main()
