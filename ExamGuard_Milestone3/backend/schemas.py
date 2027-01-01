from pydantic import BaseModel, EmailStr, Field, ConfigDict, model_validator
from datetime import datetime

class RegisterRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    role: str = Field(default="candidate", pattern="^(candidate|invigilator|administrator)$")

class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)
    role: str = Field(pattern="^(candidate|invigilator|administrator)$")

class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    full_name: str
    email: EmailStr
    role: str

class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse

class SessionResponse(BaseModel):
    id: int
    status: str
    started_at: datetime | None = None
    paused_at: datetime | None = None
    submitted_at: datetime | None = None
    submission_reason: str | None = None


SEVERITY_PATTERN = "^(low|medium|high)$"


class ThresholdConfigBase(BaseModel):
    tab_switch_medium: int = Field(default=3, ge=0, le=1000)
    tab_switch_high: int = Field(default=4, ge=0, le=1000)
    tab_switch_medium_severity: str = Field(default="medium", pattern=SEVERITY_PATTERN)
    tab_switch_high_severity: str = Field(default="high", pattern=SEVERITY_PATTERN)

    fullscreen_exit_high: int = Field(default=3, ge=0, le=1000)
    fullscreen_exit_high_severity: str = Field(
        default="high",
        pattern=SEVERITY_PATTERN
    )

    focus_loss_medium: int = Field(default=3, ge=0, le=1000)
    focus_loss_high: int = Field(default=5, ge=0, le=1000)
    focus_loss_duration_medium_sec: int = Field(default=10, ge=0, le=86400)
    focus_loss_duration_high_sec: int = Field(default=30, ge=0, le=86400)
    focus_loss_medium_severity: str = Field(default="medium", pattern=SEVERITY_PATTERN)
    focus_loss_high_severity: str = Field(default="high", pattern=SEVERITY_PATTERN)

    page_leave_low: int = Field(default=1, ge=0, le=1000)
    page_leave_high: int = Field(default=3, ge=0, le=1000)
    page_leave_duration_medium_sec: int = Field(default=10, ge=0, le=86400)
    page_leave_duration_high_sec: int = Field(default=30, ge=0, le=86400)
    page_leave_low_severity: str = Field(default="low", pattern=SEVERITY_PATTERN)
    page_leave_medium_severity: str = Field(default="medium", pattern=SEVERITY_PATTERN)
    page_leave_high_severity: str = Field(default="high", pattern=SEVERITY_PATTERN)

    face_absence_medium_sec: int = Field(default=10, ge=0, le=86400)
    face_absence_high_sec: int = Field(default=120, ge=0, le=86400)
    face_absence_medium_severity: str = Field(default="medium", pattern=SEVERITY_PATTERN)
    face_absence_high_severity: str = Field(default="high", pattern=SEVERITY_PATTERN)

    inactivity_low_sec: int = Field(default=60, ge=0, le=86400)
    inactivity_medium_sec: int = Field(default=180, ge=0, le=86400)
    inactivity_low_severity: str = Field(default="low", pattern=SEVERITY_PATTERN)
    inactivity_medium_severity: str = Field(default="medium", pattern=SEVERITY_PATTERN)

    repeated_suspicious_medium: int = Field(default=2, ge=0, le=100)
    repeated_suspicious_high: int = Field(default=4, ge=0, le=100)
    repeated_suspicious_medium_severity: str = Field(default="medium", pattern=SEVERITY_PATTERN)
    repeated_suspicious_high_severity: str = Field(default="high", pattern=SEVERITY_PATTERN)

    @model_validator(mode="after")
    def validate_threshold_ordering(self):
        pairs = [
            ("tab_switch_medium", "tab_switch_high"),
            ("focus_loss_medium", "focus_loss_high"),
            ("focus_loss_duration_medium_sec", "focus_loss_duration_high_sec"),
            ("page_leave_low", "page_leave_high"),
            ("page_leave_duration_medium_sec", "page_leave_duration_high_sec"),
            ("face_absence_medium_sec", "face_absence_high_sec"),
            ("inactivity_low_sec", "inactivity_medium_sec"),
            ("repeated_suspicious_medium", "repeated_suspicious_high"),
        ]
        for lower_name, upper_name in pairs:
            lower = getattr(self, lower_name)
            upper = getattr(self, upper_name)
            if lower > 0 and upper > 0 and upper < lower:
                raise ValueError(f"{upper_name} must be greater than or equal to {lower_name}")
        return self


class ThresholdConfigUpdate(ThresholdConfigBase):
    pass


class ThresholdConfigResponse(ThresholdConfigBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    updated_by: int | None = None
    updated_at: datetime


class SuspiciousEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    user_id: int
    student_name: str | None = None
    student_email: str | None = None
    examination_id: int | None = None
    examination_title: str | None = None
    session_id: int
    rule_code: str
    event_type: str
    observed_value: float
    threshold_value: float
    metric_unit: str
    severity: str
    explanation: str
    detected_at: datetime


class EvaluationSummaryResponse(BaseModel):
    session_id: int
    evaluated_events: int
    triggered_count: int
    alerts: list[SuspiciousEventResponse]


class WebcamCheckResponse(BaseModel):
    event_type: str
    face_detected: bool
    faces_detected: int
    detection_method: str
    note: str
    auto_submitted: bool = False
    submission_reason: str | None = None
