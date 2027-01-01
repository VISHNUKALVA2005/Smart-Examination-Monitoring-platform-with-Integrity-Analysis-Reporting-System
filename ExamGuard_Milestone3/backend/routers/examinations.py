from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import get_db
from models import Examination, ExaminationQuestion, ExamSession, CandidateAnswer, User
from routers.authentication import require_role

router = APIRouter(prefix="/examinations", tags=["Examinations"])


class QuestionIn(BaseModel):
    question_text: str = Field(min_length=5, max_length=5000)
    option_a: str = Field(min_length=1, max_length=2000)
    option_b: str = Field(min_length=1, max_length=2000)
    option_c: str = Field(min_length=1, max_length=2000)
    option_d: str = Field(min_length=1, max_length=2000)
    correct_option: str = Field(pattern="^[ABCD]$")


class ExamIn(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(default="", max_length=5000)
    duration_minutes: int = Field(ge=1, le=180)
    questions: list[QuestionIn] = Field(min_length=1, max_length=50)


class QuestionEditIn(QuestionIn):
    id: int | None = None


class ExamEditIn(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(default="", max_length=5000)
    duration_minutes: int = Field(ge=1, le=180)
    questions: list[QuestionEditIn] = Field(min_length=1, max_length=50)


def pack(exam: Examination, include_answers: bool = False):
    questions = []
    for question in exam.questions:
        item = {
            "id": question.id,
            "question_text": question.question_text,
            "options": {
                "A": question.option_a,
                "B": question.option_b,
                "C": question.option_c,
                "D": question.option_d,
            },
        }
        if include_answers:
            item["correct_option"] = question.correct_option
        questions.append(item)
    return {
        "id": exam.id,
        "title": exam.title,
        "description": exam.description,
        "duration_minutes": exam.duration_minutes,
        "questions": questions,
        "total_marks": len(questions),
    }


def get_exam_or_404(exam_id: int, db: Session) -> Examination:
    exam = db.query(Examination).filter(Examination.id == exam_id).first()
    if not exam:
        raise HTTPException(status_code=404, detail="Examination not found")
    return exam


def ensure_exam_manager(exam: Examination, user: User):
    if user.role != "administrator" and exam.created_by != user.id:
        raise HTTPException(status_code=403, detail="You can only manage examinations you created")


@router.post("")
def create_exam(
    data: ExamIn,
    user: User = Depends(require_role("invigilator", "administrator")),
    db: Session = Depends(get_db),
):
    exam = Examination(
        title=data.title,
        description=data.description,
        duration_minutes=data.duration_minutes,
        created_by=user.id,
        is_published=True,
    )
    db.add(exam)
    db.flush()
    for question in data.questions:
        db.add(ExaminationQuestion(examination_id=exam.id, **question.model_dump()))
    db.commit()
    db.refresh(exam)
    return pack(exam)


@router.get("")
def list_exams(
    user: User = Depends(require_role("candidate", "invigilator", "administrator")),
    db: Session = Depends(get_db),
):
    query = db.query(Examination).filter(Examination.is_published.is_(True))
    if user.role == "invigilator":
        query = query.filter(Examination.created_by == user.id)
    exams = query.order_by(Examination.id.desc()).all()
    # Correct answers are intentionally never included in this candidate-safe list.
    return [pack(exam) for exam in exams]


@router.get("/{exam_id}")
def get_exam(
    exam_id: int,
    user: User = Depends(require_role("candidate", "invigilator", "administrator")),
    db: Session = Depends(get_db),
):
    exam = get_exam_or_404(exam_id, db)
    if not exam.is_published:
        raise HTTPException(status_code=404, detail="Examination not found")
    return pack(exam)


@router.get("/{exam_id}/manage")
def get_exam_for_management(
    exam_id: int,
    user: User = Depends(require_role("invigilator", "administrator")),
    db: Session = Depends(get_db),
):
    exam = get_exam_or_404(exam_id, db)
    ensure_exam_manager(exam, user)
    session_count = db.query(ExamSession).filter(ExamSession.examination_id == exam_id).count()
    result = pack(exam, include_answers=True)
    result["can_edit"] = session_count == 0
    result["session_count"] = session_count
    return result


@router.put("/{exam_id}")
def update_exam(
    exam_id: int,
    data: ExamEditIn,
    user: User = Depends(require_role("invigilator", "administrator")),
    db: Session = Depends(get_db),
):
    exam = get_exam_or_404(exam_id, db)
    ensure_exam_manager(exam, user)

    # Editing is locked once any candidate session has been created, including
    # unfinished sessions, so question IDs and saved answers remain consistent.
    session_count = db.query(ExamSession).filter(ExamSession.examination_id == exam_id).count()
    if session_count:
        raise HTTPException(
            status_code=409,
            detail="This examination cannot be edited because a candidate session has already started.",
        )

    supplied_ids = [question.id for question in data.questions if question.id is not None]
    if len(supplied_ids) != len(set(supplied_ids)):
        raise HTTPException(status_code=400, detail="Duplicate question IDs were supplied.")

    existing = {question.id: question for question in exam.questions}
    if any(question_id not in existing for question_id in supplied_ids):
        raise HTTPException(status_code=400, detail="A question does not belong to this examination.")

    exam.title = data.title
    exam.description = data.description
    exam.duration_minutes = data.duration_minutes

    retained_ids = set()
    for question_data in data.questions:
        values = question_data.model_dump(exclude={"id"})
        if question_data.id is None:
            db.add(ExaminationQuestion(examination_id=exam.id, **values))
        else:
            question = existing[question_data.id]
            for field_name, value in values.items():
                setattr(question, field_name, value)
            retained_ids.add(question.id)

    for question_id, question in existing.items():
        if question_id not in retained_ids:
            db.delete(question)

    db.commit()
    db.refresh(exam)
    result = pack(exam, include_answers=True)
    result["can_edit"] = True
    result["session_count"] = 0
    return result


@router.post("/{exam_id}/sessions/{session_id}/answers")
def answer(
    exam_id: int,
    session_id: int,
    payload: dict,
    user: User = Depends(require_role("candidate")),
    db: Session = Depends(get_db),
):
    session = db.query(ExamSession).filter_by(
        id=session_id, user_id=user.id, examination_id=exam_id
    ).first()
    if not session or session.status != "in_progress":
        raise HTTPException(status_code=409, detail="No active examination session")

    try:
        question_id = int(payload.get("question_id", 0))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Invalid question ID")
    selected_option = str(payload.get("selected_option", ""))
    question = db.query(ExaminationQuestion).filter_by(
        id=question_id, examination_id=exam_id
    ).first()
    if not question or selected_option not in {"A", "B", "C", "D"}:
        raise HTTPException(status_code=400, detail="Invalid answer")

    saved = db.query(CandidateAnswer).filter_by(
        session_id=session.id, question_id=question_id
    ).first()
    if saved:
        saved.selected_option = selected_option
    else:
        db.add(CandidateAnswer(
            session_id=session.id,
            question_id=question_id,
            selected_option=selected_option,
        ))
    db.commit()
    return {"saved": True}
