"""AI integrity report endpoints (invigilator / administrator only)."""
from __future__ import annotations

import json
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from database import get_db
from models import AIIntegrityReport, ExamSession, Examination, User
from report_agent.prompts import STYLES
from report_agent.service import generate_and_store
from routers.authentication import require_role

router = APIRouter(prefix="/reports", tags=["AI Integrity Reports"])
STAFF = ("invigilator", "administrator")


class AIReportResponse(BaseModel):
    session_id: int
    integrity_score: float
    risk_label: str
    score_source: str
    summary: str
    evidence_points: list[str]
    recommendation: str
    disclaimer: str = ("Indicators for human review, not proof of misconduct. "
                       "Decisions rest with the invigilator.")
    generation_method: str
    model_name: str | None
    language: str
    style: str
    validation_issues: list[str]
    generated_at: datetime


def _to_response(r: AIIntegrityReport) -> AIReportResponse:
    return AIReportResponse(
        session_id=r.session_id, integrity_score=r.integrity_score, risk_label=r.risk_label,
        score_source=r.score_source, summary=r.summary, evidence_points=json.loads(r.evidence_json),
        recommendation=r.recommendation, generation_method=r.generation_method,
        model_name=r.model_name, language=r.language, style=r.style,
        validation_issues=json.loads(r.validation_issues), generated_at=r.generated_at)


def _session(db: Session, session_id: int) -> ExamSession:
    rec = db.get(ExamSession, session_id)
    if not rec:
        raise HTTPException(404, "Exam session not found")
    return rec


def _check_report_access(db: Session, rec: ExamSession, user: User) -> None:
    if user.role == "administrator":
        return
    exam = db.get(Examination, rec.examination_id) if rec.examination_id else None
    if user.role != "invigilator" or exam is None or exam.created_by != user.id:
        raise HTTPException(403, "You can only access reports for examinations you created")


@router.post("/sessions/{session_id}/generate", response_model=AIReportResponse)
def generate_report(session_id: int, force: bool = False, language: str = Query("en", min_length=2, max_length=10),
                    style: str = Query("concise"), user: User = Depends(require_role(*STAFF)),
                    db: Session = Depends(get_db)):
    if style not in STYLES:
        raise HTTPException(422, f"style must be one of {sorted(STYLES)}")
    rec = _session(db, session_id)
    _check_report_access(db, rec, user)
    if rec.status != "submitted":
        raise HTTPException(409, "Reports are generated after the session has been submitted")
    return _to_response(generate_and_store(db, rec, language=language, style=style, force=force, user_id=user.id))


@router.get("/sessions/{session_id}", response_model=AIReportResponse)
def get_report(session_id: int, generate_if_missing: bool = True,
               user: User = Depends(require_role(*STAFF)), db: Session = Depends(get_db)):
    rec = _session(db, session_id)
    _check_report_access(db, rec, user)
    row = db.query(AIIntegrityReport).filter(AIIntegrityReport.session_id == session_id).first()
    if row is None:
        if not (generate_if_missing and rec.status == "submitted"):
            raise HTTPException(404, "No report exists for this session yet")
        row = generate_and_store(db, rec, user_id=user.id)
    return _to_response(row)


@router.get("", response_model=list[AIReportResponse])
def list_reports(examination_id: int | None = None, risk_label: str | None = Query(None, pattern="^(Low|Medium|High)$"),
                 user: User = Depends(require_role(*STAFF)), db: Session = Depends(get_db)):
    q = db.query(AIIntegrityReport)
    if user.role == "invigilator":
        q = q.join(ExamSession, ExamSession.id == AIIntegrityReport.session_id).join(
            Examination, Examination.id == ExamSession.examination_id
        ).filter(Examination.created_by == user.id)
    if examination_id is not None:
        q = q.join(ExamSession, ExamSession.id == AIIntegrityReport.session_id).filter(
            ExamSession.examination_id == examination_id)
    if risk_label:
        q = q.filter(AIIntegrityReport.risk_label == risk_label)
    return [_to_response(r) for r in q.order_by(AIIntegrityReport.generated_at.desc()).all()]
