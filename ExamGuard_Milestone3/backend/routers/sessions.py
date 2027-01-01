from datetime import datetime, timezone
from pathlib import Path
import base64
import cv2
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import func
from database import get_db
from face_utils import decode_base64_image, detect_face_presence
from models import ExamSession, SessionEvent, ExamAnswer, CandidateAnswer, ExaminationQuestion, Examination, User, SuspiciousEvent
from routers.authentication import get_current_user, require_role
from routers.detection import safe_evaluate_session
from schemas import WebcamCheckResponse
from pydantic import BaseModel, Field
router = APIRouter(prefix="/sessions", tags=["Exam Sessions"])
class BrowserEventRequest(BaseModel):
    event_type: str
    description: str = ""


class WebcamFrameRequest(BaseModel):
    image_data: str = Field(min_length=50, max_length=5_000_000)
def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)

def own_session(session_id: int, user: User, db: Session):
    record = db.query(ExamSession).filter(ExamSession.id == session_id, ExamSession.user_id == user.id).first()
    if not record:
        raise HTTPException(status_code=404, detail="Exam session not found")
    return record

def add_event(db, session_id, event_type, description):
    db.add(SessionEvent(session_id=session_id, event_type=event_type, description=description))


def queue_ai_integrity_report(background_tasks: BackgroundTasks, session_id: int) -> None:
    """Queue report generation after a submitted session without delaying submission."""
    try:
        from report_agent.service import auto_generate_enabled, generate_in_background
        if auto_generate_enabled():
            background_tasks.add_task(generate_in_background, session_id)
    except Exception:
        import logging
        logging.getLogger(__name__).exception(
            "Unable to queue AI integrity report for session %s", session_id
        )

AUTO_SUBMIT_REASONS = {
    "REPEATED_TAB_SWITCH": "Automatic submission: tab-switch threshold reached",
    "REPEATED_FULLSCREEN_EXIT": "Automatic submission: fullscreen-exit threshold reached",
    "FACE_ABSENCE": "Automatic submission: prolonged face absence threshold reached",
}


def auto_submit_if_critical(db, rec, alerts):
    """Submit an active exam when a configured critical monitoring rule triggers."""

    if rec.status != "in_progress":
        return None

    critical_alert = next(
        (
            alert for alert in alerts
            if alert.severity == "high"
            and alert.rule_code in AUTO_SUBMIT_REASONS
        ),
        None
    )

    if critical_alert is None:
        return None

    questions = db.query(ExaminationQuestion).filter(
        ExaminationQuestion.examination_id == rec.examination_id
    ).all()

    answers = db.query(CandidateAnswer).filter(
        CandidateAnswer.session_id == rec.id
    ).all()

    correct_answers = {
        question.id: question.correct_option
        for question in questions
    }

    score = sum(
        1 for answer in answers
        if correct_answers.get(answer.question_id) == answer.selected_option
    )

    reason = AUTO_SUBMIT_REASONS[critical_alert.rule_code]

    rec.status = "submitted"
    rec.submitted_at = now()
    rec.submission_reason = reason

    add_event(
        db,
        rec.id,
        "SESSION_SUBMITTED",
        reason
    )

    db.commit()
    db.refresh(rec)

    return {
        "auto_submitted": True,
        "submission_reason": reason,
        "score": score,
        "answered": len(answers),
        "total_questions": len(questions),
        "total_marks": len(questions),
    }

@router.post("/{session_id}/events")
def log_browser_event(
    session_id: int,
    event: BrowserEventRequest,
    background_tasks: BackgroundTasks,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    exam_session = own_session(session_id, user, db)

    if exam_session.status != "in_progress":
        raise HTTPException(
            status_code=400,
            detail="Events can only be logged during an active exam."
        )

    allowed_events = {
        "TAB_SWITCH",
        "FOCUS_LOST",
        "FOCUS_GAINED",
        "USER_INTERACTION",
        "PAGE_LEAVE",
        "PAGE_RETURN",
        "FACE_DETECTED",
        "FACE_ABSENT",
        "FULLSCREEN_EXIT",
    }

    if event.event_type not in allowed_events:
        raise HTTPException(
            status_code=400,
            detail="Invalid browser event type."
        )

    add_event(
        db,
        session_id,
        event.event_type,
        event.description[:500]
    )

    db.commit()

    alerts = safe_evaluate_session(db, exam_session)
    auto_submission = auto_submit_if_critical(
        db,
        exam_session,
        alerts
    )
    if auto_submission:
        queue_ai_integrity_report(background_tasks, exam_session.id)

    return {
        "message": "Browser event logged successfully",
        "auto_submitted": bool(auto_submission),
        "submission": auto_submission,
    }


@router.post("/{session_id}/webcam-check", response_model=WebcamCheckResponse)
def process_webcam_frame(
    session_id: int,
    payload: WebcamFrameRequest,
    background_tasks: BackgroundTasks,
    user: User = Depends(require_role("candidate")),
    db: Session = Depends(get_db),
):
    """Run OpenCV face presence detection (not identity verification) on a frame."""
    exam_session = own_session(session_id, user, db)

    if exam_session.status != "in_progress":
        raise HTTPException(
            status_code=400,
            detail="Webcam monitoring frames can only be processed during an active exam.",
        )

    try:
        frame = decode_base64_image(payload.image_data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    presence = detect_face_presence(frame)
    face_detected = presence["face_detected"]
    faces_detected = presence["faces_detected"]

    event_type = "FACE_DETECTED" if face_detected else "FACE_ABSENT"
    description = (
        f"Face presence detected during examination ({faces_detected} face(s); presence check only)"
        if face_detected
        else "No face presence detected in webcam frame during examination"
    )

    # Preserve a timestamped evidence frame for each no-face sample. These
    # captures are accessible only through the authenticated session endpoint.
    if not face_detected:
        try:
            evidence_dir = Path(__file__).resolve().parents[1] / "uploads" / "face_absence" / f"session_{session_id}"
            evidence_dir.mkdir(parents=True, exist_ok=True)
            ok, encoded = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 78])
            if ok:
                stamp = now().strftime("%Y%m%d_%H%M%S_%f")
                filename = f"face_absent_{stamp}.jpg"
                (evidence_dir / filename).write_bytes(encoded.tobytes())
                description += f" [evidence:{filename}]"
        except Exception:
            import logging
            logging.getLogger(__name__).exception("Unable to save face-absence evidence for session %s", session_id)

    add_event(db, session_id, event_type, description)
    db.commit()

    alerts = safe_evaluate_session(db, exam_session)
    auto_submission = auto_submit_if_critical(
        db,
        exam_session,
        alerts
    )
    if auto_submission:
        queue_ai_integrity_report(background_tasks, exam_session.id)

    return WebcamCheckResponse(
        event_type=event_type,
        face_detected=face_detected,
        faces_detected=faces_detected,
        detection_method=presence["detection_method"],
        note="OpenCV Haar Cascade checks face presence only; it does not verify candidate identity.",
        auto_submitted=bool(auto_submission),
        submission_reason=(
            auto_submission["submission_reason"]
            if auto_submission else None
        ),
    )
@router.post("/start")
def start_session(exam_id: int | None = None, user: User = Depends(require_role("candidate")), db: Session = Depends(get_db)):
    active = db.query(ExamSession).filter(ExamSession.user_id == user.id, ExamSession.status.in_(["in_progress", "paused"])).first()
    if active:
        raise HTTPException(status_code=409, detail="You already have an unfinished exam session")
    rec = ExamSession(user_id=user.id, examination_id=exam_id, status="in_progress", started_at=now())
    db.add(rec); db.flush(); add_event(db, rec.id, "SESSION_STARTED", "Candidate started the examination")
    db.commit(); db.refresh(rec)
    return {"id": rec.id, "status": rec.status, "started_at": rec.started_at}

@router.post("/{session_id}/pause")
def pause_session(session_id: int, user: User = Depends(require_role("candidate")), db: Session = Depends(get_db)):
    rec = own_session(session_id, user, db)
    if rec.status != "in_progress": raise HTTPException(status_code=409, detail="Only an in-progress session can be paused")
    rec.status = "paused"; rec.paused_at = now(); add_event(db, rec.id, "SESSION_PAUSED", "Candidate paused the examination")
    db.commit(); return {"id": rec.id, "status": rec.status}

@router.post("/{session_id}/resume")
def resume_session(session_id: int, user: User = Depends(require_role("candidate")), db: Session = Depends(get_db)):
    rec = own_session(session_id, user, db)
    if rec.status != "paused": raise HTTPException(status_code=409, detail="Only a paused session can be resumed")
    rec.status = "in_progress"; rec.paused_at = None; add_event(db, rec.id, "SESSION_RESUMED", "Candidate resumed the examination")
    db.commit(); return {"id": rec.id, "status": rec.status}


@router.post("/{session_id}/submit")
def submit_session(
    session_id: int,
    background_tasks: BackgroundTasks,
    user: User = Depends(require_role("candidate")),
    db: Session = Depends(get_db)
):
    rec = own_session(session_id, user, db)

    if rec.status not in ("in_progress", "paused"):
        raise HTTPException(
            status_code=409,
            detail="This session cannot be submitted"
        )

    if not rec.examination_id:
        raise HTTPException(
            status_code=400,
            detail="No examination is linked to this session"
        )

    questions = db.query(ExaminationQuestion).filter(
        ExaminationQuestion.examination_id == rec.examination_id
    ).all()

    answers = db.query(CandidateAnswer).filter(
        CandidateAnswer.session_id == rec.id
    ).all()

    correct_answers = {
        q.id: q.correct_option for q in questions
    }

    score = sum(
        1 for answer in answers
        if correct_answers.get(answer.question_id) == answer.selected_option
    )

    answered = len(answers)
    total_questions = len(questions)

    rec.status = "submitted"
    rec.submitted_at = now()

    add_event(
        db,
        rec.id,
        "SESSION_SUBMITTED",
        "Candidate submitted the examination"
    )

    db.commit()
    safe_evaluate_session(db, rec, evaluated_at=rec.submitted_at)
    queue_ai_integrity_report(background_tasks, rec.id)

    return {
        "id": rec.id,
        "status": rec.status,
        "submitted_at": rec.submitted_at,
        "answered": answered,
        "total_questions": total_questions,
        "score": score,
        "total_marks": total_questions
    }


@router.get("/active")
def get_active_session(
    user: User = Depends(require_role("candidate")),
    db: Session = Depends(get_db)
):
    record = (
        db.query(ExamSession)
        .filter(
            ExamSession.user_id == user.id,
            ExamSession.status.in_(["in_progress", "paused"])
        )
        .order_by(ExamSession.id.desc())
        .first()
    )

    if not record:
        return {"active": False}

    if not record.examination_id:
        return {
            "active": False,
            "message": "An unfinished session without an examination was found."
        }

    exam = db.query(Examination).filter(
        Examination.id == record.examination_id
    ).first()

    if not exam:
        raise HTTPException(status_code=404, detail="Examination not found")

    questions = db.query(ExaminationQuestion).filter(
        ExaminationQuestion.examination_id == exam.id
    ).all()

    saved_answers = db.query(CandidateAnswer).filter(
        CandidateAnswer.session_id == record.id
    ).all()

    return {
        "active": True,
        "session_id": record.id,
        "status": record.status,
        "started_at": record.started_at,
        "paused_at": record.paused_at,
        "exam": {
            "id": exam.id,
            "title": exam.title,
            "description": exam.description,
            "duration_minutes": exam.duration_minutes,
            "total_marks": len(questions),
            "questions": [
                {
                    "id": q.id,
                    "question_text": q.question_text,
                    "options": {
                        "A": q.option_a,
                        "B": q.option_b,
                        "C": q.option_c,
                        "D": q.option_d
                    }
                }
                for q in questions
            ]
        },
        "answers": {
            str(answer.question_id): answer.selected_option
            for answer in saved_answers
        }
    }


@router.get("/monitoring")
def monitoring_sessions(
    user: User = Depends(require_role("invigilator", "administrator")),
    db: Session = Depends(get_db),
):
    """Return current and recent candidate sessions for the invigilator console."""
    records = (
        db.query(ExamSession)
        .filter(ExamSession.status.in_(["in_progress", "paused"]))
        .order_by(ExamSession.started_at.desc(), ExamSession.id.desc())
        .all()
    )
    output = []
    for record in records:
        candidate = db.query(User).filter(User.id == record.user_id).first()
        exam = (
            db.query(Examination).filter(Examination.id == record.examination_id).first()
            if record.examination_id else None
        )
        latest_events = (
            db.query(SessionEvent)
            .filter(SessionEvent.session_id == record.id)
            .order_by(SessionEvent.occurred_at.desc(), SessionEvent.id.desc())
            .limit(8)
            .all()
        )
        event_counts = dict(
            db.query(SessionEvent.event_type, func.count(SessionEvent.id))
            .filter(SessionEvent.session_id == record.id)
            .group_by(SessionEvent.event_type)
            .all()
        )
        alerts = (
            db.query(SuspiciousEvent)
            .filter(SuspiciousEvent.session_id == record.id)
            .order_by(SuspiciousEvent.detected_at.desc())
            .all()
        )
        output.append({
            "session_id": record.id,
            "status": record.status,
            "started_at": record.started_at,
            "candidate_name": candidate.full_name if candidate else "Unknown candidate",
            "candidate_email": candidate.email if candidate else None,
            "exam_title": exam.title if exam else "Unlinked examination",
            "examination_id": record.examination_id,
            "latest_events": [
                {
                    "event_type": event.event_type,
                    "description": event.description,
                    "occurred_at": event.occurred_at,
                }
                for event in latest_events
            ],
            "alerts_count": len(alerts),
            "tab_switch_count": event_counts.get("TAB_SWITCH", 0),
            "focus_loss_count": event_counts.get("FOCUS_LOST", 0),
            "fullscreen_exit_count": event_counts.get("FULLSCREEN_EXIT", 0),
            "face_absent_count": event_counts.get("FACE_ABSENT", 0),
            "face_detected_count": event_counts.get("FACE_DETECTED", 0),
            "highest_severity": (
                "high" if any(a.severity == "high" for a in alerts)
                else "medium" if any(a.severity == "medium" for a in alerts)
                else "low" if alerts else None
            ),
        })
    return output


@router.get("/examinations/{exam_id}/history")
def examination_session_history(
    exam_id: int,
    user: User = Depends(require_role("invigilator", "administrator")),
    db: Session = Depends(get_db),
):
    """Return candidate session summaries and event timelines for one managed exam."""
    exam = db.query(Examination).filter(Examination.id == exam_id).first()
    if not exam:
        raise HTTPException(status_code=404, detail="Examination not found")
    if user.role != "administrator" and exam.created_by != user.id:
        raise HTTPException(status_code=403, detail="You can only review examinations you created")

    records = (
        db.query(ExamSession)
        .filter(ExamSession.examination_id == exam_id)
        .order_by(ExamSession.started_at.desc(), ExamSession.id.desc())
        .all()
    )
    results = []
    for record in records:
        candidate = db.query(User).filter(User.id == record.user_id).first()
        events = (
            db.query(SessionEvent)
            .filter(SessionEvent.session_id == record.id)
            .order_by(SessionEvent.occurred_at.asc(), SessionEvent.id.asc())
            .all()
        )
        alerts = (
            db.query(SuspiciousEvent)
            .filter(SuspiciousEvent.session_id == record.id)
            .order_by(SuspiciousEvent.detected_at.asc(), SuspiciousEvent.id.asc())
            .all()
        )
        answers_count = db.query(CandidateAnswer).filter(
            CandidateAnswer.session_id == record.id
        ).count()
        event_counts = {}
        for event in events:
            event_counts[event.event_type] = event_counts.get(event.event_type, 0) + 1
        results.append({
            "session_id": record.id,
            "candidate_name": candidate.full_name if candidate else "Unknown candidate",
            "candidate_email": candidate.email if candidate else None,
            "status": record.status,
            "started_at": record.started_at,
            "paused_at": record.paused_at,
            "submitted_at": record.submitted_at,
            "submission_reason": record.submission_reason,
            "answers_saved": answers_count,
            "event_counts": event_counts,
            "alerts": [
                {
                    "rule_code": alert.rule_code,
                    "severity": alert.severity,
                    "detected_at": alert.detected_at,
                    "explanation": alert.explanation,
                }
                for alert in alerts
            ],
            "events": [
                {
                    "event_type": event.event_type,
                    "description": event.description,
                    "occurred_at": event.occurred_at,
                }
                for event in events
            ],
        })
    return {"exam_id": exam.id, "exam_title": exam.title, "sessions": results}


@router.get("/mine")
def my_sessions(
    user: User = Depends(require_role("candidate")),
    db: Session = Depends(get_db)
):
    records = (
        db.query(ExamSession)
        .filter(ExamSession.user_id == user.id)
        .order_by(ExamSession.id.desc())
        .all()
    )

    results = []

    for record in records:
        exam = None
        questions = []
        answers = []

        if record.examination_id:
            exam = db.query(Examination).filter(
                Examination.id == record.examination_id
            ).first()

            questions = db.query(ExaminationQuestion).filter(
                ExaminationQuestion.examination_id == record.examination_id
            ).all()

            answers = db.query(CandidateAnswer).filter(
                CandidateAnswer.session_id == record.id
            ).all()

        correct_options = {
            question.id: question.correct_option
            for question in questions
        }

        score = sum(
            1 for answer in answers
            if correct_options.get(answer.question_id) == answer.selected_option
        )

        results.append({
            "id": record.id,
            "status": record.status,
            "started_at": record.started_at,
            "paused_at": record.paused_at,
            "submitted_at": record.submitted_at,
            "exam_title": exam.title if exam else "Previous examination",
            "score": score if record.status == "submitted" else None,
            "total_marks": len(questions),
            "answered": len(answers),
            "total_questions": len(questions)
        })

    return results

@router.get("/{session_id}/face-evidence")
def face_absence_evidence(
    session_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return authenticated, timestamped webcam frames captured when no face was detected."""
    rec = db.query(ExamSession).filter(ExamSession.id == session_id).first()
    if not rec:
        raise HTTPException(status_code=404, detail="Exam session not found")
    if user.role == "candidate" and rec.user_id != user.id:
        raise HTTPException(status_code=404, detail="Exam session not found")
    if user.role == "invigilator":
        exam = db.query(Examination).filter(Examination.id == rec.examination_id).first()
        if not exam or exam.created_by != user.id:
            raise HTTPException(status_code=403, detail="You can only review sessions for examinations you created")
    evidence_dir = Path(__file__).resolve().parents[1] / "uploads" / "face_absence" / f"session_{session_id}"
    if not evidence_dir.exists():
        return []
    results = []
    for path in sorted(evidence_dir.glob("face_absent_*.jpg"))[-30:]:
        try:
            encoded = base64.b64encode(path.read_bytes()).decode("ascii")
            stamp = path.stem.replace("face_absent_", "").replace("_", " ")
            results.append({
                "filename": path.name,
                "captured_at": stamp,
                "data_url": "data:image/jpeg;base64," + encoded,
            })
        except OSError:
            continue
    return results


@router.get("/{session_id}/face-intervals")
def face_absence_intervals(
    session_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rec = db.query(ExamSession).filter(ExamSession.id == session_id).first()
    if not rec or (user.role == "candidate" and rec.user_id != user.id):
        raise HTTPException(status_code=404, detail="Exam session not found")

    records = (
        db.query(SessionEvent)
        .filter(
            SessionEvent.session_id == session_id,
            SessionEvent.event_type.in_(["FACE_ABSENT", "FACE_DETECTED", "SESSION_PAUSED", "SESSION_SUBMITTED"]),
        )
        .order_by(SessionEvent.occurred_at.asc(), SessionEvent.id.asc())
        .all()
    )
    intervals = []
    absence_start = None
    for event in records:
        if event.event_type == "FACE_ABSENT" and absence_start is None:
            absence_start = event.occurred_at
        elif event.event_type in {"FACE_DETECTED", "SESSION_PAUSED", "SESSION_SUBMITTED"} and absence_start is not None:
            end_at = event.occurred_at
            intervals.append({
                "start_at": absence_start,
                "end_at": end_at,
                "duration_seconds": max(0, round((end_at - absence_start).total_seconds(), 2)),
                "closed_by": event.event_type,
            })
            absence_start = None

    if absence_start is not None:
        end_at = rec.submitted_at or (now() if rec.status == "in_progress" else rec.paused_at)
        if end_at and end_at >= absence_start:
            intervals.append({
                "start_at": absence_start,
                "end_at": end_at,
                "duration_seconds": round((end_at - absence_start).total_seconds(), 2),
                "closed_by": "SESSION_CURRENT_STATE",
            })
        else:
            intervals.append({
                "start_at": absence_start,
                "end_at": None,
                "duration_seconds": None,
                "closed_by": "OPEN",
            })
    return intervals


@router.get("/{session_id}/events")
def session_events(session_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rec = db.query(ExamSession).filter(ExamSession.id == session_id).first()
    if not rec or (user.role == "candidate" and rec.user_id != user.id): raise HTTPException(status_code=404, detail="Exam session not found")
    events = db.query(SessionEvent).filter(SessionEvent.session_id == session_id).order_by(SessionEvent.id.asc()).all()
    return [{"id": e.id, "event_type": e.event_type, "description": e.description, "occurred_at": e.occurred_at} for e in events]
