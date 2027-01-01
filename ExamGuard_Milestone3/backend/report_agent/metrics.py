"""Step 2 of the pipeline: extract key metrics from the raw session event log.

Pure functions (no FastAPI / SQLAlchemy) so they are trivial to unit test. Reuses
the pause/interval helpers from detection_engine so durations are computed the
same way the rule engine computes them (paused time is excluded).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Sequence

from detection_engine import (
    ActivityEvent,
    SessionContext,
    _compute_paused_intervals,
    _max_interval_duration,
    _prepare_events,
    active_seconds_between,
    normalize_utc,
)

EARLY_WINDOW_MINUTES = 20
PEAK_BUCKET_MINUTES = 5
PAIR_WINDOW_SEC = 2
FACE_CLOSERS = frozenset({"FACE_DETECTED", "SESSION_PAUSED", "SESSION_SUBMITTED"})


@dataclass(frozen=True)
class AlertRecord:
    """A persisted rule-engine alert (SuspiciousEvent row), reduced to what we need."""
    rule_code: str
    severity: str
    explanation: str
    observed_value: float = 0.0
    threshold_value: float = 0.0
    metric_unit: str = ""


@dataclass(frozen=True)
class FaceAbsentInterval:
    start_offset_sec: float      # seconds since session start (active time)
    duration_sec: float
    closed_by: str               # FACE_DETECTED | SESSION_PAUSED | SESSION_SUBMITTED | SESSION_END


@dataclass
class SessionMetrics:
    session_id: int
    active_duration_sec: float
    paused_duration_sec: float
    tab_switches: int
    tab_switches_first_20_min: int
    focus_losses: int
    page_leaves: int
    fullscreen_exits: int
    face_absent_samples: int
    face_detected_samples: int
    face_intervals: list[FaceAbsentInterval]
    face_absent_total_sec: float
    face_presence_ratio: float | None      # 0..1, None when no webcam samples exist
    max_focus_loss_sec: float
    max_page_leave_sec: float
    peak_window: tuple[int, int, int] | None   # (start_min, end_min, event_count)
    alerts: list[AlertRecord] = field(default_factory=list)
    submission_reason: str | None = None

    @property
    def suspicious_event_total(self) -> int:
        return (self.tab_switches + self.focus_losses + self.page_leaves
                + self.fullscreen_exits + len(self.face_intervals))


def compute_metrics(
    session: SessionContext,
    raw_events: Sequence[ActivityEvent],
    alerts: Sequence[AlertRecord] = (),
    submission_reason: str | None = None,
) -> SessionMetrics:
    events = _prepare_events(raw_events)
    first_ts = events[0].occurred_at if events else None
    last_ts = events[-1].occurred_at if events else None

    start = normalize_utc(session.started_at) or first_ts
    end = normalize_utc(session.submitted_at) or last_ts
    if start is None or end is None or end < start:
        start = end = start or end or datetime.utcnow()

    ctx = SessionContext(
        session_id=session.session_id, user_id=session.user_id,
        examination_id=session.examination_id, status=session.status,
        started_at=start, paused_at=session.paused_at,
        submitted_at=session.submitted_at, evaluated_at=end,
    )
    paused = _compute_paused_intervals(events, ctx, end)
    active_total = active_seconds_between(start, end, paused)
    paused_total = max(0.0, (end - start).total_seconds() - active_total)

    def count(kind: str) -> int:
        return sum(1 for e in events if e.event_type == kind)

    tab_events = [e for e in events if e.event_type == "TAB_SWITCH"]
    # The frontend logs a tab switch as PAGE_LEAVE + TAB_SWITCH together. Count only
    # PAGE_LEAVE events NOT paired with a tab switch so one action isn't reported twice.
    standalone_leaves = [
        e for e in events if e.event_type == "PAGE_LEAVE"
        and not any(abs((e.occurred_at - t.occurred_at).total_seconds()) <= PAIR_WINDOW_SEC
                    for t in tab_events)
    ]
    early_limit = EARLY_WINDOW_MINUTES * 60
    tab_early = sum(
        1 for e in tab_events
        if active_seconds_between(start, e.occurred_at, paused) <= early_limit
    )

    # Face-absent intervals: first FACE_ABSENT sample -> next closer (same logic as
    # GET /sessions/{id}/face-intervals). Durations are approximate because the
    # webcam is only sampled every ~20 s.
    intervals: list[FaceAbsentInterval] = []
    open_since: datetime | None = None

    def close(at: datetime, reason: str) -> None:
        nonlocal open_since
        if open_since is None:
            return
        dur = active_seconds_between(open_since, at, paused)
        intervals.append(FaceAbsentInterval(
            start_offset_sec=active_seconds_between(start, open_since, paused),
            duration_sec=dur, closed_by=reason))
        open_since = None

    for ev in events:
        if ev.event_type == "FACE_ABSENT":
            if open_since is None:
                open_since = ev.occurred_at
        elif ev.event_type in FACE_CLOSERS:
            close(ev.occurred_at, ev.event_type)
    close(end, "SESSION_END")

    absent_samples, detected_samples = count("FACE_ABSENT"), count("FACE_DETECTED")
    absent_total = sum(i.duration_sec for i in intervals)
    ratio: float | None = None
    if (absent_samples + detected_samples) > 0 and active_total > 0:
        ratio = min(1.0, max(0.0, 1.0 - absent_total / active_total))

    max_focus, _ = _max_interval_duration(
        events, ctx, end, paused, frozenset({"FOCUS_LOST"}),
        frozenset({"FOCUS_GAINED", "PAGE_RETURN", "SESSION_PAUSED", "SESSION_SUBMITTED"}))
    max_leave, _ = _max_interval_duration(
        events, ctx, end, paused, frozenset({"PAGE_LEAVE"}),
        frozenset({"PAGE_RETURN", "SESSION_PAUSED", "SESSION_SUBMITTED"}))

    # Busiest 5-minute bucket of suspicious activity (only worth reporting with >=3).
    buckets: dict[int, int] = {}
    marks = [e.occurred_at for e in events
             if e.event_type in {"TAB_SWITCH", "FOCUS_LOST", "PAGE_LEAVE", "FULLSCREEN_EXIT"}]
    offsets = [active_seconds_between(start, t, paused) for t in marks]
    offsets += [i.start_offset_sec for i in intervals]
    for off in offsets:
        b = int(off // (PEAK_BUCKET_MINUTES * 60))
        buckets[b] = buckets.get(b, 0) + 1
    peak = None
    if buckets:
        b, n = max(buckets.items(), key=lambda kv: (kv[1], -kv[0]))
        if n >= 3:
            peak = (b * PEAK_BUCKET_MINUTES, (b + 1) * PEAK_BUCKET_MINUTES, n)

    return SessionMetrics(
        session_id=session.session_id,
        active_duration_sec=round(active_total, 1),
        paused_duration_sec=round(paused_total, 1),
        tab_switches=len(tab_events),
        tab_switches_first_20_min=tab_early,
        focus_losses=count("FOCUS_LOST"),
        page_leaves=len(standalone_leaves),
        fullscreen_exits=count("FULLSCREEN_EXIT"),
        face_absent_samples=absent_samples,
        face_detected_samples=detected_samples,
        face_intervals=intervals,
        face_absent_total_sec=round(absent_total, 1),
        face_presence_ratio=None if ratio is None else round(ratio, 4),
        max_focus_loss_sec=round(max_focus, 1),
        max_page_leave_sec=round(max_leave, 1),
        peak_window=peak,
        alerts=list(alerts),
        submission_reason=submission_reason,
    )
