"""Cohort Risk Profiling analysis for ExamGuard.

COHORT DEFINITION ASSUMPTION:
The existing SQLite schema does not contain an explicit candidate cohort
column. Therefore, cohorts are defined by ``examination_id``: candidates
participating in the same examination belong to the same examination cohort.
"""

from __future__ import annotations

from typing import Any

import pandas as pd

from analytics.config import AnalyticsConfig, DEFAULT_ANALYTICS_CONFIG
from analytics.data_loader import AnalyticsDataset, build_session_feature_frame


def _classify_cohort_risk(
    avg_integrity: float,
    avg_total_alerts: float,
    avg_medium_alerts: float,
    avg_high_alerts: float,
    config: AnalyticsConfig,
) -> tuple[str, list[str]]:
    """Assign a configurable administrative risk category with reasons."""
    t = config.cohort_thresholds

    high_reasons = []
    if avg_integrity < t.high_risk_max_avg_integrity:
        high_reasons.append(
            f"Average integrity score ({avg_integrity:.1f}) is below {t.high_risk_max_avg_integrity:g}"
        )
    if avg_high_alerts >= t.high_risk_min_avg_high_alerts:
        high_reasons.append(
            f"Average high-severity alerts per session ({avg_high_alerts:.2f}) >= {t.high_risk_min_avg_high_alerts:g}"
        )
    if avg_total_alerts >= t.high_risk_min_avg_total_alerts:
        high_reasons.append(
            f"Average total suspicious alerts ({avg_total_alerts:.2f}) >= {t.high_risk_min_avg_total_alerts:g}"
        )
    if high_reasons:
        return "High risk", high_reasons

    medium_reasons = []
    if avg_integrity < t.medium_risk_max_avg_integrity:
        medium_reasons.append(
            f"Average integrity score ({avg_integrity:.1f}) is below {t.medium_risk_max_avg_integrity:g}"
        )
    if avg_medium_alerts >= t.medium_risk_min_avg_medium_alerts:
        medium_reasons.append(
            f"Average medium-severity alerts per session ({avg_medium_alerts:.2f}) >= {t.medium_risk_min_avg_medium_alerts:g}"
        )
    if avg_total_alerts >= t.medium_risk_min_avg_total_alerts:
        medium_reasons.append(
            f"Average total suspicious alerts ({avg_total_alerts:.2f}) >= {t.medium_risk_min_avg_total_alerts:g}"
        )
    if medium_reasons:
        return "Medium risk", medium_reasons

    return "Low risk", ["Average integrity score and alert rates remain within baseline thresholds"]


def compute_cohort_risk_profiles(
    dataset: AnalyticsDataset,
    config: AnalyticsConfig = DEFAULT_ANALYTICS_CONFIG,
    session_features: pd.DataFrame | None = None,
) -> dict[str, Any]:
    """Aggregate examination cohorts, alert severity patterns, and risk tiers."""
    features_df = (
        session_features.copy()
        if session_features is not None
        else build_session_feature_frame(dataset, config)
    )

    t = config.cohort_thresholds
    cohort_metadata = {
        "cohort_definition": (
            "Defined by examination_id (candidates participating in the same examination "
            "form one cohort, as the existing schema has no explicit cohort field)."
        ),
        "thresholds": {
            "high_risk": {
                "avg_integrity_below": t.high_risk_max_avg_integrity,
                "avg_high_alerts_at_least": t.high_risk_min_avg_high_alerts,
                "avg_total_alerts_at_least": t.high_risk_min_avg_total_alerts,
            },
            "medium_risk": {
                "avg_integrity_below": t.medium_risk_max_avg_integrity,
                "avg_medium_alerts_at_least": t.medium_risk_min_avg_medium_alerts,
                "avg_total_alerts_at_least": t.medium_risk_min_avg_total_alerts,
            },
        },
        "disclaimer": (
            "Cohort risk levels are administrative review indicators only, not automatic "
            "misconduct findings."
        ),
    }

    if features_df.empty:
        return {
            "total_cohorts": 0,
            "risk_distribution": {"Low risk": 0, "Medium risk": 0, "High risk": 0},
            "cohorts": [],
            "metadata": cohort_metadata,
        }

    # Use sentinel -1 temporarily for unlinked sessions (examination_id is None) so groupby keeps them.
    features_df["_cohort_key"] = features_df["examination_id"].fillna(-1).astype(int)

    cohorts = []
    risk_counts = {"Low risk": 0, "Medium risk": 0, "High risk": 0}

    for cohort_key, grp in features_df.groupby("_cohort_key", sort=True):
        exam_id = None if int(cohort_key) == -1 else int(cohort_key)
        cohort_name = str(grp["examination_title"].iloc[0])
        candidate_count = int(grp["user_id"].nunique())
        session_count = int(len(grp))

        avg_integrity = float(grp["integrity_score"].mean())
        min_integrity = float(grp["integrity_score"].min())
        max_integrity = float(grp["integrity_score"].max())

        low_total = int(grp["low_severity_alerts"].sum())
        med_total = int(grp["medium_severity_alerts"].sum())
        high_total = int(grp["high_severity_alerts"].sum())
        alerts_total = int(grp["total_suspicious_alerts"].sum())

        avg_low = float(grp["low_severity_alerts"].mean())
        avg_med = float(grp["medium_severity_alerts"].mean())
        avg_high = float(grp["high_severity_alerts"].mean())
        avg_alerts = float(grp["total_suspicious_alerts"].mean())

        risk_level, risk_reasons = _classify_cohort_risk(
            avg_integrity=avg_integrity,
            avg_total_alerts=avg_alerts,
            avg_medium_alerts=avg_med,
            avg_high_alerts=avg_high,
            config=config,
        )
        risk_counts[risk_level] += 1

        cohorts.append(
            {
                "examination_id": exam_id,
                "cohort_name": cohort_name,
                "candidate_count": candidate_count,
                "session_count": session_count,
                "avg_integrity_score": round(avg_integrity, 2),
                "min_integrity_score": round(min_integrity, 2),
                "max_integrity_score": round(max_integrity, 2),
                "avg_suspicious_events": round(avg_alerts, 2),
                "total_suspicious_events": alerts_total,
                "low_severity_alerts": low_total,
                "medium_severity_alerts": med_total,
                "high_severity_alerts": high_total,
                "avg_low_alerts": round(avg_low, 2),
                "avg_medium_alerts": round(avg_med, 2),
                "avg_high_alerts": round(avg_high, 2),
                "risk_level": risk_level,
                "risk_reasons": risk_reasons,
            }
        )

    cohorts.sort(key=lambda item: (item["avg_integrity_score"], -item["avg_suspicious_events"]))

    return {
        "total_cohorts": len(cohorts),
        "risk_distribution": risk_counts,
        "cohorts": cohorts,
        "metadata": cohort_metadata,
    }
