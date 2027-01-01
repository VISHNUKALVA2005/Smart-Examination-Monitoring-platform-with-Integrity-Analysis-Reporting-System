"""LangChain-based AI Integrity Report Agent.

Pipeline (mirrors the six steps in the project design), built from LangChain
runnables so each step is inspectable and traceable:

  retrieve logs -> extract metrics -> get score -> package facts
      -> LLM summary (prompt | llm | parser) -> guardrail validation
      -> [retry once with feedback] -> [template fallback] -> assemble report

Design choices worth defending in the review:
  * Retrieval is deterministic code, not LLM tool-calls: the same session always
    yields the same facts, which is what an audit trail needs.
  * The LLM only does narrative synthesis; evidence points and the recommendation
    are generated deterministically, so the key facts cannot be hallucinated.
  * Output is validated (grounded numbers, no verdict language, correct score/label,
    language). If the LLM is missing, errors, or fails validation twice, a
    deterministic template summary is used and the method is recorded.
"""
from __future__ import annotations

import logging
from dataclasses import asdict, dataclass, field
from typing import Callable, Sequence

from langchain_core.output_parsers import StrOutputParser
from langchain_core.runnables import RunnableLambda

from detection_engine import ActivityEvent, SessionContext

from .facts import (DISCLAIMER, RECOMMENDATIONS, build_evidence_points, build_facts,
                    template_summary)
from .guardrails import clean_text, validate_summary
from .metrics import AlertRecord, SessionMetrics, compute_metrics
from .prompts import build_prompt
from .scoring import IntegrityScore, ScoreProvider, compute_integrity_score

logger = logging.getLogger(__name__)


@dataclass
class SessionBundle:
    """Everything the agent needs about one session (loaded by the service layer)."""
    context: SessionContext
    events: Sequence[ActivityEvent]
    alerts: Sequence[AlertRecord] = ()
    exam_title: str | None = None
    exam_duration_minutes: int | None = None
    submission_reason: str | None = None


@dataclass
class GeneratedReport:
    session_id: int
    integrity_score: float
    risk_label: str
    score_source: str
    summary: str
    evidence_points: list[str]
    recommendation: str
    disclaimer: str
    generation_method: str            # "llm" | "template_fallback" | "template"
    model_name: str | None
    language: str
    style: str
    validation_issues: list[str] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)
    facts: dict = field(default_factory=dict)


class IntegrityReportAgent:
    def __init__(self, llm=None, *, score_provider: ScoreProvider | None = None,
                 max_retries: int = 1, model_name: str | None = None):
        self.llm = llm
        self.score_provider: Callable[[SessionMetrics], IntegrityScore] = score_provider or compute_integrity_score
        self.max_retries = max_retries
        self.model_name = model_name or (getattr(llm, "model", None) or getattr(llm, "model_name", None)
                                         or (type(llm).__name__ if llm else None))
        self.pipeline = (
            RunnableLambda(self._extract_metrics)
            | RunnableLambda(self._retrieve_score)
            | RunnableLambda(self._package)
            | RunnableLambda(self._summarise)
            | RunnableLambda(self._assemble)
        )

    # ---- public API -------------------------------------------------------
    def run(self, bundle: SessionBundle, *, language: str = "en", style: str = "concise") -> GeneratedReport:
        return self.pipeline.invoke({"bundle": bundle, "language": language, "style": style})

    # ---- pipeline steps ---------------------------------------------------
    def _extract_metrics(self, st: dict) -> dict:
        b: SessionBundle = st["bundle"]
        st["metrics"] = compute_metrics(b.context, b.events, b.alerts, b.submission_reason)
        return st

    def _retrieve_score(self, st: dict) -> dict:
        st["score"] = self.score_provider(st["metrics"])
        return st

    def _package(self, st: dict) -> dict:
        b: SessionBundle = st["bundle"]
        st["facts"] = build_facts(st["metrics"], st["score"], b.exam_title, b.exam_duration_minutes)
        st["evidence"] = build_evidence_points(st["metrics"])
        return st

    def _summarise(self, st: dict) -> dict:
        m, s, facts = st["metrics"], st["score"], st["facts"]
        language, style = st["language"], st["style"]
        issues: list[str] = []
        st["method"], st["summary"] = "template", template_summary(m, s)

        if self.llm is None:
            st["issues"] = issues
            return st

        import json
        chain = build_prompt(style) | self.llm | StrOutputParser()
        feedback = ""
        for attempt in range(self.max_retries + 1):
            try:
                raw = chain.invoke({"facts": json.dumps(facts, indent=2), "language": language,
                                    "feedback": feedback})
            except Exception as exc:  # network, auth, rate-limit...
                logger.warning("LLM call failed for session %s: %s", m.session_id, exc)
                issues.append(f"llm_error: {type(exc).__name__}")
                break
            text = clean_text(raw)
            problems = validate_summary(text, facts, language)
            if not problems:
                st["method"], st["summary"] = "llm", text
                st["issues"] = issues
                return st
            issues.extend(f"attempt {attempt + 1}: {p}" for p in problems)
            feedback = ("Your previous draft was rejected: " + "; ".join(problems) +
                        ". Rewrite it and fix every problem.")
        st["method"] = "template_fallback"
        st["issues"] = issues
        return st

    def _assemble(self, st: dict) -> GeneratedReport:
        m: SessionMetrics = st["metrics"]
        s: IntegrityScore = st["score"]
        metrics_dict = asdict(m)
        return GeneratedReport(
            session_id=m.session_id, integrity_score=s.score, risk_label=s.risk_label,
            score_source=s.source, summary=st["summary"], evidence_points=st["evidence"],
            recommendation=RECOMMENDATIONS[s.risk_label], disclaimer=DISCLAIMER,
            generation_method=st["method"],
            model_name=self.model_name if st["method"] == "llm" else None,
            language=st["language"], style=st["style"], validation_issues=st["issues"],
            metrics=metrics_dict, facts=st["facts"],
        )
