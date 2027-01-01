"""FastAPI router for configurable detection thresholds and suspicious events."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from database import get_db
from detection_engine import (
    ActivityEvent,
    DetectionConfig as EngineConfig,
    SessionContext,
    evaluate_session_events,
    normalize_utc,
)
from models import (
    DetectionConfig,
    ExamSession,
    Examination,
    SessionEvent,
    SuspiciousEvent,
    User,
)
from routers.authentication import require_role
from schemas import (
    EvaluationSummaryResponse,
    SuspiciousEventResponse,
    ThresholdConfigResponse,
    ThresholdConfigUpdate,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/detection", tags=["Suspicious Event Detection"])


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def get_or_create_threshold_config(db: Session) -> DetectionConfig:
    """Fetch the active DetectionConfig row, creating defaults if none exist."""
    config = db.query(DetectionConfig).order_by(DetectionConfig.id.asc()).first()
    if config is None:
        config = DetectionConfig()
        db.add(config)
        db.commit()
        db.refresh(config)
    return config


def to_engine_config(record: DetectionConfig) -> EngineConfig:
    """Convert a DB DetectionConfig row into an immutable engine config."""
    return EngineConfig(
        tab_switch_medium=record.tab_switch_medium,
        tab_switch_high=record.tab_switch_high,
        tab_switch_medium_severity=record.tab_switch_medium_severity,
        tab_switch_high_severity=record.tab_switch_high_severity,
        fullscreen_exit_high=record.fullscreen_exit_high,
        fullscreen_exit_high_severity=record.fullscreen_exit_high_severity,
        focus_loss_medium=record.focus_loss_medium,
        focus_loss_high=record.focus_loss_high,
        focus_loss_duration_medium_sec=record.focus_loss_duration_medium_sec,
        focus_loss_duration_high_sec=record.focus_loss_duration_high_sec,
        focus_loss_medium_severity=record.focus_loss_medium_severity,
        focus_loss_high_severity=record.focus_loss_high_severity,
        page_leave_low=record.page_leave_low,
        page_leave_high=record.page_leave_high,
        page_leave_duration_medium_sec=record.page_leave_duration_medium_sec,
        page_leave_duration_high_sec=record.page_leave_duration_high_sec,
        page_leave_low_severity=record.page_leave_low_severity,
        page_leave_medium_severity=record.page_leave_medium_severity,
        page_leave_high_severity=record.page_leave_high_severity,
        face_absence_medium_sec=record.face_absence_medium_sec,
        face_absence_high_sec=record.face_absence_high_sec,
        face_absence_medium_severity=record.face_absence_medium_severity,
        face_absence_high_severity=record.face_absence_high_severity,
        inactivity_low_sec=record.inactivity_low_sec,
        inactivity_medium_sec=record.inactivity_medium_sec,
        inactivity_low_severity=record.inactivity_low_severity,
        inactivity_medium_severity=record.inactivity_medium_severity,
        repeated_suspicious_medium=record.repeated_suspicious_medium,
        repeated_suspicious_high=record.repeated_suspicious_high,
        repeated_suspicious_medium_severity=record.repeated_suspicious_medium_severity,
        repeated_suspicious_high_severity=record.repeated_suspicious_high_severity,
    )


def evaluate_and_persist_session(
    db: Session,
    exam_session: ExamSession,
    evaluated_at: datetime | None = None,
) -> tuple[int, list[SuspiciousEvent]]:
    """Run rule evaluation on a session's SessionEvent rows and upsert alerts."""
    db_config = get_or_create_threshold_config(db)
    engine_config = to_engine_config(db_config)

    raw_events = (
        db.query(SessionEvent)
        .filter(SessionEvent.session_id == exam_session.id)
        .order_by(SessionEvent.occurred_at.asc(), SessionEvent.id.asc())
        .all()
    )

    activity_events = [
        ActivityEvent(
            event_id=ev.id,
            event_type=ev.event_type,
            description=ev.description,
            occurred_at=ev.occurred_at,
        )
        for ev in raw_events
    ]

    effective_eval_time = normalize_utc(evaluated_at)
    if effective_eval_time is None and exam_session.status == "in_progress":
        effective_eval_time = _utc_now_naive()

    context = SessionContext(
        session_id=exam_session.id,
        user_id=exam_session.user_id,
        examination_id=exam_session.examination_id,
        status=exam_session.status,
        started_at=exam_session.started_at,
        paused_at=exam_session.paused_at,
        submitted_at=exam_session.submitted_at,
        evaluated_at=effective_eval_time,
    )

    results = evaluate_session_events(context, activity_events, engine_config)
    persisted: list[SuspiciousEvent] = []

    for res in results:
        existing = (
            db.query(SuspiciousEvent)
            .filter(SuspiciousEvent.dedup_key == res.dedup_key)
            .first()
        )
        if existing is None:
            record = SuspiciousEvent(
                user_id=res.user_id,
                examination_id=res.examination_id,
                session_id=res.session_id,
                rule_code=res.rule_code,
                event_type=res.event_type,
                observed_value=res.observed_value,
                threshold_value=res.threshold_value,
                metric_unit=res.metric_unit,
                severity=res.severity,
                explanation=res.explanation,
                dedup_key=res.dedup_key,
                detected_at=res.detected_at,
            )
            db.add(record)
            persisted.append(record)
        else:
            changed = (
                existing.observed_value != res.observed_value
                or existing.threshold_value != res.threshold_value
                or existing.severity != res.severity
                or existing.explanation != res.explanation
            )
            if changed:
                existing.observed_value = res.observed_value
                existing.threshold_value = res.threshold_value
                existing.severity = res.severity
                existing.explanation = res.explanation
                existing.detected_at = res.detected_at
            persisted.append(existing)

    db.commit()
    for item in persisted:
        db.refresh(item)

    return len(raw_events), persisted


def safe_evaluate_session(
    db: Session,
    exam_session: ExamSession,
    evaluated_at: datetime | None = None,
) -> list[SuspiciousEvent]:
    """Run detection safely and return the persisted alerts."""
    try:
        _, alerts = evaluate_and_persist_session(
            db,
            exam_session,
            evaluated_at=evaluated_at,
        )
        return alerts

    except SQLAlchemyError as exc:
        db.rollback()
        logger.warning(
            "Detection evaluation skipped for session %s: %s",
            exam_session.id,
            exc,
        )

    except Exception as exc:
        db.rollback()
        logger.warning(
            "Detection evaluation failed for session %s: %s",
            exam_session.id,
            exc,
        )

    return []


def _serialize_events(db: Session, records: list[SuspiciousEvent]) -> list[SuspiciousEventResponse]:
    if not records:
        return []

    user_ids = {rec.user_id for rec in records}
    exam_ids = {rec.examination_id for rec in records if rec.examination_id is not None}

    users = {
        u.id: u
        for u in db.query(User).filter(User.id.in_(user_ids)).all()
    }
    exams = (
        {
            e.id: e
            for e in db.query(Examination).filter(Examination.id.in_(exam_ids)).all()
        }
        if exam_ids
        else {}
    )

    output: list[SuspiciousEventResponse] = []
    for rec in records:
        student = users.get(rec.user_id)
        exam = exams.get(rec.examination_id) if rec.examination_id else None
        output.append(
            SuspiciousEventResponse(
                id=rec.id,
                user_id=rec.user_id,
                student_name=student.full_name if student else None,
                student_email=student.email if student else None,
                examination_id=rec.examination_id,
                examination_title=exam.title if exam else None,
                session_id=rec.session_id,
                rule_code=rec.rule_code,
                event_type=rec.event_type,
                observed_value=rec.observed_value,
                threshold_value=rec.threshold_value,
                metric_unit=rec.metric_unit,
                severity=rec.severity,
                explanation=rec.explanation,
                detected_at=rec.detected_at,
            )
        )
    return output


@router.get("/thresholds", response_model=ThresholdConfigResponse)
def get_thresholds(
    user: User = Depends(require_role("invigilator", "administrator")),
    db: Session = Depends(get_db),
):
    return get_or_create_threshold_config(db)


@router.put("/thresholds", response_model=ThresholdConfigResponse)
def update_thresholds(
    payload: ThresholdConfigUpdate,
    user: User = Depends(require_role("administrator")),
    db: Session = Depends(get_db),
):
    config = get_or_create_threshold_config(db)
    for field_name, value in payload.model_dump().items():
        setattr(config, field_name, value)
    config.updated_by = user.id
    config.updated_at = _utc_now_naive()
    db.commit()
    db.refresh(config)
    return config


@router.post(
    "/sessions/{session_id}/evaluate",
    response_model=EvaluationSummaryResponse,
)
def evaluate_session_endpoint(
    session_id: int,
    user: User = Depends(require_role("invigilator", "administrator")),
    db: Session = Depends(get_db),
):
    exam_session = db.query(ExamSession).filter(ExamSession.id == session_id).first()
    if not exam_session:
        raise HTTPException(status_code=404, detail="Exam session not found")

    evaluated_count, alerts = evaluate_and_persist_session(db, exam_session)
    return EvaluationSummaryResponse(
        session_id=exam_session.id,
        evaluated_events=evaluated_count,
        triggered_count=len(alerts),
        alerts=_serialize_events(db, alerts),
    )


@router.get("/events", response_model=list[SuspiciousEventResponse])
def list_suspicious_events(
    session_id: int | None = Query(default=None),
    examination_id: int | None = Query(default=None),
    severity: str | None = Query(default=None, pattern="^(low|medium|high)$"),
    event_type: str | None = Query(default=None),
    user: User = Depends(require_role("invigilator", "administrator")),
    db: Session = Depends(get_db),
):
    query = db.query(SuspiciousEvent)
    if session_id is not None:
        query = query.filter(SuspiciousEvent.session_id == session_id)
    if examination_id is not None:
        query = query.filter(SuspiciousEvent.examination_id == examination_id)
    if severity is not None:
        query = query.filter(SuspiciousEvent.severity == severity)
    if event_type is not None:
        query = query.filter(SuspiciousEvent.event_type == event_type.strip().upper())

    records = query.order_by(SuspiciousEvent.detected_at.desc(), SuspiciousEvent.id.desc()).all()
    return _serialize_events(db, records)


@router.get(
    "/sessions/{session_id}/events",
    response_model=list[SuspiciousEventResponse],
)
def list_session_suspicious_events(
    session_id: int,
    user: User = Depends(require_role("invigilator", "administrator")),
    db: Session = Depends(get_db),
):
    exam_session = db.query(ExamSession).filter(ExamSession.id == session_id).first()
    if not exam_session:
        raise HTTPException(status_code=404, detail="Exam session not found")

    records = (
        db.query(SuspiciousEvent)
        .filter(SuspiciousEvent.session_id == session_id)
        .order_by(SuspiciousEvent.detected_at.desc(), SuspiciousEvent.id.desc())
        .all()
    )
    return _serialize_events(db, records)
