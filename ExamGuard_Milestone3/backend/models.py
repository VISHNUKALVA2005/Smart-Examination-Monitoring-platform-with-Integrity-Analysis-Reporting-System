from sqlalchemy import String, Integer, Float, DateTime, ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from datetime import datetime, timezone
from database import Base

class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(30), nullable=False, default="candidate")

    # Google OAuth account identifier
    google_sub: Mapped[str | None] = mapped_column(
        String(255), unique=True, nullable=True, index=True
    )

class RegistrationPhoto(Base):
    __tablename__ = "registration_photos"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), unique=True, index=True)
    file_path: Mapped[str] = mapped_column(String(500), nullable=False)
    face_detected: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))

class ExamSession(Base):
    __tablename__ = "exam_sessions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    examination_id: Mapped[int | None] = mapped_column(ForeignKey("examinations.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="not_started", nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    paused_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    submission_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))

class SessionEvent(Base):
    __tablename__ = "session_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("exam_sessions.id"), index=True, nullable=False)
    event_type: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    occurred_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))


class ExamAnswer(Base):
    __tablename__ = "exam_answers"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("exam_sessions.id"), index=True, nullable=False)
    question_number: Mapped[int] = mapped_column(Integer, nullable=False)
    selected_option: Mapped[str] = mapped_column(String(1), nullable=False)
    is_correct: Mapped[bool] = mapped_column(nullable=False, default=False)
    answered_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))


class Examination(Base):
    __tablename__ = "examinations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    duration_minutes: Mapped[int] = mapped_column(Integer, default=15)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    is_published: Mapped[bool] = mapped_column(default=True)
    questions: Mapped[list["ExaminationQuestion"]] = relationship(
    "ExaminationQuestion",
    cascade="all, delete-orphan",
    order_by="ExaminationQuestion.id",
)

class ExaminationQuestion(Base):
    __tablename__ = "examination_questions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    examination_id: Mapped[int] = mapped_column(ForeignKey("examinations.id"), index=True)
    question_text: Mapped[str] = mapped_column(Text, nullable=False)
    option_a: Mapped[str] = mapped_column(Text, nullable=False)
    option_b: Mapped[str] = mapped_column(Text, nullable=False)
    option_c: Mapped[str] = mapped_column(Text, nullable=False)
    option_d: Mapped[str] = mapped_column(Text, nullable=False)
    correct_option: Mapped[str] = mapped_column(String(1), nullable=False)

class CandidateAnswer(Base):
    __tablename__ = "candidate_answers"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("exam_sessions.id"), index=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("examination_questions.id"), index=True)
    selected_option: Mapped[str] = mapped_column(String(1), nullable=False)


class PasswordResetOTP(Base):
    __tablename__ = "password_reset_otps"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"), index=True, nullable=False
    )
    otp_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_sent_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    used: Mapped[bool] = mapped_column(default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow
    )


class DetectionConfig(Base):
    __tablename__ = "detection_configs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    tab_switch_medium: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    tab_switch_high: Mapped[int] = mapped_column(Integer, default=4, nullable=False)
    tab_switch_medium_severity: Mapped[str] = mapped_column(String(20), default="medium", nullable=False)
    tab_switch_high_severity: Mapped[str] = mapped_column(String(20), default="high", nullable=False)

    fullscreen_exit_high: Mapped[int] = mapped_column(
        Integer, default=3, nullable=False
    )
    fullscreen_exit_high_severity: Mapped[str] = mapped_column(
        String(20), default="high", nullable=False
    )

    focus_loss_medium: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    focus_loss_high: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    focus_loss_duration_medium_sec: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    focus_loss_duration_high_sec: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    focus_loss_medium_severity: Mapped[str] = mapped_column(String(20), default="medium", nullable=False)
    focus_loss_high_severity: Mapped[str] = mapped_column(String(20), default="high", nullable=False)

    page_leave_low: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    page_leave_high: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    page_leave_duration_medium_sec: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    page_leave_duration_high_sec: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    page_leave_low_severity: Mapped[str] = mapped_column(String(20), default="low", nullable=False)
    page_leave_medium_severity: Mapped[str] = mapped_column(String(20), default="medium", nullable=False)
    page_leave_high_severity: Mapped[str] = mapped_column(String(20), default="high", nullable=False)

    face_absence_medium_sec: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    face_absence_high_sec: Mapped[int] = mapped_column(Integer, default=120, nullable=False)
    face_absence_medium_severity: Mapped[str] = mapped_column(String(20), default="medium", nullable=False)
    face_absence_high_severity: Mapped[str] = mapped_column(String(20), default="high", nullable=False)

    inactivity_low_sec: Mapped[int] = mapped_column(Integer, default=60, nullable=False)
    inactivity_medium_sec: Mapped[int] = mapped_column(Integer, default=180, nullable=False)
    inactivity_low_severity: Mapped[str] = mapped_column(String(20), default="low", nullable=False)
    inactivity_medium_severity: Mapped[str] = mapped_column(String(20), default="medium", nullable=False)

    repeated_suspicious_medium: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    repeated_suspicious_high: Mapped[int] = mapped_column(Integer, default=4, nullable=False)
    repeated_suspicious_medium_severity: Mapped[str] = mapped_column(String(20), default="medium", nullable=False)
    repeated_suspicious_high_severity: Mapped[str] = mapped_column(String(20), default="high", nullable=False)

    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))


class SuspiciousEvent(Base):
    __tablename__ = "suspicious_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    examination_id: Mapped[int | None] = mapped_column(ForeignKey("examinations.id"), index=True, nullable=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("exam_sessions.id"), index=True, nullable=False)
    rule_code: Mapped[str] = mapped_column(String(80), nullable=False)
    event_type: Mapped[str] = mapped_column(String(80), nullable=False)
    observed_value: Mapped[float] = mapped_column(Float, nullable=False)
    threshold_value: Mapped[float] = mapped_column(Float, nullable=False)
    metric_unit: Mapped[str] = mapped_column(String(20), nullable=False)
    severity: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    explanation: Mapped[str] = mapped_column(Text, default="", nullable=False)
    dedup_key: Mapped[str] = mapped_column(String(160), unique=True, index=True, nullable=False)
    detected_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))




class AIIntegrityReport(Base):
    """Module 6: AI-generated integrity summary, one row per session (regenerated in place)."""
    __tablename__ = "ai_integrity_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("exam_sessions.id"), unique=True, index=True, nullable=False)
    integrity_score: Mapped[float] = mapped_column(Float, nullable=False)
    risk_label: Mapped[str] = mapped_column(String(20), nullable=False)
    score_source: Mapped[str] = mapped_column(String(40), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    recommendation: Mapped[str] = mapped_column(Text, default="", nullable=False)
    evidence_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    metrics_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    generation_method: Mapped[str] = mapped_column(String(30), nullable=False)
    model_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    language: Mapped[str] = mapped_column(String(10), default="en", nullable=False)
    style: Mapped[str] = mapped_column(String(20), default="concise", nullable=False)
    validation_issues: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    generated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    generated_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))
