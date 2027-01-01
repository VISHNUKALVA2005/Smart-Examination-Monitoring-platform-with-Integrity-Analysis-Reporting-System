"""Independent rule-based suspicious event detection engine for ExamGuard.

This module is decoupled from FastAPI and SQLAlchemy so detection rules can be
evaluated uniformly against database records, API events, or standalone inputs.
Triggered alerts represent anomalous monitoring patterns for staff review and
must not be treated as proof of academic misconduct.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Iterable, Sequence

VALID_SEVERITIES = ("low", "medium", "high")

# Only examination-page interaction and return events reset page inactivity.
INACTIVITY_RESET_EVENTS = frozenset({
    "SESSION_STARTED",
    "SESSION_RESUMED",
    "USER_INTERACTION",
    "FOCUS_GAINED",
    "PAGE_RETURN",
})


def normalize_utc(dt: datetime | None) -> datetime | None:
    """Convert any datetime to naive UTC for consistent duration arithmetic."""
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


@dataclass(frozen=True)
class DetectionConfig:
    """Configurable threshold and severity parameters for rule evaluation."""

    tab_switch_medium: int = 3
    tab_switch_high: int = 4
    tab_switch_medium_severity: str = "medium"
    tab_switch_high_severity: str = "high"

    fullscreen_exit_high: int = 3
    fullscreen_exit_high_severity: str = "high"

    focus_loss_medium: int = 3
    focus_loss_high: int = 5
    focus_loss_duration_medium_sec: int = 10
    focus_loss_duration_high_sec: int = 30
    focus_loss_medium_severity: str = "medium"
    focus_loss_high_severity: str = "high"

    page_leave_low: int = 1
    page_leave_high: int = 3
    page_leave_duration_medium_sec: int = 10
    page_leave_duration_high_sec: int = 30
    page_leave_low_severity: str = "low"
    page_leave_medium_severity: str = "medium"
    page_leave_high_severity: str = "high"

    face_absence_medium_sec: int = 10
    face_absence_high_sec: int = 120
    face_absence_medium_severity: str = "medium"
    face_absence_high_severity: str = "high"

    inactivity_low_sec: int = 60
    inactivity_medium_sec: int = 180
    inactivity_low_severity: str = "low"
    inactivity_medium_severity: str = "medium"

    repeated_suspicious_medium: int = 2
    repeated_suspicious_high: int = 4
    repeated_suspicious_medium_severity: str = "medium"
    repeated_suspicious_high_severity: str = "high"


@dataclass(frozen=True)
class ActivityEvent:
    """Normalized representation of an examination monitoring event."""

    event_type: str
    occurred_at: datetime
    event_id: int | None = None
    description: str = ""


@dataclass(frozen=True)
class SessionContext:
    """Metadata for the examination session being evaluated."""

    session_id: int
    user_id: int
    examination_id: int | None = None
    status: str = "in_progress"
    started_at: datetime | None = None
    paused_at: datetime | None = None
    submitted_at: datetime | None = None
    evaluated_at: datetime | None = None


@dataclass(frozen=True)
class DetectionResult:
    """Structured suspicious-event record produced when a rule triggers."""

    session_id: int
    user_id: int
    examination_id: int | None
    rule_code: str
    event_type: str
    observed_value: float
    threshold_value: float
    metric_unit: str
    severity: str
    explanation: str
    dedup_key: str
    detected_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc).replace(tzinfo=None)
    )


def _compute_paused_intervals(
    events: Sequence[ActivityEvent],
    session: SessionContext,
    eval_time: datetime,
) -> list[tuple[datetime, datetime]]:
    """Build sorted (pause_start, pause_end) intervals from session logs."""
    intervals: list[tuple[datetime, datetime]] = []
    pause_start: datetime | None = None

    for ev in events:
        if ev.event_type == "SESSION_PAUSED" and pause_start is None:
            pause_start = ev.occurred_at
        elif ev.event_type == "SESSION_RESUMED" and pause_start is not None:
            if ev.occurred_at > pause_start:
                intervals.append((pause_start, ev.occurred_at))
            pause_start = None
        elif ev.event_type == "SESSION_SUBMITTED" and pause_start is not None:
            if ev.occurred_at > pause_start:
                intervals.append((pause_start, ev.occurred_at))
            pause_start = None

    if pause_start is not None:
        end_dt = normalize_utc(session.submitted_at) or eval_time
        if end_dt > pause_start:
            intervals.append((pause_start, end_dt))
    elif session.status == "paused" and session.paused_at is not None:
        paused_at = normalize_utc(session.paused_at)
        if paused_at is not None and eval_time > paused_at:
            intervals.append((paused_at, eval_time))

    return intervals


def active_seconds_between(
    start_dt: datetime,
    end_dt: datetime,
    paused_intervals: Sequence[tuple[datetime, datetime]],
) -> float:
    """Return elapsed seconds between two UTC timestamps excluding paused time."""
    if end_dt <= start_dt:
        return 0.0

    total = (end_dt - start_dt).total_seconds()
    paused = 0.0
    for p_start, p_end in paused_intervals:
        overlap_start = max(start_dt, p_start)
        overlap_end = min(end_dt, p_end)
        if overlap_end > overlap_start:
            paused += (overlap_end - overlap_start).total_seconds()

    return max(0.0, total - paused)


def _prepare_events(raw_events: Iterable[ActivityEvent]) -> list[ActivityEvent]:
    """Filter malformed entries and sort events chronologically."""
    cleaned: list[ActivityEvent] = []
    for ev in raw_events:
        if not ev or not getattr(ev, "event_type", None):
            continue
        ts = normalize_utc(getattr(ev, "occurred_at", None))
        if ts is None:
            continue
        cleaned.append(
            ActivityEvent(
                event_type=str(ev.event_type).strip().upper(),
                occurred_at=ts,
                event_id=getattr(ev, "event_id", None),
                description=str(getattr(ev, "description", "") or ""),
            )
        )
    cleaned.sort(key=lambda item: (item.occurred_at, item.event_id or 0))
    return cleaned


def _max_interval_duration(
    events: Sequence[ActivityEvent],
    session: SessionContext,
    eval_time: datetime,
    paused_intervals: Sequence[tuple[datetime, datetime]],
    start_types: frozenset[str],
    end_types: frozenset[str],
) -> tuple[float, datetime | None]:
    """Measure longest active duration for an open/close state transition."""
    max_duration = 0.0
    max_at: datetime | None = None
    open_since: datetime | None = None

    for ev in events:
        if ev.event_type in start_types:
            if open_since is None:
                open_since = ev.occurred_at
        elif ev.event_type in end_types:
            if open_since is not None:
                dur = active_seconds_between(
                    open_since, ev.occurred_at, paused_intervals
                )
                if dur >= max_duration:
                    max_duration = dur
                    max_at = ev.occurred_at
                open_since = None

    if open_since is not None:
        close_at = normalize_utc(session.submitted_at)
        if close_at is None and session.status == "in_progress":
            close_at = eval_time
        elif close_at is None and session.status == "paused":
            close_at = normalize_utc(session.paused_at) or eval_time

        if close_at is not None and close_at > open_since:
            dur = active_seconds_between(open_since, close_at, paused_intervals)
            if dur >= max_duration:
                max_duration = dur
                max_at = close_at

    return max_duration, max_at


def _max_inactivity_duration(
    events: Sequence[ActivityEvent],
    session: SessionContext,
    eval_time: datetime,
    paused_intervals: Sequence[tuple[datetime, datetime]],
) -> tuple[float, datetime | None]:
    """Measure longest active idle gap between examination interaction events."""
    anchor: datetime | None = normalize_utc(session.started_at)
    max_idle = 0.0
    max_at: datetime | None = None

    for ev in events:
        if ev.event_type in INACTIVITY_RESET_EVENTS:
            if anchor is not None and ev.occurred_at > anchor:
                idle = active_seconds_between(anchor, ev.occurred_at, paused_intervals)
                if idle >= max_idle:
                    max_idle = idle
                    max_at = ev.occurred_at
            anchor = ev.occurred_at
        elif ev.event_type == "SESSION_SUBMITTED" and anchor is not None:
            idle = active_seconds_between(anchor, ev.occurred_at, paused_intervals)
            if idle >= max_idle:
                max_idle = idle
                max_at = ev.occurred_at
            anchor = None

    if anchor is not None and session.status == "in_progress":
        idle = active_seconds_between(anchor, eval_time, paused_intervals)
        if idle >= max_idle:
            max_idle = idle
            max_at = eval_time

    return max_idle, max_at


def _make_result(
    session: SessionContext,
    rule_code: str,
    event_type: str,
    observed_value: float,
    threshold_value: float,
    metric_unit: str,
    severity: str,
    explanation: str,
    detected_at: datetime,
) -> DetectionResult:
    return DetectionResult(
        session_id=session.session_id,
        user_id=session.user_id,
        examination_id=session.examination_id,
        rule_code=rule_code,
        event_type=event_type,
        observed_value=round(float(observed_value), 2),
        threshold_value=round(float(threshold_value), 2),
        metric_unit=metric_unit,
        severity=severity,
        explanation=explanation,
        dedup_key=f"{session.session_id}:{rule_code}",
        detected_at=detected_at,
    )


def _evaluate_two_tier_threshold(
    observed: float,
    low_or_med_threshold: float,
    low_or_med_severity: str,
    high_threshold: float,
    high_severity: str,
) -> tuple[str, float] | None:
    """Return the highest triggered (severity, threshold) pair or None."""
    if high_threshold > 0 and observed >= high_threshold:
        return high_severity, high_threshold
    if low_or_med_threshold > 0 and observed >= low_or_med_threshold:
        return low_or_med_severity, low_or_med_threshold
    return None


def evaluate_session_events(
    session: SessionContext,
    raw_events: Iterable[ActivityEvent],
    config: DetectionConfig | None = None,
) -> list[DetectionResult]:
    """Evaluate a session's activity logs against configurable rules.

    Returns at most one DetectionResult per triggered rule_code (at the highest
    severity reached), with deterministic dedup_key values so repeated runs do
    not produce duplicate alerts.
    """
    cfg = config or DetectionConfig()
    events = _prepare_events(raw_events)
    if not events:
        return []

    eval_time = normalize_utc(session.evaluated_at) or max(
        ev.occurred_at for ev in events
    )
    paused_intervals = _compute_paused_intervals(events, session, eval_time)
    results: list[DetectionResult] = []

    # 1. Repeated browser tab switching
    tab_events = [ev for ev in events if ev.event_type == "TAB_SWITCH"]
    tab_count = len(tab_events)
    tab_hit = _evaluate_two_tier_threshold(
        tab_count,
        cfg.tab_switch_medium,
        cfg.tab_switch_medium_severity,
        cfg.tab_switch_high,
        cfg.tab_switch_high_severity,
    )
    if tab_hit:
        sev, thr = tab_hit
        results.append(
            _make_result(
                session,
                "REPEATED_TAB_SWITCH",
                "TAB_SWITCH",
                tab_count,
                thr,
                "count",
                sev,
                f"Detected {tab_count} browser tab switch event(s) (threshold: {int(thr)}).",
                tab_events[-1].occurred_at,
            )
        )

            # 2. Repeated fullscreen exits
    fullscreen_events = [
        ev for ev in events
        if ev.event_type == "FULLSCREEN_EXIT"
    ]
    fullscreen_count = len(fullscreen_events)

    if (
        cfg.fullscreen_exit_high > 0
        and fullscreen_count >= cfg.fullscreen_exit_high
    ):
        results.append(
            _make_result(
                session,
                "REPEATED_FULLSCREEN_EXIT",
                "FULLSCREEN_EXIT",
                fullscreen_count,
                cfg.fullscreen_exit_high,
                "count",
                cfg.fullscreen_exit_high_severity,
                (
                    f"Candidate exited fullscreen mode {fullscreen_count} "
                    f"time(s) (critical threshold: "
                    f"{cfg.fullscreen_exit_high})."
                ),
                fullscreen_events[-1].occurred_at,
            )
        )

    # 2. Repeated focus loss count
    focus_lost_events = [ev for ev in events if ev.event_type == "FOCUS_LOST"]
    focus_count = len(focus_lost_events)
    focus_count_hit = _evaluate_two_tier_threshold(
        focus_count,
        cfg.focus_loss_medium,
        cfg.focus_loss_medium_severity,
        cfg.focus_loss_high,
        cfg.focus_loss_high_severity,
    )
    if focus_count_hit:
        sev, thr = focus_count_hit
        results.append(
            _make_result(
                session,
                "REPEATED_FOCUS_LOSS",
                "FOCUS_LOST",
                focus_count,
                thr,
                "count",
                sev,
                f"Detected {focus_count} examination window focus loss event(s) (threshold: {int(thr)}).",
                focus_lost_events[-1].occurred_at,
            )
        )

    # 3. Prolonged focus loss duration
    max_focus_sec, focus_at = _max_interval_duration(
        events,
        session,
        eval_time,
        paused_intervals,
        start_types=frozenset({"FOCUS_LOST"}),
        end_types=frozenset({"FOCUS_GAINED", "PAGE_RETURN", "SESSION_PAUSED", "SESSION_SUBMITTED"}),
    )
    focus_dur_hit = _evaluate_two_tier_threshold(
        max_focus_sec,
        cfg.focus_loss_duration_medium_sec,
        cfg.focus_loss_medium_severity,
        cfg.focus_loss_duration_high_sec,
        cfg.focus_loss_high_severity,
    )
    if focus_dur_hit and focus_at is not None:
        sev, thr = focus_dur_hit
        results.append(
            _make_result(
                session,
                "PROLONGED_FOCUS_LOSS",
                "FOCUS_LOST",
                max_focus_sec,
                thr,
                "seconds",
                sev,
                f"Examination window focus was lost for {max_focus_sec:.1f}s (threshold: {int(thr)}s).",
                focus_at,
            )
        )

    # 4. Page leave count
    page_leave_events = [ev for ev in events if ev.event_type == "PAGE_LEAVE"]
    leave_count = len(page_leave_events)
    leave_hit = _evaluate_two_tier_threshold(
        leave_count,
        cfg.page_leave_low,
        cfg.page_leave_low_severity,
        cfg.page_leave_high,
        cfg.page_leave_high_severity,
    )
    if leave_hit:
        sev, thr = leave_hit
        results.append(
            _make_result(
                session,
                "PAGE_LEAVE_DETECTED",
                "PAGE_LEAVE",
                leave_count,
                thr,
                "count",
                sev,
                f"Candidate left the examination page {leave_count} time(s) (threshold: {int(thr)}).",
                page_leave_events[-1].occurred_at,
            )
        )

    # 5. Prolonged page leave duration
    max_leave_sec, leave_at = _max_interval_duration(
        events,
        session,
        eval_time,
        paused_intervals,
        start_types=frozenset({"PAGE_LEAVE"}),
        end_types=frozenset({"PAGE_RETURN", "SESSION_PAUSED", "SESSION_SUBMITTED"}),
    )
    leave_dur_hit = _evaluate_two_tier_threshold(
        max_leave_sec,
        cfg.page_leave_duration_medium_sec,
        cfg.page_leave_medium_severity,
        cfg.page_leave_duration_high_sec,
        cfg.page_leave_high_severity,
    )
    if leave_dur_hit and leave_at is not None:
        sev, thr = leave_dur_hit
        results.append(
            _make_result(
                session,
                "PROLONGED_PAGE_LEAVE",
                "PAGE_LEAVE",
                max_leave_sec,
                thr,
                "seconds",
                sev,
                f"Candidate remained away from the examination page for {max_leave_sec:.1f}s (threshold: {int(thr)}s).",
                leave_at,
            )
        )

    # 6. Face absence duration (OpenCV face presence monitoring only)
    max_face_sec, face_at = _max_interval_duration(
        events,
        session,
        eval_time,
        paused_intervals,
        start_types=frozenset({"FACE_ABSENT"}),
        end_types=frozenset({"FACE_DETECTED", "SESSION_PAUSED", "SESSION_SUBMITTED"}),
    )
    face_hit = _evaluate_two_tier_threshold(
        max_face_sec,
        cfg.face_absence_medium_sec,
        cfg.face_absence_medium_severity,
        cfg.face_absence_high_sec,
        cfg.face_absence_high_severity,
    )
    if face_hit and face_at is not None:
        sev, thr = face_hit
        results.append(
            _make_result(
                session,
                "FACE_ABSENCE",
                "FACE_ABSENT",
                max_face_sec,
                thr,
                "seconds",
                sev,
                (
                    f"No face presence detected in webcam frames for {max_face_sec:.1f}s "
                    f"(threshold: {int(thr)}s; face presence check only, not identity verification)."
                ),
                face_at,
            )
        )

    # 7. Prolonged examination page inactivity
    max_idle_sec, idle_at = _max_inactivity_duration(
        events, session, eval_time, paused_intervals
    )
    idle_hit = _evaluate_two_tier_threshold(
        max_idle_sec,
        cfg.inactivity_low_sec,
        cfg.inactivity_low_severity,
        cfg.inactivity_medium_sec,
        cfg.inactivity_medium_severity,
    )
    if idle_hit and idle_at is not None:
        sev, thr = idle_hit
        results.append(
            _make_result(
                session,
                "PROLONGED_INACTIVITY",
                "INACTIVITY",
                max_idle_sec,
                thr,
                "seconds",
                sev,
                f"No examination page interaction detected for {max_idle_sec:.1f}s (threshold: {int(thr)}s).",
                idle_at,
            )
        )

    # 8. Repeated suspicious activities within a single session
    triggered_count = len(results)
    rep_hit = _evaluate_two_tier_threshold(
        triggered_count,
        cfg.repeated_suspicious_medium,
        cfg.repeated_suspicious_medium_severity,
        cfg.repeated_suspicious_high,
        cfg.repeated_suspicious_high_severity,
    )
    if rep_hit:
        sev, thr = rep_hit
        latest_ts = max(item.detected_at for item in results)
        rule_names = ", ".join(item.rule_code for item in results)
        results.append(
            _make_result(
                session,
                "REPEATED_SUSPICIOUS_ACTIVITY",
                "REPEATED_SUSPICIOUS_ACTIVITY",
                triggered_count,
                thr,
                "count",
                sev,
                f"Triggered {triggered_count} suspicious-activity rules in this session ({rule_names}; threshold: {int(thr)}).",
                latest_ts,
            )
        )

    return results
