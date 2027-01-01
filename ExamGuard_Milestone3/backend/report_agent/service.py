"""DB glue: load a session bundle, run the agent, persist the report."""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from detection_engine import ActivityEvent, SessionContext
from models import (AIIntegrityReport, ExamSession, Examination, SessionEvent,
                    SuspiciousEvent)

from .agent import GeneratedReport, IntegrityReportAgent, SessionBundle
from .llm import LLMConfigError, build_llm
from .metrics import AlertRecord

logger = logging.getLogger(__name__)
_AGENT: IntegrityReportAgent | None = None


def get_agent() -> IntegrityReportAgent:
    """Process-wide agent. Falls back to template-only if the LLM isn't configured."""
    global _AGENT
    if _AGENT is None:
        try:
            _AGENT = IntegrityReportAgent(build_llm())
        except LLMConfigError as exc:
            logger.warning("AI report LLM unavailable (%s); using template summaries", exc)
            _AGENT = IntegrityReportAgent(None)
    return _AGENT


def set_agent(agent: IntegrityReportAgent | None) -> None:  # for tests
    global _AGENT
    _AGENT = agent


def load_bundle(db: Session, exam_session: ExamSession) -> SessionBundle:
    rows = (db.query(SessionEvent).filter(SessionEvent.session_id == exam_session.id)
            .order_by(SessionEvent.occurred_at.asc(), SessionEvent.id.asc()).all())
    events = [ActivityEvent(r.event_type, r.occurred_at, r.id, r.description) for r in rows]
    alerts = [AlertRecord(a.rule_code, a.severity, a.explanation, a.observed_value,
                          a.threshold_value, a.metric_unit)
              for a in db.query(SuspiciousEvent).filter(SuspiciousEvent.session_id == exam_session.id)
              .order_by(SuspiciousEvent.detected_at.asc()).all()]
    exam = db.get(Examination, exam_session.examination_id) if exam_session.examination_id else None
    ctx = SessionContext(
        session_id=exam_session.id, user_id=exam_session.user_id,
        examination_id=exam_session.examination_id, status=exam_session.status,
        started_at=exam_session.started_at, paused_at=exam_session.paused_at,
        submitted_at=exam_session.submitted_at, evaluated_at=exam_session.submitted_at)
    return SessionBundle(ctx, events, alerts, exam.title if exam else None,
                         exam.duration_minutes if exam else None, exam_session.submission_reason)


def generate_and_store(db: Session, exam_session: ExamSession, *, language: str = "en",
                       style: str = "concise", force: bool = False,
                       user_id: int | None = None) -> AIIntegrityReport:
    existing = db.query(AIIntegrityReport).filter(AIIntegrityReport.session_id == exam_session.id).first()
    if existing and not force:
        return existing
    rep: GeneratedReport = get_agent().run(load_bundle(db, exam_session), language=language, style=style)
    row = existing or AIIntegrityReport(session_id=exam_session.id)
    row.integrity_score, row.risk_label, row.score_source = rep.integrity_score, rep.risk_label, rep.score_source
    row.summary, row.recommendation = rep.summary, rep.recommendation
    row.evidence_json = json.dumps(rep.evidence_points)
    row.metrics_json = json.dumps(rep.metrics, default=str)
    row.generation_method, row.model_name = rep.generation_method, rep.model_name
    row.language, row.style = rep.language, rep.style
    row.validation_issues = json.dumps(rep.validation_issues)
    row.generated_by = user_id
    row.generated_at = datetime.now(timezone.utc).replace(tzinfo=None)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def auto_generate_enabled() -> bool:
    return os.getenv("AI_REPORT_AUTO_GENERATE", "true").lower() in ("1", "true", "yes")


def generate_in_background(session_id: int) -> None:
    """Background task: own DB session, never raises (must not affect the candidate's submit)."""
    from database import SessionLocal
    db = SessionLocal()
    try:
        rec = db.get(ExamSession, session_id)
        if rec and rec.status == "submitted":
            generate_and_store(db, rec)
    except Exception:
        logger.exception("Background AI report generation failed for session %s", session_id)
        db.rollback()
    finally:
        db.close()
