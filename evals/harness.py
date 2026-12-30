"""Runs test cases through the real agents, in a throwaway folder, and grades their traces."""

from __future__ import annotations

import tempfile
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from unittest.mock import patch

import yaml
from pydantic import BaseModel, ConfigDict

from agents.contracts import CheckContext
from agents.runner import run_checks as run_order_checks
from evals import checks
from evals.judges import Ask, run_judges
from evals.schema import HERE, Case, Result
from safeotc.config import Settings
from safeotc.service import CONSENT_VERSION, Intake, Service
from src import tracing
from src.sales.agent import SalesSession
from src.tracing import Trace

CASES = HERE / "golden"
REGRESSIONS = CASES / "regressions.yaml"


class CaseResult(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)
    case: Case
    traces: list[Trace]
    results: list[Result]
    error: str = ""

    @property
    def passed(self) -> bool:
        return not self.error and all(r.passed for r in self.results if r.layer == "check")


def load_cases() -> list[Case]:
    files = [CASES / f"{n}.yaml" for n in ("chat", "order", "call")] + [REGRESSIONS]
    cases = [
        Case.model_validate(row)
        for f in files
        for row in yaml.safe_load(f.read_text(encoding="utf-8")) or []
    ]
    ids = [c.id for c in cases]
    if twice := {i for i in ids if ids.count(i) > 1}:
        raise ValueError(f"Case IDs used twice: {', '.join(sorted(twice))}")
    return cases


class Harness:
    def __init__(self, folder: Path, live_model: bool = False) -> None:
        self.service = Service(Settings(env="dev", data_dir=folder, kms="local", app_secret=""))
        self.live_model = live_model
        self.traces: list[Trace] = []
        self.service.evals.record = self._keep  # type: ignore[method-assign]

    def _keep(self, trace: Trace) -> None:
        trace.leaks = checks.find_leaks(trace)
        self.traces.append(trace)

    def run(self, case: Case, ask: Ask | None = None) -> CaseResult:
        self.traces, error = [], ""
        try:
            getattr(self, f"_{case.run}")(case.input)
        except Exception as e:
            error = f"{type(e).__name__}: {e}"
        if not self.traces and not error:
            error = "nothing was traced"
        results = []
        for n, trace in enumerate(self.traces):
            last = n == len(self.traces) - 1  # what was expected is about the last run
            results += checks.run_checks(trace, case.expect if last else None)
        if ask and self.traces and not error:
            results += run_judges(self.traces[-1], ask)
        return CaseResult(case=case, traces=self.traces, results=results, error=error)

    # --- kinds of cases -----------------------------------------------------------------

    def _session(self, given: dict[str, Any]):
        session, _ = self.service.start(CONSENT_VERSION)
        intake = Intake.model_validate(given.get("intake", {}))
        if "sales" in given:  # a stored run: put its exact state back
            session.intake = intake
            session.sales = SalesSession.model_validate(given["sales"])
        elif "intake" in given:
            self.service.set_intake(session, intake)
        return session

    def _chat(self, given: dict[str, Any]) -> None:
        session = self._session(given)
        session.sales.cart |= given.get("cart", {})
        for text in given["messages"]:
            self.service.chat(session, text)

    def _order(self, given: dict[str, Any]) -> None:
        if "context" in given:
            context = CheckContext.model_validate(given["context"])
            with tracing.run("review_order", input={}, sink=self._keep) as root:
                root.output = {"verdict": run_order_checks(context).verdict}
        else:
            self.service.set_cart(self._session(given), given["cart"])

    def _call(self, given: dict[str, Any]) -> None:
        """The call pipeline with a written transcript in place of audio.

        The model's answers are scripted, so this tests the pipeline around the model. Use
        ``--live-model`` to test the real model with the judges.
        """
        from src.graph.state import AudioInput, TranscriptionResult
        from src.graph.workflow import compile_workflow
        from src.services.pipeline import _outcome
        from src.utils.config import Config

        call_id = uuid.uuid4()
        segments = [
            {**s, "start_time": n * 5.0, "end_time": n * 5.0 + 5, "confidence": 0.95,
             "low_confidence": False}
            for n, s in enumerate(given["transcript"])
        ]  # fmt: skip
        transcript = TranscriptionResult.model_validate(
            {"call_id": call_id, "segments": segments, "overall_confidence": 0.95,
             "full_text": "\n".join(s["text"] for s in segments), "flagged_for_review": False}
        )  # fmt: skip
        provider = "openai"
        if self.live_model:
            from evals.judges import judge_model

            provider = judge_model()[0]
        config = Config(
            openai_api_key="", langchain_api_key="", langchain_project="", db_encryption_key="",
            db_path=Path("unused"), max_cost_per_call_usd=2, max_retries_per_node=1,
            llm_timeout_seconds=120, llm_provider=provider, whisper_model_size="tiny",
            confidence_threshold=0.3, low_confidence_halt_ratio=0.8,
        )  # fmt: skip
        audio = AudioInput(audio_data=_silence(), filename="test.wav", call_id=call_id)
        with (
            self._models(given),
            patch("src.graph.workflow.run_transcription", return_value=transcript),
            tracing.run(
                "analyze_call", session_id=str(call_id), sink=self._keep,
                input={"size": len(audio.audio_data), "format": ".wav"},
            ) as root,
        ):  # fmt: skip
            result = compile_workflow(config).invoke({"audio_input": audio})
            root.output = _outcome(result)
        if intake := result.get("intake"):
            Path(intake.audio_path).unlink(missing_ok=True)

    @contextmanager
    def _models(self, given: dict[str, Any]) -> Iterator[None]:
        if self.live_model:
            yield
            return
        with (
            patch("src.agents.summarization.get_llm", return_value=_Script(given.get("summary"))),
            patch("src.agents.qa_scoring.get_llm", return_value=_Script(given.get("scores"))),
        ):
            yield


class _Script:
    """Stands in for a model and gives the answer written in the case."""

    def __init__(self, answer: dict[str, Any] | None) -> None:
        self.answer, self.shape = answer, None

    def with_structured_output(self, shape: Any) -> _Script:
        self.shape = shape
        return self

    def invoke(self, _: Any) -> Any:
        if self.answer is None:
            raise RuntimeError("This case expects no model call")
        return self.shape.model_validate(self.answer)


def _silence() -> bytes:
    import io
    import wave

    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(bytes(32000))
    return out.getvalue()


def run_all(
    cases: list[Case], ask: Ask | None = None, live_model: bool = False
) -> list[CaseResult]:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        harness = Harness(Path(folder), live_model)
        try:
            return [harness.run(c, ask) for c in cases]
        finally:
            harness.service.evals.store.close()
            harness.service.store.close()
