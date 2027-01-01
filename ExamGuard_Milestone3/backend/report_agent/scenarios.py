"""Synthetic low / medium / high risk session builders.

Used by the unit tests, by `python -m report_agent.demo`, and handy for the
Milestone 3 task "test agent with varied session profiles". Alerts are produced by
the real rule engine so the scenarios stay consistent with Module 4.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from detection_engine import ActivityEvent, SessionContext, evaluate_session_events

from .agent import SessionBundle
from .metrics import AlertRecord

START = datetime(2026, 12, 8, 10, 0, 0)
SAMPLE_SEC = 20


def build_events(duration_min: int, *, tab_switches=(), focus_losses=(), page_leaves=(),
                 fullscreen_exits=(), face_absent=()) -> list[ActivityEvent]:
    """Offsets are in seconds from start. page_leaves/face_absent are (offset, duration_sec)."""
    evs = [ActivityEvent("SESSION_STARTED", START)]
    at = lambda off: START + timedelta(seconds=off)
    for off in tab_switches:
        evs += [ActivityEvent("PAGE_LEAVE", at(off)), ActivityEvent("TAB_SWITCH", at(off)),
                ActivityEvent("PAGE_RETURN", at(off + 4)), ActivityEvent("FOCUS_GAINED", at(off + 4))]
    for off in focus_losses:
        evs += [ActivityEvent("FOCUS_LOST", at(off)), ActivityEvent("FOCUS_GAINED", at(off + 5))]
    for off, dur in page_leaves:
        evs += [ActivityEvent("PAGE_LEAVE", at(off)), ActivityEvent("PAGE_RETURN", at(off + dur))]
    for off in fullscreen_exits:
        evs.append(ActivityEvent("FULLSCREEN_EXIT", at(off)))
    total = duration_min * 60
    for t in range(30, total, 60):  # candidate is interacting with the page
        evs.append(ActivityEvent("USER_INTERACTION", at(t)))
    for t in range(SAMPLE_SEC, total, SAMPLE_SEC):
        absent = any(a <= t < a + d for a, d in face_absent)
        evs.append(ActivityEvent("FACE_ABSENT" if absent else "FACE_DETECTED", at(t)))
    evs.append(ActivityEvent("SESSION_SUBMITTED", at(total)))
    return sorted(evs, key=lambda e: e.occurred_at)


SCENARIOS = {
    "low": dict(duration_min=45, tab_switches=[600, 1500], focus_losses=[900],
                face_absent=[(1200, 20)]),
    # mirrors the example in the project brief: 3 early tab switches, 4 absent intervals / ~6 min
    "medium": dict(duration_min=45, tab_switches=[240, 600, 1000], focus_losses=[1700],
                   face_absent=[(300, 100), (900, 80), (1320, 100), (1800, 80)]),
    "high": dict(duration_min=45, tab_switches=[120, 300, 480, 900, 1400, 2000],
                 focus_losses=[700, 1100, 1900], page_leaves=[(1500, 70), (2200, 40), (2500, 35)],
                 fullscreen_exits=[600, 1300, 2100],
                 face_absent=[(200, 140), (700, 180), (1200, 200), (1900, 160)]),
}


def build_bundle(name: str, session_id: int = 1) -> SessionBundle:
    spec = SCENARIOS[name]
    events = build_events(**spec)
    end = START + timedelta(minutes=spec["duration_min"])
    ctx = SessionContext(session_id=session_id, user_id=1, examination_id=1, status="submitted",
                         started_at=START, submitted_at=end, evaluated_at=end)
    alerts = [AlertRecord(r.rule_code, r.severity, r.explanation, r.observed_value,
                          r.threshold_value, r.metric_unit)
              for r in evaluate_session_events(ctx, events)]
    return SessionBundle(context=ctx, events=events, alerts=alerts,
                         exam_title="Python Fundamentals Mid-Term", exam_duration_minutes=45)
