"""Integrity Score Distribution analysis for ExamGuard.

Calculates provisional per-session integrity scores from deduplicated
low, medium, and high severity alerts. Scores are bounded between 0 and 100
and serve solely as administrative review indicators — not proof of misconduct.
"""

from __future__ import annotations

from typing import Any

import pandas as pd

from analytics.config import AnalyticsConfig, DEFAULT_ANALYTICS_CONFIG
from analytics.data_loader import AnalyticsDataset, build_session_feature_frame


def calculate_integrity_score(
    low_alerts: int,
    medium_alerts: int,
    high_alerts: int,
    config: AnalyticsConfig = DEFAULT_ANALYTICS_CONFIG,
) -> float:
    """Compute a bounded provisional integrity score (0-100) from alert counts."""
    w = config.integrity_weights
    deduction = (
        max(0, int(low_alerts)) * w.low_deduction
        + max(0, int(medium_alerts)) * w.medium_deduction
        + max(0, int(high_alerts)) * w.high_deduction
    )
    score = w.base_score - deduction
    return round(max(w.min_score, min(w.max_score, score)), 2)


def _assign_score_bucket(
    score: float,
    bins: tuple[tuple[str, float, float], ...],
) -> str:
    """Map a score in [0, 100] to one contiguous range label."""
    for index, (label, low, high) in enumerate(bins):
        if index == 0 and low <= score <= high:
            return label
        if low < score <= high:
            return label
    return bins[-1][0]


def analyze_integrity_distribution(
    dataset: AnalyticsDataset,
    config: AnalyticsConfig = DEFAULT_ANALYTICS_CONFIG,
    session_features: pd.DataFrame | None = None,
) -> dict[str, Any]:
    """Compute session integrity scores, summary statistics, and score bins."""
    w = config.integrity_weights
    formula_metadata = {
        "status": "provisional",
        "formula": (
            f"max({w.min_score:g}, min({w.max_score:g}, {w.base_score:g} - "
            f"(low * {w.low_deduction:g} + medium * {w.medium_deduction:g} + high * {w.high_deduction:g})))"
        ),
        "weights": {
            "base_score": w.base_score,
            "low_severity_deduction": w.low_deduction,
            "medium_severity_deduction": w.medium_deduction,
            "high_severity_deduction": w.high_deduction,
        },
        "disclaimer": (
            "Provisional analytics indicator only. Integrity scores are not an official "
            "examination standard and must not be treated as proof of cheating."
        ),
    }

    features_df = (
        session_features.copy()
        if session_features is not None
        else build_session_feature_frame(dataset, config)
    )

    empty_ranges = [
        {
            "range": label,
            "min_score": low,
            "max_score": high,
            "session_count": 0,
            "percentage": 0.0,
        }
        for label, low, high in config.score_bins
    ]

    if features_df.empty:
        return {
            "total_sessions": 0,
            "average_score": None,
            "min_score": None,
            "max_score": None,
            "median_score": None,
            "std_dev": None,
            "score_ranges": empty_ranges,
            "histogram_values": [],
            "sessions": [],
            "formula_info": formula_metadata,
        }

    scores_series = features_df["integrity_score"].astype(float)
    total_sessions = int(len(features_df))

    bucket_counts = {label: 0 for label, _, _ in config.score_bins}
    for score_val in scores_series:
        label = _assign_score_bucket(float(score_val), config.score_bins)
        bucket_counts[label] += 1

    score_ranges = [
        {
            "range": label,
            "min_score": low,
            "max_score": high,
            "session_count": int(bucket_counts[label]),
            "percentage": round((bucket_counts[label] / total_sessions) * 100.0, 2),
        }
        for label, low, high in config.score_bins
    ]

    session_rows = [
        {
            "session_id": int(row["session_id"]),
            "examination_id": (
                int(row["examination_id"]) if pd.notna(row["examination_id"]) else None
            ),
            "examination_title": str(row["examination_title"]),
            "status": str(row["status"]),
            "integrity_score": round(float(row["integrity_score"]), 2),
            "risk_label": (
                "Low" if float(row["integrity_score"]) >= 80
                else "Medium" if float(row["integrity_score"]) >= 50
                else "High"
            ),
            "face_presence_ratio": (
                round(float(row["face_presence_ratio"]), 4)
                if pd.notna(row.get("face_presence_ratio")) else None
            ),
            "face_presence_percentage": (
                round(float(row["face_presence_ratio"]) * 100.0, 2)
                if pd.notna(row.get("face_presence_ratio")) else None
            ),
            "low_severity_alerts": int(row["low_severity_alerts"]),
            "medium_severity_alerts": int(row["medium_severity_alerts"]),
            "high_severity_alerts": int(row["high_severity_alerts"]),
            "total_suspicious_alerts": int(row["total_suspicious_alerts"]),
        }
        for _, row in features_df.iterrows()
    ]

    std_val = float(scores_series.std(ddof=0)) if total_sessions > 0 else 0.0

    return {
        "total_sessions": total_sessions,
        "average_score": round(float(scores_series.mean()), 2),
        "min_score": round(float(scores_series.min()), 2),
        "max_score": round(float(scores_series.max()), 2),
        "median_score": round(float(scores_series.median()), 2),
        "std_dev": round(std_val, 2),
        "score_ranges": score_ranges,
        "histogram_values": [round(float(v), 2) for v in scores_series.tolist()],
        "sessions": session_rows,
        "formula_info": formula_metadata,
    }
