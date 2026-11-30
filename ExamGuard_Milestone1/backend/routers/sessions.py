from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from database import get_db
from face_utils import decode_base64_image, detect_face_presence
from models import ExamSession, SessionEvent, ExamAnswer, CandidateAnswer, ExaminationQuestion, Examination, User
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
@router.post("/{session_id}/events")
def log_browser_event(
    session_id: int,
    event: BrowserEventRequest,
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
    safe_evaluate_session(db, exam_session)

    return {"message": "Browser event logged successfully"}


@router.post("/{session_id}/webcam-check", response_model=WebcamCheckResponse)
def process_webcam_frame(
    session_id: int,
    payload: WebcamFrameRequest,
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

    add_event(db, session_id, event_type, description)
    db.commit()
    safe_evaluate_session(db, exam_session)

    return WebcamCheckResponse(
        event_type=event_type,
        face_detected=face_detected,
        faces_detected=faces_detected,
        detection_method=presence["detection_method"],
        note="OpenCV Haar Cascade checks face presence only; it does not verify candidate identity.",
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

@router.get("/{session_id}/events")
def session_events(session_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rec = db.query(ExamSession).filter(ExamSession.id == session_id).first()
    if not rec or (user.role == "candidate" and rec.user_id != user.id): raise HTTPException(status_code=404, detail="Exam session not found")
    events = db.query(SessionEvent).filter(SessionEvent.session_id == session_id).order_by(SessionEvent.id.asc()).all()
    return [{"id": e.id, "event_type": e.event_type, "description": e.description, "occurred_at": e.occurred_at} for e in events]
