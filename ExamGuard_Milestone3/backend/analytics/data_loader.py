"""SQLAlchemy-to-Pandas data loader for the ExamGuard analytics module.

Reads directly from the existing ExamGuard SQLite database using the
shared SQLAlchemy session and models without modifying tables or writing
records. Excludes unnecessary candidate PII (such as emails or hashes).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

from analytics.config import AnalyticsConfig, DEFAULT_ANALYTICS_CONFIG
from models import ExamSession, Examination, SessionEvent, SuspiciousEvent

SESSION_COLUMNS = [
    "session_id",
    "user_id",
    "examination_id",
    "examination_title",
    "status",
    "started_at",
    "paused_at",
    "submitted_at",
    "created_at",
    "session_duration_minutes",
]

SESSION_EVENT_COLUMNS = [
    "event_id",
    "session_id",
    "user_id",
    "examination_id",
    "event_type",
    "description",
    "occurred_at",
    "hour_of_day",
]

SUSPICIOUS_EVENT_COLUMNS = [
    "alert_id",
    "session_id",
    "user_id",
    "examination_id",
    "rule_code",
    "event_type",
    "severity",
    "observed_value",
    "threshold_value",
    "metric_unit",
    "dedup_key",
    "detected_at",
]

EXAMINATION_COLUMNS = [
    "examination_id",
    "title",
    "duration_minutes",
    "created_by",
    "is_published",
]


@dataclass
class AnalyticsDataset:
    """Container holding clean, deduplicated DataFrames for analytics."""

    sessions: pd.DataFrame
    session_events: pd.DataFrame
    suspicious_events: pd.DataFrame
    examinations: pd.DataFrame


def _compute_session_duration_minutes(
    started_at: pd.Timestamp | None,
    paused_at: pd.Timestamp | None,
    submitted_at: pd.Timestamp | None,
    event_min: pd.Timestamp | None,
    event_max: pd.Timestamp | None,
) -> float:
    """Estimate session duration in minutes when start/end timestamps exist."""
    if pd.notna(started_at) and pd.notna(submitted_at) and submitted_at >= started_at:
        return round(float((submitted_at - started_at).total_seconds() / 60.0), 2)
    if pd.notna(started_at) and pd.notna(paused_at) and paused_at >= started_at:
        return round(float((paused_at - started_at).total_seconds() / 60.0), 2)
    if pd.notna(event_min) and pd.notna(event_max) and event_max > event_min:
        return round(float((event_max - event_min).total_seconds() / 60.0), 2)
    return float("nan")


def load_analytics_dataset(
    db: Session,
    allowed_exam_ids: Iterable[int] | None = None,
) -> AnalyticsDataset:
    """Load examination, session, browser event, and alert records as DataFrames.

    Args:
        db: Active SQLAlchemy session from ``database.get_db``.
        allowed_exam_ids: Optional iterable of examination IDs to scope the
            query (used for invigilator ownership restrictions). ``None`` loads
            platform-wide records for administrators.
    """
    exam_id_filter: list[int] | None = (
        sorted({int(eid) for eid in allowed_exam_ids})
        if allowed_exam_ids is not None
        else None
    )

    if exam_id_filter is not None and len(exam_id_filter) == 0:
        return AnalyticsDataset(
            sessions=pd.DataFrame(columns=SESSION_COLUMNS),
            session_events=pd.DataFrame(columns=SESSION_EVENT_COLUMNS),
            suspicious_events=pd.DataFrame(columns=SUSPICIOUS_EVENT_COLUMNS),
            examinations=pd.DataFrame(columns=EXAMINATION_COLUMNS),
        )

    exam_query = db.query(Examination)
    if exam_id_filter is not None:
        exam_query = exam_query.filter(Examination.id.in_(exam_id_filter))
    exam_rows = exam_query.all()

    examinations_df = (
        pd.DataFrame(
            [
                {
                    "examination_id": int(ex.id),
                    "title": str(ex.title or f"Examination #{ex.id}"),
                    "duration_minutes": int(ex.duration_minutes or 0),
                    "created_by": int(ex.created_by),
                    "is_published": bool(ex.is_published),
                }
                for ex in exam_rows
            ],
            columns=EXAMINATION_COLUMNS,
        )
        .drop_duplicates(subset=["examination_id"])
        .reset_index(drop=True)
        if exam_rows
        else pd.DataFrame(columns=EXAMINATION_COLUMNS)
    )
    exam_title_map = dict(
        zip(examinations_df["examination_id"], examinations_df["title"])
    )

    session_query = db.query(ExamSession)
    if exam_id_filter is not None:
        session_query = session_query.filter(ExamSession.examination_id.in_(exam_id_filter))
    session_rows = session_query.order_by(ExamSession.id.asc()).all()

    if not session_rows:
        return AnalyticsDataset(
            sessions=pd.DataFrame(columns=SESSION_COLUMNS),
            session_events=pd.DataFrame(columns=SESSION_EVENT_COLUMNS),
            suspicious_events=pd.DataFrame(columns=SUSPICIOUS_EVENT_COLUMNS),
            examinations=examinations_df,
        )

    session_ids = sorted({int(s.id) for s in session_rows})
    session_meta = {
        int(s.id): (int(s.user_id), int(s.examination_id) if s.examination_id is not None else None)
        for s in session_rows
    }

    event_rows = (
        db.query(SessionEvent)
        .filter(SessionEvent.session_id.in_(session_ids))
        .order_by(SessionEvent.id.asc())
        .all()
    )
    if event_rows:
        session_events_df = pd.DataFrame(
            [
                {
                    "event_id": int(ev.id),
                    "session_id": int(ev.session_id),
                    "user_id": session_meta[int(ev.session_id)][0],
                    "examination_id": session_meta[int(ev.session_id)][1],
                    "event_type": str(ev.event_type or "UNKNOWN").strip().upper(),
                    "description": str(ev.description or ""),
                    "occurred_at": pd.to_datetime(ev.occurred_at, errors="coerce"),
                }
                for ev in event_rows
            ]
        ).drop_duplicates(subset=["event_id"]).reset_index(drop=True)
        session_events_df["hour_of_day"] = session_events_df["occurred_at"].dt.hour
    else:
        session_events_df = pd.DataFrame(columns=SESSION_EVENT_COLUMNS)

    alert_query = db.query(SuspiciousEvent).filter(SuspiciousEvent.session_id.in_(session_ids))
    alert_rows = alert_query.order_by(SuspiciousEvent.id.asc()).all()
    if alert_rows:
        suspicious_events_df = pd.DataFrame(
            [
                {
                    "alert_id": int(al.id),
                    "session_id": int(al.session_id),
                    "user_id": int(al.user_id),
                    "examination_id": (
                        int(al.examination_id) if al.examination_id is not None else None
                    ),
                    "rule_code": str(al.rule_code or "").strip().upper(),
                    "event_type": str(al.event_type or "").strip().upper(),
                    "severity": str(al.severity or "low").strip().lower(),
                    "observed_value": float(al.observed_value or 0.0),
                    "threshold_value": float(al.threshold_value or 0.0),
                    "metric_unit": str(al.metric_unit or ""),
                    "dedup_key": str(al.dedup_key or "").strip(),
                    "detected_at": pd.to_datetime(al.detected_at, errors="coerce"),
                }
                for al in alert_rows
            ],
            columns=SUSPICIOUS_EVENT_COLUMNS,
        )
        # Prevent duplicate alert counting even if synthetic/test rows lack unique dedup_key.
        suspicious_events_df = suspicious_events_df.drop_duplicates(subset=["alert_id"])
        has_dedup = suspicious_events_df["dedup_key"].astype(str).str.len() > 0
        deduped_with_key = suspicious_events_df[has_dedup].drop_duplicates(
            subset=["dedup_key"], keep="last"
        )
        deduped_without_key = suspicious_events_df[~has_dedup].drop_duplicates(
            subset=["session_id", "rule_code", "severity"], keep="last"
        )
        suspicious_events_df = (
            pd.concat([deduped_with_key, deduped_without_key], ignore_index=True)
            .sort_values("alert_id")
            .reset_index(drop=True)
        )
    else:
        suspicious_events_df = pd.DataFrame(columns=SUSPICIOUS_EVENT_COLUMNS)

    event_bounds: dict[int, tuple[pd.Timestamp | None, pd.Timestamp | None]] = {}
    if not session_events_df.empty:
        valid_ts = session_events_df.dropna(subset=["occurred_at"])
        if not valid_ts.empty:
            grouped = valid_ts.groupby("session_id")["occurred_at"].agg(["min", "max"])
            for sid, row in grouped.iterrows():
                event_bounds[int(sid)] = (row["min"], row["max"])

    session_records = []
    for s in session_rows:
        sid = int(s.id)
        started_at = pd.to_datetime(s.started_at, errors="coerce")
        paused_at = pd.to_datetime(s.paused_at, errors="coerce")
        submitted_at = pd.to_datetime(s.submitted_at, errors="coerce")
        created_at = pd.to_datetime(s.created_at, errors="coerce")
        ev_min, ev_max = event_bounds.get(sid, (pd.NaT, pd.NaT))
        exam_id = int(s.examination_id) if s.examination_id is not None else None
        exam_title = (
            exam_title_map.get(exam_id, f"Examination #{exam_id}")
            if exam_id is not None
            else "Unlinked Examination"
        )
        session_records.append(
            {
                "session_id": sid,
                "user_id": int(s.user_id),
                "examination_id": exam_id,
                "examination_title": exam_title,
                "status": str(s.status or "unknown"),
                "started_at": started_at,
                "paused_at": paused_at,
                "submitted_at": submitted_at,
                "created_at": created_at,
                "session_duration_minutes": _compute_session_duration_minutes(
                    started_at, paused_at, submitted_at, ev_min, ev_max
                ),
            }
        )

    sessions_df = (
        pd.DataFrame(session_records, columns=SESSION_COLUMNS)
        .drop_duplicates(subset=["session_id"])
        .reset_index(drop=True)
    )

    return AnalyticsDataset(
        sessions=sessions_df,
        session_events=session_events_df,
        suspicious_events=suspicious_events_df,
        examinations=examinations_df,
    )


def build_session_feature_frame(
    dataset: AnalyticsDataset,
    config: AnalyticsConfig = DEFAULT_ANALYTICS_CONFIG,
) -> pd.DataFrame:
    """Join session metadata, event counts, and severity-level alert counts.

    Returns one clean row per ``session_id`` with numerical features ready for
    integrity scoring, clustering, and cohort profiling.
    """
    base_cols = [
        "session_id",
        "user_id",
        "examination_id",
        "examination_title",
        "status",
        "session_duration_minutes",
        "tab_switch_count",
        "focus_loss_count",
        "focus_gain_count",
        "page_leave_count",
        "page_return_count",
        "face_absence_count",
        "face_detected_count",
        "face_presence_ratio",
        "fullscreen_exit_count",
        "user_interaction_count",
        "total_session_events",
        "low_severity_alerts",
        "medium_severity_alerts",
        "high_severity_alerts",
        "total_suspicious_alerts",
        "integrity_score",
    ]
    if dataset.sessions.empty:
        return pd.DataFrame(columns=base_cols)

    df = dataset.sessions[
        [
            "session_id",
            "user_id",
            "examination_id",
            "examination_title",
            "status",
            "session_duration_minutes",
        ]
    ].copy()

    event_count_mapping = {
        "TAB_SWITCH": "tab_switch_count",
        "FOCUS_LOST": "focus_loss_count",
        "FOCUS_GAINED": "focus_gain_count",
        "PAGE_LEAVE": "page_leave_count",
        "PAGE_RETURN": "page_return_count",
        "FACE_ABSENT": "face_absence_count",
        "FACE_DETECTED": "face_detected_count",
        "FULLSCREEN_EXIT": "fullscreen_exit_count",
        "USER_INTERACTION": "user_interaction_count",
    }

    if not dataset.session_events.empty:
        ev_pivot = (
            dataset.session_events.groupby(["session_id", "event_type"])
            .size()
            .unstack(fill_value=0)
        )
        total_ev = dataset.session_events.groupby("session_id").size().rename("total_session_events")
        for ev_type, col_name in event_count_mapping.items():
            series = ev_pivot[ev_type] if ev_type in ev_pivot.columns else 0
            if isinstance(series, pd.Series):
                df[col_name] = df["session_id"].map(series).fillna(0).astype(int)
            else:
                df[col_name] = 0
        df["total_session_events"] = df["session_id"].map(total_ev).fillna(0).astype(int)
    else:
        for col_name in list(event_count_mapping.values()) + ["total_session_events"]:
            df[col_name] = 0

    severity_mapping = {
        "low": "low_severity_alerts",
        "medium": "medium_severity_alerts",
        "high": "high_severity_alerts",
    }
    if not dataset.suspicious_events.empty:
        sev_pivot = (
            dataset.suspicious_events.groupby(["session_id", "severity"])
            .size()
            .unstack(fill_value=0)
        )
        for sev, col_name in severity_mapping.items():
            if sev in sev_pivot.columns:
                df[col_name] = df["session_id"].map(sev_pivot[sev]).fillna(0).astype(int)
            else:
                df[col_name] = 0
    else:
        for col_name in severity_mapping.values():
            df[col_name] = 0

    df["total_suspicious_alerts"] = (
        df["low_severity_alerts"] + df["medium_severity_alerts"] + df["high_severity_alerts"]
    ).astype(int)

    # Sample-based face-presence ratio. It is intentionally NaN when no webcam
    # samples exist rather than assuming the candidate was present.
    webcam_samples = df["face_detected_count"] + df["face_absence_count"]
    df["face_presence_ratio"] = np.where(
        webcam_samples > 0,
        df["face_detected_count"] / webcam_samples,
        np.nan,
    )

    w = config.integrity_weights
    deductions = (
        df["low_severity_alerts"] * w.low_deduction
        + df["medium_severity_alerts"] * w.medium_deduction
        + df["high_severity_alerts"] * w.high_deduction
    )
    df["integrity_score"] = np.clip(
        w.base_score - deductions,
        w.min_score,
        w.max_score,
    ).round(2)

    return df[base_cols].reset_index(drop=True)
