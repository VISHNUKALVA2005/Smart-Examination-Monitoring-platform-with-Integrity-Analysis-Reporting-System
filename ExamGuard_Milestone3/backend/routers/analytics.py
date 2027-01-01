"""FastAPI router for ExamGuard Data Science Analytics endpoints.

Provides read-only analytical summaries and server-rendered Matplotlib/Seaborn
charts protected by existing role-based access control (invigilators and
administrators). Invigilators are scoped to examinations they created;
administrators receive platform-wide analytics.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from analytics.clustering import run_session_clustering
from analytics.cohort_profiling import compute_cohort_risk_profiles
from analytics.config import DEFAULT_ANALYTICS_CONFIG
from analytics.data_loader import build_session_feature_frame, load_analytics_dataset
from analytics.event_frequency import analyze_event_frequency
from analytics.integrity_analysis import analyze_integrity_distribution
from analytics.visualizations import (
    render_cohort_risk_chart,
    render_event_frequency_heatmap,
    render_integrity_distribution_chart,
    render_session_clusters_chart,
)
from database import get_db
from models import Examination, User
from routers.authentication import require_role

router = APIRouter(prefix="/analytics", tags=["Data Science Analytics"])


def has_platform_wide_analytics_access(user: User) -> bool:
    """Return True for administrators and the explicitly designated analytics invigilator."""
    if user.role == "administrator":
        return True
    if user.role != "invigilator":
        return False
    if int(user.id) in DEFAULT_ANALYTICS_CONFIG.platform_wide_invigilator_ids:
        return True
    email = (user.email or "").strip().lower()
    return email in DEFAULT_ANALYTICS_CONFIG.platform_wide_invigilator_emails


def _resolve_allowed_exam_ids(
    db: Session,
    user: User,
    examination_id: int | None = None,
) -> list[int] | None:
    """Apply analytics ownership rules for invigilators vs platform-wide access."""
    platform_wide = has_platform_wide_analytics_access(user)

    if examination_id is not None:
        exam = db.query(Examination).filter(Examination.id == examination_id).first()
        if not exam:
            raise HTTPException(status_code=404, detail="Examination not found")
        if not platform_wide and exam.created_by != user.id:
            raise HTTPException(
                status_code=403,
                detail="You can only access analytics for examinations you created",
            )
        return [int(exam.id)]

    if platform_wide:
        return None

    owned_ids = [
        int(row[0])
        for row in db.query(Examination.id)
        .filter(Examination.created_by == user.id)
        .all()
    ]
    return owned_ids


def _serialize_event_frequency(event_freq_data: dict[str, Any]) -> dict[str, Any]:
    """Return a JSON-safe copy of event frequency analytics without DataFrame objects."""
    return {
        key: value
        for key, value in event_freq_data.items()
        if key not in {"heatmap_matrix", "frequency_heatmap_matrix"}
    }


@router.get("/summary")
def get_analytics_summary(
    examination_id: int | None = Query(default=None),
    user: User = Depends(require_role("invigilator", "administrator")),
    db: Session = Depends(get_db),
):
    """Return combined summary metrics across all four analytics capabilities."""
    allowed_exam_ids = _resolve_allowed_exam_ids(db, user, examination_id)
    dataset = load_analytics_dataset(db, allowed_exam_ids=allowed_exam_ids)
    features_df = build_session_feature_frame(dataset, DEFAULT_ANALYTICS_CONFIG)

    integrity = analyze_integrity_distribution(
        dataset, DEFAULT_ANALYTICS_CONFIG, session_features=features_df
    )
    event_freq = analyze_event_frequency(dataset, DEFAULT_ANALYTICS_CONFIG)
    clustering = run_session_clustering(
        dataset, DEFAULT_ANALYTICS_CONFIG, session_features=features_df
    )
    cohorts = compute_cohort_risk_profiles(
        dataset, DEFAULT_ANALYTICS_CONFIG, session_features=features_df
    )

    return {
        "scope": (
            "platform"
            if has_platform_wide_analytics_access(user) and examination_id is None
            else "scoped"
        ),
        "total_examinations": int(len(dataset.examinations)),
        "total_sessions": int(len(dataset.sessions)),
        "total_session_events": int(len(dataset.session_events)),
        "total_suspicious_events": int(len(dataset.suspicious_events)),
        "integrity": {
            "average_score": integrity["average_score"],
            "min_score": integrity["min_score"],
            "max_score": integrity["max_score"],
            "median_score": integrity["median_score"],
            "std_dev": integrity["std_dev"],
            "score_ranges": integrity["score_ranges"],
            "formula_info": integrity["formula_info"],
        },
        "event_frequency": {
            "total_events": event_freq["total_events"],
            "monitored_events_total": event_freq["monitored_events_total"],
            "unique_sessions_with_events": event_freq["unique_sessions_with_events"],
            "event_type_counts": event_freq["event_type_counts"],
        },
        "clustering": {
            "status": clustering["status"],
            "message": clustering["message"],
            "n_clusters": clustering["n_clusters"],
            "clusters": clustering["clusters"],
            "disclaimer": clustering["disclaimer"],
        },
        "cohort_risk": cohorts,
    }


@router.get("/integrity-distribution")
def get_integrity_distribution(
    examination_id: int | None = Query(default=None),
    user: User = Depends(require_role("invigilator", "administrator")),
    db: Session = Depends(get_db),
):
    """Return provisional integrity score distribution across sessions."""
    allowed_exam_ids = _resolve_allowed_exam_ids(db, user, examination_id)
    dataset = load_analytics_dataset(db, allowed_exam_ids=allowed_exam_ids)
    return analyze_integrity_distribution(dataset, DEFAULT_ANALYTICS_CONFIG)


@router.get("/event-frequency")
def get_event_frequency(
    examination_id: int | None = Query(default=None),
    user: User = Depends(require_role("invigilator", "administrator")),
    db: Session = Depends(get_db),
):
    """Return event totals and per-session frequency-band heatmap records."""
    allowed_exam_ids = _resolve_allowed_exam_ids(db, user, examination_id)
    dataset = load_analytics_dataset(db, allowed_exam_ids=allowed_exam_ids)
    result = analyze_event_frequency(dataset, DEFAULT_ANALYTICS_CONFIG)
    return _serialize_event_frequency(result)


@router.get("/session-clusters")
def get_session_clusters(
    n_clusters: int = Query(default=3, ge=2, le=8),
    examination_id: int | None = Query(default=None),
    user: User = Depends(require_role("invigilator", "administrator")),
    db: Session = Depends(get_db),
):
    """Return K-Means session clustering assignments and cluster statistics."""
    allowed_exam_ids = _resolve_allowed_exam_ids(db, user, examination_id)
    dataset = load_analytics_dataset(db, allowed_exam_ids=allowed_exam_ids)
    return run_session_clustering(
        dataset, DEFAULT_ANALYTICS_CONFIG, n_clusters=n_clusters
    )


@router.get("/cohort-risk")
def get_cohort_risk(
    examination_id: int | None = Query(default=None),
    user: User = Depends(require_role("invigilator", "administrator")),
    db: Session = Depends(get_db),
):
    """Return examination cohort risk profiles and severity distributions."""
    allowed_exam_ids = _resolve_allowed_exam_ids(db, user, examination_id)
    dataset = load_analytics_dataset(db, allowed_exam_ids=allowed_exam_ids)
    return compute_cohort_risk_profiles(dataset, DEFAULT_ANALYTICS_CONFIG)


@router.get(
    "/charts/integrity-distribution",
    responses={200: {"content": {"image/png": {}}}},
)
def get_integrity_distribution_chart(
    examination_id: int | None = Query(default=None),
    user: User = Depends(require_role("invigilator", "administrator")),
    db: Session = Depends(get_db),
):
    """Return PNG histogram of provisional session integrity scores."""
    allowed_exam_ids = _resolve_allowed_exam_ids(db, user, examination_id)
    dataset = load_analytics_dataset(db, allowed_exam_ids=allowed_exam_ids)
    data = analyze_integrity_distribution(dataset, DEFAULT_ANALYTICS_CONFIG)
    png_bytes = render_integrity_distribution_chart(data)
    return Response(content=png_bytes, media_type="image/png")


@router.get(
    "/charts/event-frequency",
    responses={200: {"content": {"image/png": {}}}},
)
def get_event_frequency_chart(
    examination_id: int | None = Query(default=None),
    user: User = Depends(require_role("invigilator", "administrator")),
    db: Session = Depends(get_db),
):
    """Return PNG Seaborn heatmap showing how often each event occurs per session."""
    allowed_exam_ids = _resolve_allowed_exam_ids(db, user, examination_id)
    dataset = load_analytics_dataset(db, allowed_exam_ids=allowed_exam_ids)
    data = analyze_event_frequency(dataset, DEFAULT_ANALYTICS_CONFIG)
    png_bytes = render_event_frequency_heatmap(data)
    return Response(content=png_bytes, media_type="image/png")


@router.get(
    "/charts/session-clusters",
    responses={200: {"content": {"image/png": {}}}},
)
def get_session_clusters_chart(
    n_clusters: int = Query(default=3, ge=2, le=8),
    examination_id: int | None = Query(default=None),
    user: User = Depends(require_role("invigilator", "administrator")),
    db: Session = Depends(get_db),
):
    """Return PNG scatter plot of K-Means session clusters."""
    allowed_exam_ids = _resolve_allowed_exam_ids(db, user, examination_id)
    dataset = load_analytics_dataset(db, allowed_exam_ids=allowed_exam_ids)
    data = run_session_clustering(
        dataset, DEFAULT_ANALYTICS_CONFIG, n_clusters=n_clusters
    )
    png_bytes = render_session_clusters_chart(data)
    return Response(content=png_bytes, media_type="image/png")


@router.get(
    "/charts/cohort-risk",
    responses={200: {"content": {"image/png": {}}}},
)
def get_cohort_risk_chart(
    examination_id: int | None = Query(default=None),
    user: User = Depends(require_role("invigilator", "administrator")),
    db: Session = Depends(get_db),
):
    """Return PNG comparison chart of examination cohort risk profiles."""
    allowed_exam_ids = _resolve_allowed_exam_ids(db, user, examination_id)
    dataset = load_analytics_dataset(db, allowed_exam_ids=allowed_exam_ids)
    data = compute_cohort_risk_profiles(dataset, DEFAULT_ANALYTICS_CONFIG)
    png_bytes = render_cohort_risk_chart(data)
    return Response(content=png_bytes, media_type="image/png")
